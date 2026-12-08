"""Lifetime activity ledger and atomic, batched karma publication."""
import logging
from datetime import datetime, timedelta, timezone
from sqlalchemy import func, select
from ..models import AuraHistory, AuraPenalty, AuraReward, AuraSnapshot, Bookmark, Comment, LifetimeInteraction, Post, User, Vote, utcnow
from .karma import Account, Content, Discovery, Interaction, calculate_aura, POLICY_VERSION, PUBLISH_SECONDS, DISPLAY_STEP, PAIR_DAILY_TARGET_CAP, MIN_DISTINCT_VOTERS, AUTHOR_DAILY_POSITIVE_CAP

log = logging.getLogger('sheheri.aura')

RULES = {'policy_version': POLICY_VERSION, 'publish_minutes': PUBLISH_SECONDS // 60, 'display_step': DISPLAY_STEP, 'pair_daily_cap': PAIR_DAILY_TARGET_CAP, 'min_voters': MIN_DISTINCT_VOTERS, 'author_daily_cap': AUTHOR_DAILY_POSITIVE_CAP, 'bookmark_bonus_cap_percent': 25, 'approved_discovery': 100, 'casting_votes': 0, 'views': 0}

# Payload keys that say when a result was computed, not what the score is.
PUBLICATION_KEYS = ('snapshot_bucket', 'next_publish_at')


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def account(user):
    return Account(user.id, aware(user.created_at), user.is_banned, user.is_deleted, user.aura_vote_eligible and user.moderation_status != 'ghost_mode')


def reputation_inputs(session, owner, now):
    """Load one author's canonical inputs and score them.

    The policy function refuses malformed input on purpose. Stored rows are a
    different matter: one odd timestamp must not stop an author from ever
    being published again, so such rows are set aside here and counted in
    the result under 'input_anomalies'.
    """
    now = aware(now)
    anomalies = {}

    def note(kind):
        anomalies[kind] = anomalies.get(kind, 0) + 1

    # Includes author-deleted/expired content: removal is not reputation erasure.
    penalties = session.scalars(select(AuraPenalty).where(AuraPenalty.user_id == owner.id)).all()
    removed = {(p.target_type, p.target_id) for p in penalties}
    penalty_total = sum(max(0, p.amount) for p in penalties)
    # Import-compatible fallback for old audited removals, once per target.
    legacy = session.scalars(select(AuraHistory).where(AuraHistory.user_id == owner.id, AuraHistory.reason.like('content removed by moderator:%'))).all()
    for row in legacy:
        identity = (row.target_type, row.target_id)
        if identity not in removed:
            removed.add(identity)
            penalty_total += max(0, -row.change)
    posts = session.scalars(select(Post).where(Post.user_id == owner.id)).all()
    comments = session.scalars(select(Comment).where(Comment.user_id == owner.id)).all()
    targets = {}
    contents = []
    for kind, rows in (('post', posts), ('comment', comments)):
        for row in rows:
            key = f'{kind}:{row.id}'
            targets[(kind, row.id)] = key
            contents.append(Content(key, owner.id, kind, created_at=aware(row.created_at), moderated_removed=(kind, row.id) in removed))
    state = {}
    def evidence(actor_id, kind, target_id, stamp):
        key = targets.get((kind, target_id))
        if not key or actor_id == owner.id:
            return None
        identity = (actor_id, key)
        entry = state.setdefault(identity, {'vote': 0, 'bookmarked': False, 'stamp': aware(stamp)})
        entry['stamp'] = min(entry['stamp'], aware(stamp))
        return entry
    receipts = session.scalars(select(LifetimeInteraction).where(LifetimeInteraction.recipient_id == owner.id)).all()
    for receipt in receipts:
        evidence(receipt.actor_id, receipt.target_type, receipt.target_id, receipt.created_at)
    for kind, model in (('post', Post), ('comment', Comment)):
        votes = session.execute(select(Vote).join(model, Vote.target_id == model.id).where(Vote.target_type == kind, model.user_id == owner.id)).scalars().all()
        for vote in votes:
            entry = evidence(vote.user_id, kind, vote.target_id, vote.created_at)
            if entry is None:
                continue
            if vote.net_addition in (-1, 1):
                entry['vote'] = vote.net_addition
            else:
                # Not a state the vote handler can write. It keeps its place
                # in the daily ordering but is never guessed into a like.
                note('invalid_votes_ignored')
    saves = session.execute(select(Bookmark).join(Post, Bookmark.post_id == Post.id).where(Post.user_id == owner.id)).scalars().all()
    for save in saves:
        entry = evidence(save.user_id, 'post', save.post_id, save.saved_at)
        if entry is not None:
            entry['bookmarked'] = True
    ids = {actor for actor, _ in state}
    # Chunk bind parameters for SQLite and managed Postgres; no per-vote queries.
    people = []
    actors = sorted(ids)
    for start in range(0, len(actors), 500):
        people.extend(account(u) for u in session.scalars(select(User).where(User.id.in_(actors[start:start+500]))).all())
    joined = {person.id: person.created_at for person in people}
    events = []
    for (actor, key), entry in state.items():
        stamp = entry['stamp']
        if stamp > now:
            # Written by a host whose clock runs ahead of this one (or by a bad
            # import). It is counted once this publisher's clock reaches it.
            note('future_interactions_deferred')
            continue
        if actor in joined and stamp < joined[actor]:
            # An account cannot have acted before it existed: the earliest
            # moment it could have is the moment it was created.
            note('first_seen_moved_to_account_creation')
            stamp = joined[actor]
        events.append(Interaction(actor, key, entry['vote'], entry['bookmarked'], stamp))
    discoveries = []
    for reward in session.scalars(select(AuraReward).where(AuraReward.user_id == owner.id)).all():
        if isinstance(reward.amount, int) and reward.amount >= 0:
            discoveries.append(Discovery(reward.reward_id, reward.user_id, amount=reward.amount))
        else:
            note('invalid_rewards_ignored')
    result = calculate_aura(account(owner), people, contents, events, discoveries, now=now, moderation_penalty=penalty_total)
    if anomalies:
        result['input_anomalies'] = dict(sorted(anomalies.items()))
    return result


def latest_snapshot(session, user_id):
    return session.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == user_id, AuraSnapshot.policy_version == POLICY_VERSION).order_by(AuraSnapshot.created_at.desc(), AuraSnapshot.id.desc()).limit(1))


