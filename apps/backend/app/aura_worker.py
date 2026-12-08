"""Durable reputation publishing.

python -m app.aura_worker            publish one batch and exit (for a scheduler)
python -m app.aura_worker --watch    stay running, publish every 15-minute interval
python -m app.aura_worker --watch --shard 0/4   one of four processes, each publishing a quarter

Every profile is recalculated once per interval. When one process cannot get
through all of them within the interval (it logs a warning saying so), run
several with --shard i/K, i = 0 .. K-1: each takes the profiles whose id falls
in its share, and together they cover everybody exactly once.

Run it as its own supervised process next to the API. It keeps no state of its
own: what has been published is in the database, where a snapshot is unique per
profile, policy, interval and slot. A crash, a restart, or a second copy started
by mistake therefore cannot publish an interval twice, repeat a reward or write
a second history line.
"""
import argparse
import logging
import time
import zlib
from sqlalchemy import select, text
from .database import SessionLocal
from .models import User
from .services.aura import publish_aura
from .services.karma import PUBLISH_SECONDS

log = logging.getLogger('sheheri.aura')

PAGE_SIZE = 100
POLL_SECONDS = 15
# Profiles that fail are tried again on their own, a few times, further apart
# each time. After that they wait for the next interval, which starts fresh.
RETRY_LIMIT = 3
RETRY_SECONDS = 30
# After this many failures in a row, check whether the database is there at all.
HEALTH_CHECK_EVERY = 5
# PostgreSQL: how long one profile may wait for a row lock somebody else holds.
LOCK_WAIT_SECONDS = 10
# Full tracebacks per batch. Further failures in the same batch get one line each.
TRACEBACK_LIMIT = 5
LOCK_NOT_AVAILABLE = '55P03'


class DatabaseUnavailable(RuntimeError):
    """The batch stopped because the database cannot be reached."""


class DatabaseBusy(RuntimeError):
    """The batch stopped because another transaction is holding the account rows."""


def lock_timed_out(error):
    return getattr(getattr(error, 'orig', None), 'sqlstate', None) == LOCK_NOT_AVAILABLE


def parse_shard(text):
    """'i/K' -> (i, K), for 0 <= i < K."""
    try:
        index, count = (int(part) for part in text.split('/'))
    except ValueError:
        raise ValueError(f'--shard takes i/K, for example 0/4, not {text!r}') from None
    if count < 1 or not 0 <= index < count:
        raise ValueError(f'--shard {text}: needs K >= 1 and 0 <= i < K')
    return index, count


def in_shard(user_id, shard):
    """The same answer in every process and on every host (unlike hash())."""
    if shard is None:
        return True
    index, count = shard
    return zlib.crc32(user_id.encode()) % count == index


def profile_ids(session_factory, shard=None):
    """Every profile id, read in pages by primary key; with a shard, only its share."""
    last_id = ''
    while True:
        with session_factory() as db:
            ids = list(db.scalars(select(User.id).where(User.id > last_id).order_by(User.id).limit(PAGE_SIZE)))
        if not ids:
            return
        yield from (user_id for user_id in ids if in_shard(user_id, shard))
        last_id = ids[-1]


def database_reachable(session_factory):
    try:
        with session_factory() as db:
            db.execute(select(1))
        return True
    except Exception:
        return False


def bound_lock_wait(db):
    """A vote holds an author's row for milliseconds. A transaction that was
    left open holds it for as long as it likes, and without a limit the batch
    would sit behind it and publish nobody. With the limit that one profile
    fails, is retried like any other failure, and the rest are published."""
    if db.get_bind().dialect.name == 'postgresql':
        db.execute(text("SELECT set_config('lock_timeout', :wait, true)"), {'wait': f'{int(LOCK_WAIT_SECONDS)}s'})


def run_batch(session_factory=SessionLocal, now=None, *, only=None, shard=None):
    """Publish every profile once, or just the ones in `only`.

    Each profile is its own transaction: a failure rolls back that profile and
    the batch carries on with the next. Returns how many were handled, how
    many failed and which ones.

    Two situations are not about one profile, and walking on through them only
    repeats the same error for everybody. They end the batch with an exception
    instead, and the caller tries again later: the database does not answer
    (DatabaseUnavailable), or several profiles in a row could not be locked
    because another transaction, a maintenance script for example, is holding
    the account rows (DatabaseBusy).
    """
    handled = streak = locked = 0
    failed_ids = []
    for user_id in (profile_ids(session_factory, shard) if only is None else list(only)):
        try:
            with session_factory() as db:
                bound_lock_wait(db)
                publish_aura(db, user_id, now=now)
                db.commit()
            handled += 1
            streak = locked = 0
        except Exception as error:
            failed_ids.append(user_id)
            streak += 1
            if lock_timed_out(error):
                locked += 1
                log.error('Aura publication skipped profile %s: its row is held by another transaction (lock timeout after %s s)', user_id, LOCK_WAIT_SECONDS)
            else:
                locked = 0
                if len(failed_ids) <= TRACEBACK_LIMIT:
                    log.exception('Aura publication failed for profile %s; transaction rolled back', user_id)
                else:
                    log.error('Aura publication failed for profile %s; transaction rolled back: %s', user_id, str(error).splitlines()[0][:300] if str(error) else type(error).__name__)
            if locked >= HEALTH_CHECK_EVERY:
                raise DatabaseBusy(f'stopped after {locked} profiles in a row whose rows are held by another transaction') from error
            if streak % HEALTH_CHECK_EVERY == 0 and not database_reachable(session_factory):
                raise DatabaseUnavailable(f'stopped after {streak} failures in a row: the database is not reachable') from error
    if failed_ids and not handled and not database_reachable(session_factory):
        # A short list (a retry of two profiles, say) never reaches the check above.
        raise DatabaseUnavailable('nothing could be published: the database is not reachable')
    return {'handled': handled, 'failed': len(failed_ids), 'failed_ids': failed_ids}


