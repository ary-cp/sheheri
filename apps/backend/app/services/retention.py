"""Erasing what is no longer needed: retention periods, and photos in storage.

Run by the moderation sweep (main.py), a bounded amount per run, so a large
backlog is worked off over several runs instead of one long lock:

- feed history (feed_exposures) older than FEED_HISTORY_DAYS
- notifications older than NOTIFICATION_RETENTION_DAYS
- expired 24-hour posts, EXPIRED_POST_KEEP_DAYS after they ran out: text,
  photo, tags and place erased (a post reported in the last 180 days is kept
  until that has passed: moderators and investigators may need it)
- grievances closed more than GRIEVANCE_RETENTION_DAYS ago
- SOS events (and their push queue) older than SOS_EVENT_RETENTION_DAYS
- photos queued in media_deletions: deleted from uploads/ or Cloudinary once
  nothing live uses them. Before, a deleted post's photo stayed reachable by
  its address for good.

0 for a period keeps that kind of record for good. Which periods are right is
a legal decision (DPDP Rules 2025 rule 8; IT Rules 2021): see the report.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import delete, exists, or_, select, text, update
from sqlalchemy.orm import Session

from ..models import Comment, FeedExposure, Grievance, MediaDeletion, Notification, Post, Report, User
from ..models_sos import EmergencyEvent, PushOutbox

log = logging.getLogger("sheheri.retention")

# Several API processes each run the sweep. On PostgreSQL only one of them
# erases at a time: two batched DELETEs over the same backlog lock rows in
# different orders (a deadlock) and do the work twice. Any 64-bit number.
LOCK_KEY = 0x5348455249       # "SHERI"
BATCH = 2000            # rows per statement
MAX_BATCHES = 10        # per kind and run: at most 20,000 rows each sweep
EXPIRED = "[expired]"
EVIDENCE_DAYS = 180     # a reported item is kept at least this long (IT Rules 2021, rule 3(1)(g))
UPLOADS = Path(__file__).resolve().parent.parent.parent / "uploads"
_LOCAL = re.compile(r"^/uploads/[A-Za-z0-9][A-Za-z0-9._-]*$")       # what the upload route hands out
_CLOUDINARY_PATH = re.compile(r"^/(?P<cloud>[^/]+)/image/upload/(?:v\d+/)?(?P<public_id>.+)\.(?P<ext>[A-Za-z0-9]+)$")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── photos ─────────────────────────────────────────────────────────────────

def queue_media(session: Session, url: str | None, *, after: datetime | None = None) -> None:
    """Erase this uploaded photo once nothing live uses it (not before `after`).
    The caller commits. Addresses of other sites are not ours to delete."""
    if not url or not (_LOCAL.match(url) or url.startswith("https://res.cloudinary.com/")):
        return
    when = after or _now()
    queued = session.get(MediaDeletion, url)
    if queued is None:
        session.add(MediaDeletion(url=url, queued_at=_now(), delete_after=when))
    elif queued.delete_after < when:
        queued.delete_after = when


def reported_recently(session: Session, target_type: str, target_id: str, now: datetime | None = None) -> bool:
    since = (now or _now()) - timedelta(days=EVIDENCE_DAYS)
    return session.scalar(select(exists().where(Report.target_type == target_type, Report.target_id == target_id,
                                                or_(Report.created_at >= since, Report.resolved_at >= since)))) or False


def evidence_until(session: Session, target_type: str, target_id: str) -> datetime | None:
    """When a removed item's photo may go: later if it was reported recently."""
    now = _now()
    return now + timedelta(days=EVIDENCE_DAYS) if reported_recently(session, target_type, target_id, now) else None


def media_in_use(session: Session, url: str) -> bool:
    """Whether a post, comment or live account still points at this photo.
    Posts and comments count even when hidden: a moderator's removal keeps
    its evidence."""
    return bool(session.scalar(select(exists().where(Post.image_url == url))) or
                session.scalar(select(exists().where(Comment.media_url == url))) or
                session.scalar(select(exists().where(User.profile_image == url, User.is_deleted.is_(False)))))


