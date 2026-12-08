"""Deleting an account, and handing a person a copy of their data.

Deleting is erasure, not hiding: what identifies the person or what they wrote
is removed in one transaction, and what other people's data depends on stays as
an empty shell so that nothing else breaks.

Removed or emptied:
- the account's alias (replaced by "deleted_..."), bio, pronouns, age, photo,
  stored provider name and the Google/GitHub/Twitter links, business details
- posts: hidden, title and text replaced by "[deleted]", photo, tags and
  location cleared; comments: hidden and emptied
- direct messages they sent: emptied and hidden from the other person
- their saves (the saved posts' counts go down), their blocks in both
  directions, their notifications, the record of what their feed showed them,
  their idempotency receipts, SOS presence, push subscriptions, SMS link and
  SOS events with their locations
Kept, without anything that identifies the person:
- votes and poll votes (other people's scores and polls stay as they were;
  the Aura policy gives a deleted account's votes no weight from the next
  publication), reports they filed (moderation evidence), moderation records,
  places they suggested (public places), Aura history.
Sealed for DELETED_ACCOUNT_HOLD_DAYS (180 by default), then erased:
- the sign-in details (alias, Google/GitHub/Twitter ids, business details,
  SMS link) and the posts and comments of theirs that a moderator removed or
  someone reported in that period, as they were: India's IT Rules 2021 ask an
  intermediary to keep registration details 180 days after an account ends
  and removed content 180 days for investigations. Encrypted with
  ENCRYPTION_KEY, read by no route (read_hold, for an operator answering a
  court or police request), erased by the moderation sweep (purge_holds).
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, literal, or_, select, update
from sqlalchemy.orm import Session

from ..models import (AuraHistory, Block, Bookmark, Comment, Conversation, DeletedAccountHold, DirectMessage, FeedExposure,
                      FlashOffer, Notification, Place, Poll, PollOption, PollVote, Post, Report, RequestReceipt, User, Vote)
from ..models_sos import EmergencyEvent, EmergencyPresence, PushOutbox, PushSubscription, SmsBinding

DELETED = "[deleted]"


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value):
    return value.isoformat() + "Z" if value else None


def _hold_record(session: Session, user: User, since: datetime) -> dict[str, object]:
    """The sealed part: the account's sign-in details, and its posts and
    comments that were reported or acted on since `since`, as they are before
    deletion empties them."""
    def flagged(model, kind, fields):
        rows = session.execute(
            select(model, Report.id, Report.status, Report.created_at)
            .join(Report, and_(Report.target_type == kind, Report.target_id == model.id))
            .where(model.user_id == user.id, or_(Report.created_at >= since, Report.resolved_at >= since))
            .order_by(model.created_at, model.id, Report.created_at)).all()
        items: dict[str, dict] = {}
        for item, report_id, status, reported_at in rows:
            entry = items.setdefault(item.id, {"id": item.id, "created_at": _iso(item.created_at), "removed": item.is_deleted,
                                               **{name: getattr(item, attr) for name, attr in fields}, "reports": []})
            entry["reports"].append({"id": report_id, "status": status, "reported_at": _iso(reported_at)})
        return list(items.values())

    return {
        "account": {"id": user.id, "alias": user.anonymous_name, "name": user.username, "created_at": _iso(user.created_at),
                    "status": user.moderation_status, "banned": user.is_banned,
                    "google_sid": user.google_sid, "github_sid": user.github_sid, "twitter_sid": user.twitter_sid,
                    "business": {"name": user.business_name, "category": user.business_category, "phone": user.business_phone,
                                 "address": user.business_address} if user.business_name else None,
                    "sms_sender_digests": list(session.scalars(select(SmsBinding.sender_digest).where(SmsBinding.user_id == user.id)))},
        "posts": flagged(Post, "post", (("title", "title"), ("content", "content"), ("place", "place"), ("photo", "image_url"),
                                        ("latitude", "latitude"), ("longitude", "longitude"))),
        "comments": flagged(Comment, "comment", (("post_id", "post_id"), ("content", "content"), ("media", "media_url"))),
    }


def read_hold(session: Session, user_id: str) -> dict[str, object] | None:
    """The sealed record of a deleted account, for an operator answering a
    lawful request (needs the same ENCRYPTION_KEY). None once erased."""
    from .dm_crypto import decrypt_message
    hold = session.get(DeletedAccountHold, user_id)
    if hold is None:
        return None
    return {"deleted_at": _iso(hold.deleted_at), "erased_after": _iso(hold.purge_after), **json.loads(decrypt_message(hold.sealed))}


def purge_holds(session: Session, now: datetime | None = None) -> int:
    """Erase the sealed records whose time is up (run by the moderation sweep)."""
    gone = session.execute(delete(DeletedAccountHold).where(DeletedAccountHold.purge_after <= (now or _now()))).rowcount or 0
    session.commit()
    return gone


def delete_account(session: Session, user_id: str, hold_days: int | None = None) -> dict[str, int]:
    user = session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None or user.is_deleted:
        raise HTTPException(status_code=404, detail="Account not found.")
    if user.is_admin:
        raise HTTPException(status_code=409, detail="An admin account cannot delete itself. Ask the owner to remove admin rights first.")
    counts: dict[str, int] = {}

    # First, while everything is still as it was: the sealed record the law
    # asks for (DELETED_ACCOUNT_HOLD_DAYS; 0 keeps nothing).
    if hold_days is None:
        from ..config import get_settings
        hold_days = get_settings().deleted_account_hold_days
    if hold_days > 0:
        from .dm_crypto import encrypt_message
        now = _now()
        record = _hold_record(session, user, now - timedelta(days=hold_days))
        session.merge(DeletedAccountHold(user_id=user.id, deleted_at=now, purge_after=now + timedelta(days=hold_days),
                                         sealed=encrypt_message(json.dumps(record, ensure_ascii=False))))
    counts["sealed_for_days"] = max(hold_days, 0)

    # Photos: erased from storage (services/retention.py), those of reported
    # posts and comments only after the sealed record's time.
    from .retention import queue_media
    now_ = _now()
    later = now_ + timedelta(days=hold_days) if hold_days > 0 else None
    since = now_ - timedelta(days=180)
    def reported(kind, model):
        return set(session.scalars(select(Report.target_id).where(
            Report.target_type == kind, Report.target_id.in_(select(model.id).where(model.user_id == user_id)),
            or_(Report.created_at >= since, Report.resolved_at >= since))))
    flagged_posts, flagged_comments = reported("post", Post), reported("comment", Comment)
    for item_id, url in session.execute(select(Post.id, Post.image_url).where(Post.user_id == user_id, Post.image_url.isnot(None))).all():
        queue_media(session, url, after=later if item_id in flagged_posts else None)
    for item_id, url in session.execute(select(Comment.id, Comment.media_url).where(Comment.user_id == user_id, Comment.media_url.isnot(None))).all():
        queue_media(session, url, after=later if item_id in flagged_comments else None)
    queue_media(session, user.profile_image)

    # Saves: the saved posts' counters go down with them.
    saved = session.execute(select(Bookmark.post_id).where(Bookmark.user_id == user_id)).scalars().all()
    for post_id in saved:
        session.execute(update(Post).where(Post.id == post_id, Post.bookmark_count > 0).values(bookmark_count=Post.bookmark_count - 1))
    counts["saves"] = session.execute(delete(Bookmark).where(Bookmark.user_id == user_id)).rowcount or 0

    # Comments: emptied and hidden, and taken out of their posts' counts.
    visible = session.execute(select(Comment.post_id, func.count()).where(Comment.user_id == user_id, Comment.is_deleted.is_(False))
                              .group_by(Comment.post_id)).all()
    for post_id, n in visible:
        session.execute(update(Post).where(Post.id == post_id).values(comment_count=func.greatest(Post.comment_count - n, 0)
                        if session.get_bind().dialect.name == "postgresql" else func.max(Post.comment_count - n, 0)))
    counts["comments"] = session.execute(update(Comment).where(Comment.user_id == user_id).values(
        is_deleted=True, content=DELETED, media_url=None, deleted_at=func.coalesce(Comment.deleted_at, _now()))).rowcount or 0

    their_polls = select(Poll.id).join(Post, Post.id == Poll.post_id).where(Post.user_id == user_id)
    session.execute(update(PollOption).where(PollOption.poll_id.in_(their_polls)).values(label=literal(DELETED + " ") + PollOption.id))
    session.execute(update(Poll).where(Poll.id.in_(their_polls)).values(question=DELETED))
    counts["posts"] = session.execute(update(Post).where(Post.user_id == user_id).values(
        is_deleted=True, title=DELETED, content=DELETED, image_url=None, tags=None,
        latitude=None, longitude=None, location=None)).rowcount or 0

    counts["messages"] = session.execute(update(DirectMessage).where(DirectMessage.sender_id == user_id).values(
        content=DELETED, encrypted_content=None, hidden_from_recipient=True)).rowcount or 0

    counts["blocks"] = session.execute(delete(Block).where(or_(Block.blocker_id == user_id, Block.blocked_id == user_id))).rowcount or 0
    counts["notifications"] = session.execute(delete(Notification).where(Notification.user_id == user_id)).rowcount or 0
    counts["feed_history"] = session.execute(delete(FeedExposure).where(FeedExposure.viewer_id == user_id)).rowcount or 0
    session.execute(delete(RequestReceipt).where(RequestReceipt.user_id == user_id))

    # SOS: where they were, how to reach them, what they sent.
    endpoints = select(PushSubscription.endpoint_hash).where(PushSubscription.user_id == user_id)
    events = select(EmergencyEvent.id).where(EmergencyEvent.user_id == user_id)
    session.execute(delete(PushOutbox).where(or_(PushOutbox.endpoint_hash.in_(endpoints), PushOutbox.event_id.in_(events))))
    session.execute(delete(PushSubscription).where(PushSubscription.user_id == user_id))
    session.execute(delete(EmergencyEvent).where(EmergencyEvent.user_id == user_id))
    session.execute(delete(EmergencyPresence).where(EmergencyPresence.user_id == user_id))
    session.execute(delete(SmsBinding).where(SmsBinding.user_id == user_id))

    session.execute(update(FlashOffer).where(FlashOffer.business_id == user_id).values(is_active=False))

    user.anonymous_name = f"deleted_{secrets.token_hex(6)}"
    user.username = user.bio = user.pronouns = user.profile_image = None
    user.age = None
    user.google_sid = user.github_sid = user.twitter_sid = None
    user.business_name = user.business_category = user.business_phone = user.business_address = None
    user.is_verified_business = False
    user.is_deleted = True
    session.commit()
    return counts


def export_account(session: Session, user: User) -> dict[str, object]:
    """Everything the app keeps about this person, in one JSON document."""
    from .dm_crypto import decrypt_message

    iso = _iso
    posts = session.scalars(select(Post).where(Post.user_id == user.id).order_by(Post.created_at)).all()
    poll_by_post = {poll.post_id: poll for poll in session.scalars(select(Poll).where(Poll.post_id.in_([p.id for p in posts]))).all()} if posts else {}
    options = {}
    if poll_by_post:
        for option in session.scalars(select(PollOption).where(PollOption.poll_id.in_([p.id for p in poll_by_post.values()]))).all():
            options.setdefault(option.poll_id, []).append(option.label)
    comments = session.scalars(select(Comment).where(Comment.user_id == user.id).order_by(Comment.created_at)).all()
    conversations = session.scalars(select(Conversation).where(or_(Conversation.user_a_id == user.id, Conversation.user_b_id == user.id))).all()
    people = {u.id: u.anonymous_name for u in session.scalars(select(User).where(User.id.in_(
        {c.user_a_id for c in conversations} | {c.user_b_id for c in conversations}))).all()} if conversations else {}
    chats = []
    for convo in conversations:
        other = convo.user_b_id if convo.user_a_id == user.id else convo.user_a_id
        messages = session.scalars(select(DirectMessage).where(DirectMessage.conversation_id == convo.id).order_by(DirectMessage.created_at)).all()
        rows = []
        for m in messages:
            if m.sender_id != user.id and m.hidden_from_recipient:
                continue
            try:
                text = decrypt_message(m.encrypted_content) if m.encrypted_content else m.content
            except Exception:
                text = "[message unavailable]"
            rows.append({"from": "you" if m.sender_id == user.id else people.get(other, other), "text": text, "sent_at": iso(m.created_at)})
        chats.append({"with": people.get(other, other), "messages": rows})

    return {
        "exported_at": iso(_now()),
        "account": {"id": user.id, "alias": user.anonymous_name, "bio": user.bio, "pronouns": user.pronouns, "age": user.age,
                    "created_at": iso(user.created_at), "google_linked": bool(user.google_sid), "github_linked": bool(user.github_sid),
                    "aura": user.aura, "status": user.moderation_status,
                    "business": {"name": user.business_name, "category": user.business_category, "phone": user.business_phone,
                                 "address": user.business_address, "verified": user.is_verified_business} if user.business_name else None},
        "posts": [{"id": p.id, "created_at": iso(p.created_at), "title": p.title, "content": p.content, "place": p.place,
                   "category": p.category, "tags": p.tags, "photo": p.image_url, "stored_location": (
                       {"latitude": p.latitude, "longitude": p.longitude} if p.latitude is not None else None),
                   "deleted": p.is_deleted, "poll": ({"question": poll_by_post[p.id].question, "options": options.get(poll_by_post[p.id].id, [])}
                                                     if p.id in poll_by_post else None)} for p in posts],
        "comments": [{"id": c.id, "post_id": c.post_id, "created_at": iso(c.created_at), "text": c.content, "deleted": c.is_deleted} for c in comments],
        "messages": chats,
        "saved_posts": [{"post_id": b.post_id, "saved_at": iso(b.saved_at)} for b in session.scalars(select(Bookmark).where(Bookmark.user_id == user.id))],
        "votes": [{"on": v.target_type, "id": v.target_id, "vote": v.net_addition, "at": iso(v.created_at)} for v in session.scalars(select(Vote).where(Vote.user_id == user.id))],
        "poll_votes": [{"poll_id": v.poll_id, "option_id": v.option_id, "at": iso(v.created_at)} for v in session.scalars(select(PollVote).where(PollVote.user_id == user.id))],
        "blocked": [b.blocked_id for b in session.scalars(select(Block).where(Block.blocker_id == user.id, Block.status == "active"))],
        "reports_you_filed": [{"on": r.target_type, "id": r.target_id, "reason": r.description, "at": iso(r.created_at), "status": r.status}
                              for r in session.scalars(select(Report).where(Report.reporter_id == user.id))],
        "places_you_suggested": [{"id": pl.id, "name": pl.name, "status": pl.status, "at": iso(pl.created_at)}
                                 for pl in session.scalars(select(Place).where(Place.creator_id == user.id))],
        "aura_history": [{"change": a.change, "reason": a.reason, "at": iso(a.created_at)}
                         for a in session.scalars(select(AuraHistory).where(AuraHistory.user_id == user.id).order_by(AuraHistory.created_at))],
        "notifications": [{"kind": n.kind, "text": n.summary, "at": iso(n.created_at), "read": n.read_at is not None}
                          for n in session.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(1000))],
    }