def same_published_state(stored, fresh):
    """True when two results describe the same score and the same breakdown,
    whichever 15-minute bucket each was computed in."""
    def core(payload):
        return {key: value for key, value in (payload or {}).items() if key not in PUBLICATION_KEYS}
    return core(stored) == core(fresh)


def publish_aura(session, user_id, *, now=None, slot='batch', reason='Community response update'):
    """Recalculate one profile and publish the result, once per bucket and slot.

    Calling it again for the same bucket and slot returns the snapshot that is
    already there and changes nothing, so a retry or a restarted worker cannot
    publish twice or write a second history line.

    The regular 'batch' publication stores a new snapshot row only when the
    calculated state changed. While it stays the same, the latest batch row is
    carried forward instead: its bucket and created_at move to "last published
    now", and payload['snapshot_bucket'] keeps the bucket in which that state
    was first published. Immediate slots (an approved discovery, a moderation
    action) always store their own row. The backfill's 'migration' slot stores
    one only when it has something new to publish.
    """
    session.flush()
    # API mutations and publisher use the same owner lock, so all input reads
    # describe one committed state on PostgreSQL READ COMMITTED. NO KEY UPDATE
    # is enough for that and, unlike FOR UPDATE, does not block the foreign-key
    # check of an unrelated insert that merely mentions this account. Two
    # people reacting to each other's posts used to deadlock on that.
    owner = session.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not owner:
        return None
    session.flush()
    now = aware(now or utcnow())
    bucket = int(now.timestamp()) // PUBLISH_SECONDS * PUBLISH_SECONDS
    existing = session.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == user_id, AuraSnapshot.policy_version == POLICY_VERSION, AuraSnapshot.bucket == bucket, AuraSnapshot.slot == slot))
    if existing:
        return existing
    result = reputation_inputs(session, owner, now)
    change = result['display_aura'] - owner.aura
    owner.aura = result['display_aura']
    latest = latest_snapshot(session, user_id)
    unchanged = latest is not None and same_published_state(latest.payload, result)
    # "The latest snapshot" is found by created_at, so it must never be a tie:
    # each publication of a profile is stamped strictly after the one before,
    # whatever the clock's resolution and whichever host wrote the last one.
    stamp = utcnow()
    if latest is not None and stamp <= latest.created_at:
        stamp = latest.created_at + timedelta(microseconds=1)
    if unchanged and slot == 'batch' and latest.slot == 'batch':
        snapshot = latest
        if latest.bucket < bucket:
            latest.bucket = bucket
            latest.created_at = stamp
    elif unchanged and slot == 'migration':
        # A repeated backfill found nothing that is not already published.
        snapshot = latest
    else:
        snapshot = AuraSnapshot(user_id=user_id, policy_version=POLICY_VERSION, bucket=bucket, slot=slot, raw_aura=result['raw_aura'], display_aura=owner.aura, payload=result, created_at=stamp)
        session.add(snapshot)
        if result.get('input_anomalies'):
            log.warning('Aura for profile %s was published without some stored rows: %s', user_id, result['input_anomalies'])
    if change:
        session.add(AuraHistory(user_id=user_id, target_id=user_id, target_type='user', change=change, reason=reason))
    session.flush()
    return snapshot


def refresh_aura(session, user_id, reason='Community response update', *, slot='batch'):
    session.flush()
    publish_aura(session, user_id, slot=slot, reason=reason)
    return session.get(User, user_id)