class Publisher:
    """The --watch loop as a small state machine, driven by a timestamp so that
    it can be tested without waiting. All it remembers is which interval it has
    already walked and which profiles failed in it; losing that on a restart
    costs one harmless extra pass."""

    def __init__(self, session_factory=SessionLocal, *, retry_limit=RETRY_LIMIT, retry_seconds=RETRY_SECONDS, shard=None):
        self.session_factory = session_factory
        self.shard = shard
        self.last_batch_seconds = None
        self.retry_limit = retry_limit
        self.retry_seconds = retry_seconds
        self.bucket = None
        self.pending = []
        self.attempts = 0
        self.retry_at = 0.0

    def tick(self, timestamp):
        """Do what is due at `timestamp`. Returns the batch result, or None when
        there was nothing to do. May raise if the database cannot be reached;
        the interval is then not marked as done and the next tick starts over."""
        bucket = int(timestamp) // PUBLISH_SECONDS
        if bucket != self.bucket:
            started = time.monotonic()
            result = run_batch(self.session_factory, shard=self.shard)
            took = self.last_batch_seconds = time.monotonic() - started
            if took > PUBLISH_SECONDS:
                log.warning('Aura batch took %.0f s, longer than the %s s interval: profiles are published late. Run more processes with --shard i/K.', took, PUBLISH_SECONDS)
            self.bucket, self.pending, self.attempts = bucket, result['failed_ids'], 0
            self.retry_at = timestamp + self.retry_seconds
            return result
        if not self.pending or self.attempts >= self.retry_limit or timestamp < self.retry_at:
            return None
        # Only the profiles that failed, not the whole batch again. If this
        # raises (the database is gone), nothing is counted: the attempt was
        # not really made, and the next tick makes it again.
        result = run_batch(self.session_factory, only=self.pending)
        self.attempts += 1
        self.pending = result['failed_ids']
        self.retry_at = timestamp + self.retry_seconds * 2 ** self.attempts
        if self.pending and self.attempts >= self.retry_limit:
            log.error('Aura publication gave up on %s profile(s) for this interval; the next interval tries them again: %s', len(self.pending), ', '.join(self.pending[:20]))
        return result


def describe(result, seconds=None):
    took = f" in {seconds:.0f} s" if seconds is not None else ''
    return f"{result['handled']} published, {result['failed']} failed{took}"


def run_once(session_factory=SessionLocal, shard=None):
    """One batch plus one immediate second try for anything that failed.
    Returns the profile ids that still could not be published."""
    result = run_batch(session_factory, shard=shard)
    log.info('Aura batch: %s', describe(result))
    if not result['failed_ids']:
        return []
    retry = run_batch(session_factory, only=result['failed_ids'])
    log.info('Aura retry: %s', describe(retry))
    return retry['failed_ids']


def watch(session_factory=SessionLocal, *, clock=time.time, sleep=time.sleep, ticks=None, shard=None):
    """Publish every interval until stopped. `ticks` bounds the loop in tests."""
    publisher = Publisher(session_factory, shard=shard)
    outage = 0
    while ticks is None or ticks > 0:
        try:
            result = publisher.tick(clock())
            if result is not None:
                # Only a batch that ran says the database is back; a tick with nothing due says nothing.
                if outage:
                    log.info('Aura worker reached the database again after %s failed attempt(s)', outage)
                    outage = 0
                log.info('Aura batch: %s', describe(result, publisher.last_batch_seconds))
                publisher.last_batch_seconds = None
        except Exception as error:
            outage += 1
            # One full traceback per outage; after that a single line per attempt.
            if outage == 1:
                log.exception('Aura batch could not run; trying again every %s seconds', POLL_SECONDS)
            else:
                log.error('Aura batch still cannot run (attempt %s): %s', outage, error)
        if ticks is not None:
            ticks -= 1
        sleep(POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--watch', action='store_true', help='keep running and publish every interval')
    parser.add_argument('--shard', metavar='i/K', help='publish only share i of K (run K processes, i = 0 .. K-1)')
    args = parser.parse_args()
    try:
        shard = parse_shard(args.shard) if args.shard else None
    except ValueError as error:
        parser.error(str(error))
    logging.basicConfig(level=logging.INFO)
    if args.watch:
        watch(shard=shard)
    elif run_once(shard=shard):
        raise SystemExit(1)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