def _delete_local(url: str, folder: Path = UPLOADS) -> None:
    name = url.rsplit("/", 1)[-1]
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not name or name.startswith("."):
        raise ValueError("not a file in uploads/")
    path.unlink(missing_ok=True)


def _delete_cloudinary(url: str, settings) -> None:
    parts = urlsplit(url)
    match = _CLOUDINARY_PATH.match(parts.path)
    if not match or match["cloud"] != settings.cloudinary_cloud_name:
        raise ValueError("not a photo of this Cloudinary account")
    if not (settings.cloudinary_api_key and settings.cloudinary_api_secret):
        raise RuntimeError("Cloudinary is not configured here")
    import cloudinary
    import cloudinary.uploader
    cloudinary.config(cloud_name=settings.cloudinary_cloud_name, api_key=settings.cloudinary_api_key,
                      api_secret=settings.cloudinary_api_secret, secure=True)
    result = cloudinary.uploader.destroy(match["public_id"], invalidate=True, resource_type="image")
    if (result or {}).get("result") not in ("ok", "not found"):
        raise RuntimeError(f"Cloudinary answered {result}")


def erase_queued_media(session: Session, settings, now: datetime | None = None, *, folder: Path = UPLOADS,
                       delete_cloud=None, limit: int = 200) -> dict[str, int]:
    """Delete the photos whose time has come. A photo still in use is dropped
    from the queue, a failure retried on later runs (10 tries)."""
    now = now or _now()
    counts = {"deleted": 0, "still_in_use": 0, "failed": 0}
    due = session.scalars(select(MediaDeletion).where(MediaDeletion.delete_after <= now, MediaDeletion.attempts < 10)
                          .order_by(MediaDeletion.delete_after).limit(limit)).all()
    for item in due:
        if media_in_use(session, item.url):
            session.delete(item)
            counts["still_in_use"] += 1
            continue
        try:
            if _LOCAL.match(item.url):
                _delete_local(item.url, folder)
            else:
                (delete_cloud or (lambda url: _delete_cloudinary(url, settings)))(item.url)
            session.delete(item)
            counts["deleted"] += 1
        except Exception as error:     # one photo that fails does not stop the rest
            item.attempts += 1
            item.last_error = f"{type(error).__name__}: {error}"[:200]
            counts["failed"] += 1
    session.commit()
    return counts


# ── rows ───────────────────────────────────────────────────────────────────

def _batched_delete(session: Session, model, *conditions) -> int:
    total = 0
    for _ in range(MAX_BATCHES):
        ids = select(model.id).where(*conditions).limit(BATCH).scalar_subquery()
        gone = session.execute(delete(model).where(model.id.in_(ids))).rowcount or 0
        session.commit()
        total += gone
        if gone < BATCH:
            break
    return total


def erase_expired_posts(session: Session, keep_days: int, now: datetime) -> int:
    """24-hour posts whose time ran out more than `keep_days` ago: text, photo,
    tags and place erased, hidden for good. Reported ones wait (EVIDENCE_DAYS)."""
    cutoff = now - timedelta(days=keep_days)
    evidence = now - timedelta(days=EVIDENCE_DAYS)
    reported = exists().where(Report.target_type == "post", Report.target_id == Post.id,
                              or_(Report.created_at >= evidence, Report.resolved_at >= evidence))
    total = 0
    for _ in range(MAX_BATCHES):
        rows = session.execute(select(Post.id, Post.image_url).where(
            Post.is_ephemeral.is_(True), Post.expires_at.isnot(None), Post.expires_at < cutoff,
            Post.title != EXPIRED, ~reported).limit(BATCH)).all()
        if not rows:
            break
        for _post_id, image in rows:
            queue_media(session, image)
        session.execute(update(Post).where(Post.id.in_([r[0] for r in rows])).values(
            is_deleted=True, title=EXPIRED, content=EXPIRED, image_url=None, tags=None,
            latitude=None, longitude=None, location=None))
        session.commit()
        total += len(rows)
        if len(rows) < BATCH:
            break
    return total