def lifetime_summary(session, user_id):
    totals = dict(likes=0, dislikes=0, bookmarks=0)
    people = totals.copy()
    rows = session.execute(select(LifetimeInteraction.kind, func.count(LifetimeInteraction.id), func.count(func.distinct(LifetimeInteraction.actor_id))).where(LifetimeInteraction.recipient_id == user_id).group_by(LifetimeInteraction.kind))
    for kind, count, unique in rows:
        totals[kind], people[kind] = int(count), int(unique)
    snapshot = latest_snapshot(session, user_id)
    owner = session.get(User, user_id)
    payload = snapshot.payload if snapshot else {}
    return {'totals': totals, 'unique_people': people, 'interaction_aura': payload.get('discussion_aura', 0), 'discovery_aura': payload.get('discovery_aura', 0), 'moderation_adjustment': -payload.get('moderation_penalty', 0), 'calculated_aura': owner.aura if owner else 0}


def _status(owner, published_at, bucket):
    now = aware(utcnow())
    next_bucket = (int(now.timestamp()) // PUBLISH_SECONDS + 1) * PUBLISH_SECONDS
    # Publication is late when a whole interval plus a minute has passed since
    # the last one, or, for a profile never published, since the account was
    # created: a new account is not "delayed" while its first interval runs.
    if bucket is not None:
        since = bucket
    else:
        since = aware(owner.created_at).timestamp() if owner else 0
    return {
        'policy_version': POLICY_VERSION,
        'published_aura': owner.aura if owner else 0,
        'published_at': aware(published_at).isoformat() if published_at else None,
        'next_update_at': datetime.fromtimestamp(next_bucket, timezone.utc).isoformat(),
        'delayed': now.timestamp() > since + PUBLISH_SECONDS + 60,
    }


def public_status(session, user_id):
    """What anyone may know about a published score: the value, the policy
    that produced it, when it was last published and when the next ordinary
    update is due. No breakdown and no lifetime statistics, and the private
    payload is not even read for it."""
    latest = session.execute(select(AuraSnapshot.created_at, AuraSnapshot.bucket).where(AuraSnapshot.user_id == user_id, AuraSnapshot.policy_version == POLICY_VERSION).order_by(AuraSnapshot.created_at.desc(), AuraSnapshot.id.desc()).limit(1)).first()
    return _status(session.get(User, user_id), *(latest or (None, None)))


def publication_status(session, user_id):
    """The owner's view: the public status plus where the score comes from."""
    snapshot = latest_snapshot(session, user_id)
    payload = snapshot.payload if snapshot else {}
    status = _status(session.get(User, user_id), snapshot.created_at if snapshot else None, snapshot.bucket if snapshot else None)
    return {**status, 'discussion_aura': payload.get('discussion_aura', 0), 'discovery_aura': payload.get('discovery_aura', 0), 'moderation_penalty': payload.get('moderation_penalty', 0)}


def record_interaction(session, actor_id, recipient_id, target_type, target_id, kind, *, recalculate=False, first_seen_at=None):
    # Activity receipts never change the displayed score during a click.
    if actor_id == recipient_id:
        return False
    owner = session.scalar(select(User).where(User.id == recipient_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not owner or owner.is_banned or owner.is_deleted:
        return False
    channel = 'save' if kind == 'bookmarks' else 'vote'
    existing = session.scalar(select(LifetimeInteraction).where(LifetimeInteraction.actor_id == actor_id, LifetimeInteraction.target_type == target_type, LifetimeInteraction.target_id == target_id, LifetimeInteraction.channel == channel))
    if existing:
        if first_seen_at and first_seen_at < existing.created_at:
            existing.created_at = first_seen_at
        return False
    session.add(LifetimeInteraction(actor_id=actor_id, recipient_id=recipient_id, target_type=target_type, target_id=target_id, channel=channel, kind=kind, created_at=first_seen_at or utcnow()))
    session.flush()
    return True


def import_existing(session, user_id):
    for target_type, model in (('post', Post), ('comment', Comment)):
        for vote in session.scalars(select(Vote).join(model, model.id == Vote.target_id).where(Vote.target_type == target_type, model.user_id == user_id, Vote.user_id != user_id, Vote.net_addition.in_((-1, 1))).order_by(Vote.created_at, Vote.id)).all():
            record_interaction(session, vote.user_id, user_id, target_type, vote.target_id, 'likes' if vote.net_addition == 1 else 'dislikes', first_seen_at=vote.created_at)
    for bookmark in session.scalars(select(Bookmark).join(Post, Bookmark.post_id == Post.id).where(Post.user_id == user_id, Bookmark.user_id != user_id)).all():
        record_interaction(session, bookmark.user_id, user_id, 'post', bookmark.post_id, 'bookmarks', first_seen_at=bookmark.saved_at)
    refresh_aura(session, user_id, 'Karma policy initialized', slot='migration')