def purge_expired_once(session_factory, settings, now: datetime | None = None) -> dict[str, int]:
    """purge_expired, unless another process is running it right now
    ({"skipped": 1} then). The lock lives on a connection of its own, held for
    the whole run: the session below commits after every batch and may get a
    different pooled connection each time, and an advisory lock belongs to the
    connection that took it."""
    with session_factory() as session:
        engine = session.get_bind()
        if engine.dialect.name != "postgresql":
            return purge_expired(session, settings, now)
        with engine.connect() as holder:
            if not holder.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_KEY}).scalar():
                return {"skipped": 1}
            try:
                return purge_expired(session, settings, now)
            finally:
                holder.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
                holder.commit()


# The trigram search index (migration 010) collects new entries in a "pending
# list" that every search reads in full until it is merged, which happens only
# when it reaches 4 MB (an insert or update then merges it while holding its
# row lock) or at a vacuum. Erasing expired posts, and the post updates of a
# vote storm, fill it: searches then read ~400 extra pages, and the merge can
# stall a post's writers. Measured on the test database: 406 pending pages
# merged in 0.1 s; a search's index scan 409 pages before, 3 after.
SEARCH_INDEXES = ("ix_posts_search_trgm",)


def flush_search_index(session: Session) -> int:
    """Merge the search index's pending list now, in the background run.
    Pages merged; 0 elsewhere than PostgreSQL. A database user that does not
    own the index cannot (the run goes on without it)."""
    if session.get_bind().dialect.name != "postgresql":
        return 0
    merged = 0
    for name in SEARCH_INDEXES:
        try:
            if session.scalar(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": name}):
                merged += session.scalar(text("SELECT gin_clean_pending_list(CAST(:name AS regclass))"), {"name": name}) or 0
            session.commit()
        except Exception as error:      # not the owner of the index, for instance
            session.rollback()
            log.warning("Could not merge the pending entries of %s: %s", name, error)
    return merged


def purge_expired(session: Session, settings, now: datetime | None = None) -> dict[str, int]:
    """One retention run (the moderation sweep calls this every MODERATION_SWEEP_MINUTES)."""
    now = now or _now()
    counts: dict[str, int] = {}
    if settings.feed_history_days:
        counts["feed_history"] = _batched_delete(session, FeedExposure, FeedExposure.created_at < now - timedelta(days=settings.feed_history_days))
    if settings.notification_retention_days:
        counts["notifications"] = _batched_delete(session, Notification, Notification.created_at < now - timedelta(days=settings.notification_retention_days))
    if settings.expired_post_keep_days:
        counts["expired_posts"] = erase_expired_posts(session, settings.expired_post_keep_days, now)
    if settings.grievance_retention_days:
        counts["grievances"] = _batched_delete(session, Grievance, Grievance.closed_at.isnot(None),
                                               Grievance.closed_at < now - timedelta(days=settings.grievance_retention_days))
    if settings.sos_event_retention_days:
        old_events = select(EmergencyEvent.id).where(EmergencyEvent.created_at < now - timedelta(days=settings.sos_event_retention_days))
        session.execute(delete(PushOutbox).where(PushOutbox.event_id.in_(old_events)))
        counts["sos_events"] = session.execute(delete(EmergencyEvent).where(EmergencyEvent.id.in_(old_events))).rowcount or 0
        session.commit()
    counts.update({f"media_{k}": v for k, v in erase_queued_media(session, settings, now).items()})
    counts["search_index_pages_merged"] = flush_search_index(session)
    return counts
