from __future__ import annotations

from collections import Counter
import math
import httpx
import logging
import time
from datetime import datetime, timedelta, timezone
from random import choice, randint
from secrets import token_hex

from fastapi import HTTPException
from sqlalchemy import func, or_, select, exists, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from .dm_crypto import decrypt_message, encrypt_message, stored_ciphertext_placeholder
from ..ledger import claim
from ..models import (
    AuraHistory,
    AuraPenalty,
    Block,
    Bookmark,
    Comment,
    Conversation,
    DirectMessage,
    Notification,
    Place,
    Poll,
    PollOption,
    PollVote,
    Post,
    Report,
    User,
    Vote,
    make_id,
)


ADJECTIVES = [
    "midnight", "quiet", "neon", "hidden", "restless",
    "local", "velvet", "street", "silver", "amber",
]

NOUNS = [
    "signal", "poet", "rider", "echo", "sparrow",
    "window", "pulse", "cipher", "lantern", "atlas",
]


def _now_naive_utc() -> datetime:
    """
    DB columns are DateTime (naive on SQLite). Use this in app code that needs
    to compare against loaded values, so tz-aware vs naive doesn't blow up.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)

# Aura taken from an author when a moderator removes one of their items.
MODERATION_REMOVAL_PENALTY = 10

# ── Aura thresholds for badges ────────────────────────────────────────────────
AURA_BADGES = [
    (100, "Local Legend"),
    (50, "Street Voice"),
    (20, "Rising Signal"),
    (5, "City Newcomer"),
]


def serialize_user(user: User, *, private: bool = False) -> dict[str, object]:
    """An account as other people see it next to its posts, comments and messages.

    `username` (filled from the Google name or GitHub login by older versions of
    the OAuth sign-in) and `age` are the account's own business: they are only
    included for the account itself (`private=True`: /users/me, /auth/me, the
    own profile), together with which sign-in methods are linked.
    """
    badge = "Observer"
    for threshold, label in AURA_BADGES:
        if user.aura >= threshold:
            badge = label
            break

    payload: dict[str, object] = {
        "id": user.id,
        "anonymous_name": user.anonymous_name,
        "bio": user.bio,
        "pronouns": user.pronouns,
        "profile_image": user.profile_image,
        "created_at": user.created_at.isoformat(),
        "is_deleted": user.is_deleted,
        "is_banned": user.is_banned,
        "aura": user.aura,
        "aura_badge": badge,
        "is_verified_business": bool(user.is_verified_business and not user.is_deleted and not user.is_banned and user.moderation_status in ("active", "warning")),
        "business_name": user.business_name if user.is_verified_business else None,
        "business_category": user.business_category if user.is_verified_business else None,
    }
    if private:
        from .consent import consent_state
        payload["consent"] = consent_state(user)
        payload.update(
            username=user.username,
            age=user.age,
            google_linked=bool(user.google_sid),
            github_linked=bool(user.github_sid),
        )
    return payload


def split_tags(raw_tags: str | None) -> list[str]:
    if not raw_tags:
        return []
    return [tag.strip() for tag in raw_tags.split(",") if tag.strip()]


def join_tags(tags: list[str]) -> str:
    cleaned: list[str] = []
    for tag in tags:
        normalized = tag.strip().lower().replace(" ", "-")
        if normalized and normalized not in cleaned:
            cleaned.append(normalized)
    return ",".join(cleaned[:6])


ALIAS_ATTEMPTS = 6


def generate_alias(session: Session) -> str:
    """A free anonymous alias, in a few lookups at most.

    The numbers used to run from 11 to 999: 98,900 aliases in all. The loop
    then had to try longer and longer as people joined, and from the 98,901st
    account on it could never return, so sign-up hung. Five digits give
    9,999,000 aliases; and if six tries in a row are taken anyway, a random
    suffix ends the search."""
    for _ in range(ALIAS_ATTEMPTS):
        alias = f"{choice(ADJECTIVES)}_{choice(NOUNS)}_{randint(10, 99999)}"
        if not session.scalar(select(User.id).where(User.anonymous_name == alias)):
            return alias
    return f"{choice(ADJECTIVES)}_{choice(NOUNS)}_{token_hex(4)}"


def get_target(session: Session, target_type: str, target_id: str) -> Post | Comment | User:
    model_map = {"post": Post, "comment": Comment, "user": User}
    model = model_map.get(target_type)
    if not model:
        raise HTTPException(status_code=400, detail="Unsupported target type.")
    target = session.get(model, target_id)
    if not target:
        raise HTTPException(status_code=404, detail=f"{target_type.title()} not found.")
    return target


def visible_content(session: Session, viewer_id: str, target_type: str, target_id: str):
    from ..visibility import post_visibility, comment_visibility
    if target_type == "post":
        target = session.scalar(select(Post).where(Post.id == target_id, post_visibility(viewer_id)))
    elif target_type == "comment":
        target = session.scalar(select(Comment).join(Post).where(Comment.id == target_id, comment_visibility(viewer_id), post_visibility(viewer_id)))
    else:
        return get_target(session, target_type, target_id)
    if not target or target.user_id in get_blocked_ids(session, viewer_id):
        raise HTTPException(status_code=404, detail="Content not found.")
    return target


def get_blocked_ids(session: Session, viewer_id: str | None) -> set[str]:
    """Everyone the viewer must neither see nor reach: the people the viewer
    blocked, and the people who blocked the viewer. A block used to work one
    way only, so a blocked person could still read, comment on, vote on and
    save the blocker's posts, and every one of those reached the blocker as a
    notification."""
    if not viewer_id:
        return set()
    rows = session.execute(
        select(Block.blocker_id, Block.blocked_id).where(
            Block.status == "active", or_(Block.blocker_id == viewer_id, Block.blocked_id == viewer_id))
    ).all()
    return {blocked if blocker == viewer_id else blocker for blocker, blocked in rows}


def get_viewer_vote(session: Session, viewer_id: str | None, target_type: str, target_id: str) -> int | None:
    if not viewer_id:
        return None
    vote = session.scalar(
        select(Vote).where(
            Vote.user_id == viewer_id,
            Vote.target_type == target_type,
            Vote.target_id == target_id,
        )
    )
    return vote.net_addition if vote else None


def is_bookmarked(session: Session, viewer_id: str | None, post_id: str) -> bool:
    if not viewer_id:
        return False
    return bool(
        session.scalar(select(Bookmark).where(Bookmark.user_id == viewer_id, Bookmark.post_id == post_id))
    )


# ── Notifications ──────────────────────────────────────────────────────────────

def create_notification(
    session: Session,
    user_id: str,
    kind: str,
    source_user_id: str | None,
    target_type: str,
    target_id: str,
    summary: str,
) -> None:
    """Fire-and-forget notification creation. Won't notify yourself."""
    if source_user_id and source_user_id == user_id:
        return
    if source_user_id:
        source = session.get(User, source_user_id)
        if source is not None and not source.is_banned and source.moderation_status == "ghost_mode":
            # A shadowban hides what the account does. A comment, vote, save or
            # message from it must not arrive as a notification either. The
            # account itself is told nothing, so nothing gives this away.
            return
    # Blocks are checked before any of this: every action that notifies someone
    # first loads the item through visible_content (which refuses content
    # across a block in either direction), or refuses a message across one. A
    # second check here would also silence moderators' notices to someone who
    # blocked a moderator.
    session.add(Notification(
        user_id=user_id,
        kind=kind,
        source_user_id=source_user_id,
        target_type=target_type,
        target_id=target_id,
        # The column is VARCHAR(200). PostgreSQL rejects longer text, and that
        # would roll back whatever action this notification belongs to.
        summary=summary[:200],
    ))


def already_notified(session: Session, user_id: str, kind: str, source_user_id: str, target_type: str, target_id: str) -> bool:
    """Whether this person was already told about this kind of reaction from
    this source to this item. Saving, unsaving and saving again (or an upvote
    taken back and given again) notified the author every time."""
    return bool(session.scalar(select(Notification.id).where(
        Notification.user_id == user_id, Notification.kind == kind, Notification.source_user_id == source_user_id,
        Notification.target_type == target_type, Notification.target_id == target_id,
    ).limit(1)))


def check_aura_milestone(session: Session, user: User) -> None:
    """Create a notification if user just crossed an aura threshold."""
    milestones = [5, 20, 50, 100, 250, 500]
    for milestone in milestones:
        if user.aura == milestone:
            create_notification(
                session, user.id, "aura_milestone", None,
                "user", user.id,
                f"You reached {milestone} aura! You're now a recognized voice in the city.",
            )
            break


# ── Serializers ────────────────────────────────────────────────────────────────

def serialize_poll(session: Session, poll: Poll, viewer_id: str | None = None, viewer_vote_option: str | None = None) -> dict[str, object]:
    total_votes = sum(opt.vote_count for opt in poll.options)

    return {
        "id": poll.id,
        "question": poll.question,
        "closes_at": poll.closes_at.isoformat() if poll.closes_at else None,
        "is_closed": poll.closes_at is not None and datetime.now(timezone.utc).replace(tzinfo=None) > poll.closes_at,
        "total_votes": total_votes,
        "viewer_vote_option": viewer_vote_option,
        "options": [
            {
                "id": opt.id,
                "label": opt.label,
                "vote_count": opt.vote_count,
                "percentage": round(opt.vote_count / total_votes * 100, 1) if total_votes > 0 else 0,
            }
            for opt in poll.options
        ],
    }


_UNSET = object()


def serialize_post(
    session: Session,
    post: Post,
    viewer_id: str | None = None,
    viewer_vote: int | None | object = _UNSET,
    viewer_bookmarked: bool | None = None,
    viewer_poll_votes: dict[str, str] | None = None
) -> dict[str, object]:
    # Feed callers supply bulk-loaded state. Mutation/detail/profile callers
    # must resolve the actual viewer state instead of resetting controls.
    if viewer_vote is _UNSET:
        viewer_vote = get_viewer_vote(session, viewer_id, "post", post.id)
    if viewer_bookmarked is None:
        viewer_bookmarked = bool(viewer_id and session.scalar(select(Bookmark.id).where(Bookmark.user_id == viewer_id, Bookmark.post_id == post.id)))
    result: dict[str, object] = {
        "id": post.id,
        "title": post.title,
        "content": post.content,
        "image_url": post.image_url,
        "tags": split_tags(post.tags),
        "place": post.place,
        "place_id": post.place_id,
        "category": post.category,
        "created_at": post.created_at.isoformat(),
        "vote_score": post.vote_score,
        "comment_count": post.comment_count,
        "bookmark_count": post.bookmark_count,
        "report_count": post.report_count,
        "viewer_vote": viewer_vote,
        "viewer_bookmarked": viewer_bookmarked,
        "author": serialize_user(post.user),
        "is_ephemeral": post.is_ephemeral,
        "expires_at": post.expires_at.isoformat() if post.expires_at else None,
        "is_verified_location": post.is_verified_location,
        # Exact coordinates are public only when attached to an approved place.
        "latitude": post.latitude if post.place_id else None,
        "longitude": post.longitude if post.place_id else None,
        "poll": None,
    }

    if post.poll:
        vvo = viewer_poll_votes.get(post.poll.id) if viewer_poll_votes is not None else session.scalar(select(PollVote.option_id).where(PollVote.user_id == viewer_id, PollVote.poll_id == post.poll.id)) if viewer_id else None
        result["poll"] = serialize_poll(session, post.poll, viewer_id, vvo)

    return result


def serialize_comment(session: Session, comment: Comment, viewer_id: str | None = None, viewer_vote: int | None | object = _UNSET) -> dict[str, object]:
    # Callers that serialize many comments pass the viewer's votes, read at once.
    if viewer_vote is _UNSET:
        viewer_vote = get_viewer_vote(session, viewer_id, "comment", comment.id)
    reply_to_author = None
    if comment.reply_to and comment.reply_to.user:
        reply_to_author = comment.reply_to.user.anonymous_name

    return {
        "id": comment.id,
        "post_id": comment.post_id,
        "reply_to_id": comment.reply_to_id,
        "reply_to_author": reply_to_author,
        "content": comment.content,
        "media_url": comment.media_url,
        "created_at": comment.created_at.isoformat(),
        "deleted_at": comment.deleted_at.isoformat() if comment.deleted_at else None,
        "vote_score": comment.vote_score,
        "report_count": comment.report_count,
        "viewer_vote": viewer_vote,
        "author": serialize_user(comment.user),
    }


def serialize_notification(notif: Notification, post_id: str | None = None) -> dict[str, object]:
    """`post_id` is the post to open: the target itself, or for a reply or a
    vote on a comment, the post the comment belongs to (the app linked to
    /post/<comment id>, which does not exist)."""
    return {
        "id": notif.id,
        "kind": notif.kind,
        "source_user": serialize_user(notif.source_user) if notif.source_user else None,
        "target_type": notif.target_type,
        "target_id": notif.target_id,
        "post_id": post_id if post_id is not None else (notif.target_id if notif.target_type == "post" else None),
        "summary": notif.summary,
        "read_at": notif.read_at.isoformat() if notif.read_at else None,
        "created_at": notif.created_at.isoformat(),
    }


def _preview_last_message(msg: DirectMessage | None) -> str | None:
    """Best-effort preview for the conversation list sidebar."""
    if msg is None:
        return None
    if msg.encrypted_content:
        try:
            return decrypt_message(msg.encrypted_content)[:80]
        except Exception:
            return "[message unavailable]"
    return msg.content[:80] if msg.content else None


def message_visible_to(viewer_id: str):
    """A message is shown to its sender always, to the other person unless it
    was sent from ghost mode (see send_direct_message)."""
    return or_(DirectMessage.hidden_from_recipient.is_(False), DirectMessage.sender_id == viewer_id)


def serialize_conversation(session: Session, convo: Conversation, viewer_id: str) -> dict[str, object]:
    other_user = convo.user_b if convo.user_a_id == viewer_id else convo.user_a
    unread = session.scalar(
        select(func.count(DirectMessage.id)).where(
            DirectMessage.conversation_id == convo.id,
            DirectMessage.sender_id != viewer_id,
            DirectMessage.read_at.is_(None),
            message_visible_to(viewer_id),
        )
    ) or 0

    last_msg = session.scalar(
        select(DirectMessage)
        .where(DirectMessage.conversation_id == convo.id, message_visible_to(viewer_id))
        .order_by(DirectMessage.created_at.desc())
        .limit(1)
    )

    return {
        "id": convo.id,
        "other_user": serialize_user(other_user),
        "last_message": _preview_last_message(last_msg),
        "last_message_at": convo.last_message_at.isoformat(),
        "unread_count": unread,
    }


def serialize_direct_message(msg: DirectMessage) -> dict[str, object]:
    # For newly-sent messages we return decrypted plaintext so the UI can echo
    # it. Legacy rows without `encrypted_content` fall back to `content`.
    if msg.encrypted_content:
        try:
            plaintext = decrypt_message(msg.encrypted_content)
        except Exception:
            plaintext = "[message unavailable]"
    else:
        plaintext = msg.content
    return {
        "id": msg.id,
        "conversation_id": msg.conversation_id,
        "sender": serialize_user(msg.sender),
        "content": plaintext,
        "created_at": msg.created_at.isoformat(),
        "read_at": msg.read_at.isoformat() if msg.read_at else None,
    }


# ── Aura ───────────────────────────────────────────────────────────────────────

def apply_aura_change(
    session: Session, user_id: str, change: int, reason: str, target_id: str, target_type: str
) -> AuraHistory | None:
    if change == 0:
        return
    session.flush()
    user = session.scalar(update(User).where(User.id == user_id, User.is_banned.is_(False), User.is_deleted.is_(False)).values(aura=User.aura + change).returning(User).execution_options(populate_existing=True))
    if not user:
        return
    entry = AuraHistory(
            user_id=user_id,
            target_id=target_id,
            target_type=target_type,
            change=change,
            reason=reason,
        )
    session.add(entry)
    check_aura_milestone(session, user)
    return entry


# ── Viewer bootstrap ───────────────────────────────────────────────────────────

def ensure_viewer(session: Session, viewer_id: str | None, consent=None) -> User:
    """The viewer's account, or a new anonymous one. A new one is made together
    with the privacy notice it accepted (services/consent.py), in one commit."""
    if viewer_id:
        viewer = session.get(User, viewer_id)
        if viewer:
            return viewer
    for attempt in range(3):
        viewer = User(id=make_id("usr"), anonymous_name=generate_alias(session), username="City Insider", bio="New to the street.")
        session.add(viewer)
        try:
            if consent is not None:
                from .consent import apply_consent
                session.flush()                   # the account row first: the consent record points at it
                apply_consent(session, viewer, consent)
            session.commit()
        except IntegrityError:
            # Two sign-ups drew the same free alias in the same instant; the other one won.
            session.rollback()
            if attempt == 2:
                raise
            continue
        session.refresh(viewer)
        return viewer


# ── Ephemeral cleanup ──────────────────────────────────────────────────────────

def cleanup_expired_posts(session: Session) -> int:
    """Soft-delete ephemeral posts that have expired. Returns count."""
    # Compare column (stored naive) against a naive now; tz-awareness would
    # break SQLAlchemy's parameter binding against SQLite's naive columns.
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    expired = session.scalars(
        select(Post).where(
            Post.is_ephemeral.is_(True),
            Post.is_deleted.is_(False),
            Post.expires_at.isnot(None),
            Post.expires_at <= now,
        )
    ).all()
    for post in expired:
        post.is_deleted = True
    if expired:
        session.commit()
    return len(expired)


def _geocode_backend(place_name: str) -> tuple[float | None, float | None]:
    """Internal helper to resolve coordinates for a place name."""
    try:
        # Nominatim 1req/s limit check isn't strictly needed here if we
        # assume posts aren't created in bursts, but better to be safe.
        params = {"q": place_name, "format": "json", "limit": 1}
        headers = {"User-Agent": "Sheheri-Backend/1.0 (contact@sheheri.app)"}
        with httpx.Client(timeout=5.0) as client:
            resp = client.get("https://nominatim.openstreetmap.org/search", params=params, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                if data:
                    return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception:
        pass
    return None, None



# ── Feed (with cursor pagination) ─────────────────────────────────────────────

def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in km between two lat/lng points."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
def build_feed(session, viewer_id, search, category, place, sort, limit, cursor, user_lat=None, user_lng=None, radius_m=None, place_id=None):
    from .feed import build_feed as spatial_feed
    return spatial_feed(session, viewer_id, search, category, place, sort, limit, cursor, user_lat, user_lng, radius_m, place_id)


# ── Post detail ────────────────────────────────────────────────────────────────

def build_post_detail(session: Session, post_id: str, viewer_id: str | None) -> dict[str, object]:
    from ..visibility import post_visibility, comment_visibility
    post = session.scalar(select(Post).where(Post.id == post_id, post_visibility(viewer_id)))
    if not post or post.is_deleted:
        raise HTTPException(status_code=404, detail="Post not found.")

    blocked_ids = get_blocked_ids(session, viewer_id)
    if post.user_id in blocked_ids:
        raise HTTPException(status_code=404, detail="Post not found.")
    # Authors, replied-to comments and the viewer's votes are read for all the
    # comments at once. One by one, a post with 200 comments took 600 queries.
    comments = session.scalars(
        select(Comment)
        .where(Comment.post_id == post_id, comment_visibility(viewer_id))
        .options(selectinload(Comment.user), selectinload(Comment.reply_to).selectinload(Comment.user))
        .order_by(Comment.created_at.asc())
    ).all()
    filtered = [comment for comment in comments if comment.user_id not in blocked_ids]
    ids = [comment.id for comment in filtered]
    votes = dict(session.execute(select(Vote.target_id, Vote.net_addition).where(Vote.user_id == viewer_id, Vote.target_type == "comment", Vote.target_id.in_(ids))).all()) if viewer_id and ids else {}
    related = session.scalars(
        select(Post)
        .where(
            Post.id != post_id,
            post_visibility(viewer_id),
            Post.user_id.not_in(blocked_ids),
            or_(Post.place == post.place, Post.category == post.category),
        )
        .options(selectinload(Post.user), selectinload(Post.poll).selectinload(Poll.options))
        .limit(4)
    ).all()

    return {
        "post": serialize_post(session, post, viewer_id),
        "comments": [serialize_comment(session, comment, viewer_id, viewer_vote=votes.get(comment.id)) for comment in filtered],
        "related_posts": [serialize_post(session, other, viewer_id) for other in related],
    }


# ── Profile ────────────────────────────────────────────────────────────────────

# The own profile lists this many of the newest posts and saves; the counts in
# `stats` are the full numbers. An account with 44,000 posts took 5 s to open.
PROFILE_LIST_LIMIT = 100


def build_profile(session: Session, user_id: str, viewer_id: str | None) -> dict[str, object]:
    from .aura import RULES, lifetime_summary, publication_status
    from ..visibility import post_visibility
    if viewer_id != user_id:
        raise HTTPException(status_code=403, detail="Detailed profile is private.")
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    with_state = (selectinload(Post.user), selectinload(Post.poll).selectinload(Poll.options))
    own_posts = select(Post).where(Post.user_id == user_id, post_visibility(viewer_id))
    posts = session.scalars(own_posts.order_by(Post.created_at.desc()).limit(PROFILE_LIST_LIMIT).options(*with_state)).all()
    post_total = session.scalar(select(func.count()).select_from(own_posts.subquery())) or 0
    saves = select(Bookmark).join(Post).where(Bookmark.user_id == user_id, post_visibility(viewer_id), Post.user_id.not_in(get_blocked_ids(session, viewer_id)))
    bookmarks = session.scalars(
        saves.order_by(Bookmark.saved_at.desc()).limit(PROFILE_LIST_LIMIT)
        .options(selectinload(Bookmark.post).selectinload(Post.user), selectinload(Bookmark.post).selectinload(Post.poll).selectinload(Poll.options))
    ).all()
    bookmark_total = session.scalar(select(func.count()).select_from(saves.subquery())) or 0
    aura_events = session.scalars(
        select(AuraHistory).where(AuraHistory.user_id == user_id).order_by(AuraHistory.created_at.desc()).limit(12)
    ).all()
    blocks = session.scalars(select(Block).where(Block.blocker_id == user_id, Block.status == "active")).all()
    comment_total = session.scalar(
        select(func.count(Comment.id)).where(Comment.user_id == user_id, Comment.is_deleted.is_(False))
    ) or 0
    discoveries = session.scalars(select(Place).where(Place.creator_id == user_id, Place.status != "withdrawn").order_by(Place.created_at.desc())).all()

    saved_posts = [bookmark.post for bookmark in bookmarks if bookmark.post]
    serialized = serialize_posts(session, [*posts, *saved_posts], viewer_id)
    blocked_users = session.scalars(select(User).where(User.id.in_([item.blocked_id for item in blocks]))).all() if blocks else []
    return {
        "viewer": serialize_user(user, private=True),
        "can_edit": viewer_id == user_id,
        "stats": {
            "posts": int(post_total),
            "comments": int(comment_total),
            "bookmarks": int(bookmark_total),
            "aura": user.aura,
            "blocks": len(blocks),
            "discoveries": sum(p.status == "approved" for p in discoveries),
            "pending_places": sum(p.status == "pending" for p in discoveries),
        },
        "posts": [serialized[post.id] for post in posts],
        "discoveries": [{"id": p.id, "name": p.name, "category": p.category, "status": p.status, "show_credit": p.show_credit, "review_note": p.review_note, "created_at": p.created_at.isoformat()} for p in discoveries],
        "aura_rules": RULES,
        "lifetime_interactions": lifetime_summary(session, user_id),
        "aura_status": publication_status(session, user_id),
        "bookmarks": [serialized[post.id] for post in saved_posts],
        "aura_history": [
            {
                "id": event.id,
                "target_id": event.target_id,
                "target_type": event.target_type,
                "change": event.change,
                "reason": event.reason,
                "created_at": event.created_at.isoformat(),
            }
            for event in aura_events
        ],
        "blocked_users": [serialize_user(blocked) for blocked in blocked_users],
    }


def serialize_posts(session: Session, posts: list[Post], viewer_id: str | None) -> dict[str, dict[str, object]]:
    """Many posts with the viewer's votes, saves and poll choices read at once
    (one query each), instead of about four queries per post. An account with
    1,000 posts needed about 4,000 queries to open its own profile."""
    ids = list({post.id for post in posts})
    if not ids:
        return {}
    votes = dict(session.execute(select(Vote.target_id, Vote.net_addition).where(Vote.user_id == viewer_id, Vote.target_type == "post", Vote.target_id.in_(ids))).all()) if viewer_id else {}
    saved = set(session.scalars(select(Bookmark.post_id).where(Bookmark.user_id == viewer_id, Bookmark.post_id.in_(ids))).all()) if viewer_id else set()
    poll_ids = list({post.poll.id for post in posts if post.poll})
    poll_votes = dict(session.execute(select(PollVote.poll_id, PollVote.option_id).where(PollVote.user_id == viewer_id, PollVote.poll_id.in_(poll_ids))).all()) if viewer_id and poll_ids else {}
    return {
        post.id: serialize_post(session, post, viewer_id, viewer_vote=votes.get(post.id), viewer_bookmarked=post.id in saved, viewer_poll_votes=poll_votes)
        for post in posts
    }


def soft_delete_comment(session: Session, comment: Comment) -> bool:
    """Hide a comment and take it out of its post's count (comment_count counts
    the comments people can see). Once only: a second call changes nothing."""
    if comment.is_deleted:
        return False
    comment.is_deleted = True
    comment.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
    session.execute(update(Post).where(Post.id == comment.post_id, Post.comment_count > 0)
                    .values(comment_count=Post.comment_count - 1))
    return True


# ── Voting ─────────────────────────────────────────────────────────────────────

def toggle_vote(session: Session, viewer_id: str, target_type: str, target_id: str, value: int) -> tuple[dict[str, object], int]:
    """Set the desired vote state atomically; kept name for seed compatibility."""
    if value not in (-1, 0, 1):
        raise HTTPException(status_code=422, detail="Invalid vote state.")
    target = visible_content(session, viewer_id, target_type, target_id)
    # Same-target mutations serialize before reading the existing vote/count.
    target = session.scalar(select(type(target)).where(type(target).id == target_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    owner_id = getattr(target, "user_id", target.id)
    session.scalar(select(User).where(User.id == owner_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if owner_id == viewer_id:
        raise HTTPException(status_code=400, detail="You cannot vote on your own content.")

    existing = session.scalar(
        select(Vote).where(Vote.user_id == viewer_id, Vote.target_type == target_type, Vote.target_id == target_id)
    )
    current_value = existing.net_addition if existing else 0

    if current_value == value:
        payload = serialize_post(session, target, viewer_id) if isinstance(target, Post) else serialize_comment(session, target, viewer_id)
        # Nothing to write. End the transaction now: it holds the item's and the
        # author's row locks, and a double tap must not keep the next voter waiting.
        session.rollback()
        return payload, value
    if existing and existing.net_addition in (-1, 1) and isinstance(target, (Post, Comment)):
        # A vote stored before the receipt ledger existed has no receipt yet.
        # Write it from the row's own timestamp before the row is changed or
        # removed, or that first interaction would vanish and free a slot in
        # the daily cap. For any later vote this finds the receipt and stops.
        from .aura import record_interaction
        record_interaction(session, viewer_id, target.user_id, target_type, target.id, "likes" if existing.net_addition == 1 else "dislikes", first_seen_at=existing.created_at)
    if existing and value == 0:
        session.delete(existing)
        next_value = 0
    elif existing:
        existing.net_addition = value
        next_value = value
    else:
        session.add(Vote(user_id=viewer_id, target_type=target_type, target_id=target_id, net_addition=value))
        next_value = value

    delta = next_value - current_value
    if isinstance(target, (Post, Comment)):
        target.vote_score += delta
        # Only the first nonzero reaction is lifetime reputation evidence.
        # Removing/switching/retrying never generates another receipt.
        if next_value:
            from .aura import record_interaction
            record_interaction(session, viewer_id, target.user_id, target_type, target.id, "likes" if next_value == 1 else "dislikes")

        # Notify the content owner, once per person and item: an upvote taken
        # back and given again is not news.
        if next_value == 1 and not already_notified(session, owner_id, "vote", viewer_id, target_type, target_id):
            voter = session.get(User, viewer_id)
            create_notification(
                session, owner_id, "vote", viewer_id, target_type, target_id,
                f"{voter.anonymous_name if voter else 'Someone'} upvoted your {target_type}",
            )

    session.commit()
    session.refresh(target)
    payload = serialize_post(session, target, viewer_id) if isinstance(target, Post) else serialize_comment(session, target, viewer_id)
    return payload, next_value


# ── Bookmarks ──────────────────────────────────────────────────────────────────

def toggle_bookmark(session: Session, viewer_id: str, post_id: str, saved: bool | None = None) -> dict[str, object]:
    """Flip the viewer's save, or with `saved` given, set it to that state.

    The desired-state form is safe to retry: asking for the state the save is
    already in changes nothing.
    """
    post = visible_content(session, viewer_id, "post", post_id)
    post = session.scalar(select(Post).where(Post.id == post_id).with_for_update(key_share=True).execution_options(populate_existing=True))

    session.scalar(select(User).where(User.id == post.user_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    existing = session.scalar(select(Bookmark).where(Bookmark.user_id == viewer_id, Bookmark.post_id == post_id))
    if saved is not None and saved == (existing is not None):
        payload = {"saved": saved, "post": serialize_post(session, post, viewer_id)}
        session.rollback()   # nothing changed: free the post and author locks at once
        return payload
    if existing:
        # Same reason as in toggle_vote: a save from before the receipt ledger
        # keeps its first-seen time when the save itself is removed.
        from .aura import record_interaction
        record_interaction(session, viewer_id, post.user_id, "post", post.id, "bookmarks", first_seen_at=existing.saved_at)
        session.delete(existing)
        post.bookmark_count = max(post.bookmark_count - 1, 0)
        saved = False
    else:
        session.add(Bookmark(user_id=viewer_id, post_id=post_id))
        post.bookmark_count += 1
        saved = True
        from .aura import record_interaction
        record_interaction(session, viewer_id, post.user_id, "post", post.id, "bookmarks")

        # Notify the post author, once per person and post: saving, unsaving
        # and saving again notified the author every time.
        if not already_notified(session, post.user_id, "bookmark", viewer_id, "post", post.id):
            viewer = session.get(User, viewer_id)
            create_notification(
                session, post.user_id, "bookmark", viewer_id, "post", post.id,
                f"{viewer.anonymous_name if viewer else 'Someone'} saved your story",
            )

    session.commit()
    session.refresh(post)
    return {"saved": saved, "post": serialize_post(session, post, viewer_id)}


# ── Reports ────────────────────────────────────────────────────────────────────

def create_report(session: Session, viewer_id: str, target_type: str, target_id: str, description: str) -> dict[str, object]:
    target = visible_content(session, viewer_id, target_type, target_id)
    # Serialize same-target reports to avoid duplicate increments on retries.
    target = session.scalar(select(type(target)).where(type(target).id == target_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    existing = session.scalar(select(Report).where(Report.reporter_id == viewer_id, Report.target_type == target_type, Report.target_id == target_id))
    if existing:
        session.rollback()   # nothing changed: free the item's lock at once
        return {"status": "already_submitted"}
    session.add(Report(reporter_id=viewer_id, target_type=target_type, target_id=target_id, description=description))
    if isinstance(target, (Post, Comment)):
        target.report_count += 1
        # Reports create review evidence; a count alone cannot establish abuse.
    session.commit()
    return {"status": "submitted"}


# ── Blocks ─────────────────────────────────────────────────────────────────────

def toggle_block(session: Session, viewer_id: str, blocked_id: str) -> dict[str, object]:
    if viewer_id == blocked_id:
        raise HTTPException(status_code=400, detail="You cannot block yourself.")
    blocked_user = session.get(User, blocked_id)
    if not blocked_user:
        raise HTTPException(status_code=404, detail="User not found.")

    # One toggle at a time per person, so a double tap flips twice instead of
    # two inserts racing into the unique key (a server error).
    session.scalar(select(User.id).where(User.id == viewer_id).with_for_update(key_share=True))
    record = session.scalar(select(Block).where(Block.blocker_id == viewer_id, Block.blocked_id == blocked_id))
    if record and record.status == "active":
        record.status = "released"
        active = False
    elif record:
        record.status = "active"
        record.blocked_at = datetime.now(timezone.utc).replace(tzinfo=None)
        active = True
    else:
        session.add(Block(blocker_id=viewer_id, blocked_id=blocked_id))
        active = True
    session.commit()
    return {"blocked": active, "blocked_user": serialize_user(blocked_user)}


# ── Trending ───────────────────────────────────────────────────────────────────

def build_trending(session: Session, hours: int = 24, viewer_id: str | None = None) -> dict[str, object]:
    from ..visibility import post_visibility, user_visibility
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)
    # Only the columns the ranking needs. A day held 40,000 posts at 100,000
    # people, and loading them as whole objects took 6.8 seconds.
    recent_posts = session.execute(
        select(Post.place, Post.tags, Post.user_id, Post.vote_score,
               (Post.vote_score + Post.comment_count * 2 + Post.bookmark_count * 3).label("score"))
        .where(post_visibility(viewer_id), Post.created_at >= cutoff)
    ).all()

    place_scores: dict[str, float] = {}
    tag_scores: dict[str, float] = {}
    for post in recent_posts:
        score = post.score
        place_scores[post.place] = place_scores.get(post.place, 0) + score
        for tag in split_tags(post.tags):
            tag_scores[tag] = tag_scores.get(tag, 0) + score

    top_places = sorted(place_scores.items(), key=lambda x: x[1], reverse=True)[:10]
    top_tags = sorted(tag_scores.items(), key=lambda x: x[1], reverse=True)[:10]

    # Aura leaderboard
    top_users = session.scalars(
        select(User).where(user_visibility(viewer_id))
        .order_by(User.aura.desc()).limit(10)
    ).all()

    # Aura leaderboard per place
    place_leaders: dict[str, dict[str, object]] = {}
    for place_name, _ in top_places[:5]:
        place_posts = [p for p in recent_posts if p.place == place_name]
        user_aura_in_place: dict[str, int] = {}
        for p in place_posts:
            user_aura_in_place[p.user_id] = user_aura_in_place.get(p.user_id, 0) + p.vote_score
        if user_aura_in_place:
            top_uid = max(user_aura_in_place, key=user_aura_in_place.get)
            top_user = session.get(User, top_uid)
            if top_user:
                place_leaders[place_name] = {
                    "user": serialize_user(top_user),
                    "score": user_aura_in_place[top_uid],
                }

    return {
        "period_hours": hours,
        "top_places": [{"name": name, "score": score} for name, score in top_places],
        "top_tags": [{"name": name, "score": score} for name, score in top_tags],
        "aura_leaderboard": [serialize_user(u) for u in top_users],
        "place_legends": place_leaders,
    }


# ── Polls ──────────────────────────────────────────────────────────────────────

def cast_poll_vote(session: Session, viewer_id: str, poll_id: str, option_id: str) -> dict[str, object]:
    # Votes on one poll take turns: the "has this person voted" check and the
    # counters were read and written by several requests at once, which lost
    # counts and let a double tap hit the unique key.
    poll = session.scalar(select(Poll).where(Poll.id == poll_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not poll:
        raise HTTPException(status_code=404, detail="Poll not found.")
    visible_content(session, viewer_id, "post", poll.post_id)
    if poll.closes_at and datetime.now(timezone.utc).replace(tzinfo=None) > poll.closes_at:
        raise HTTPException(status_code=400, detail="This poll has closed.")

    option = session.get(PollOption, option_id)
    if not option or option.poll_id != poll_id:
        raise HTTPException(status_code=400, detail="Invalid poll option.")

    existing = session.scalar(
        select(PollVote).where(PollVote.poll_id == poll_id, PollVote.user_id == viewer_id)
    )
    if existing and existing.option_id == option_id:
        pass   # the same choice again: nothing to count
    elif existing:
        # Change vote
        session.execute(update(PollOption).where(PollOption.id == existing.option_id, PollOption.vote_count > 0).values(vote_count=PollOption.vote_count - 1))
        existing.option_id = option_id
        session.execute(update(PollOption).where(PollOption.id == option_id).values(vote_count=PollOption.vote_count + 1))
    else:
        session.add(PollVote(poll_id=poll_id, option_id=option_id, user_id=viewer_id))
        session.execute(update(PollOption).where(PollOption.id == option_id).values(vote_count=PollOption.vote_count + 1))

    # Notify the post author of a first vote only: a changed vote, or the same
    # option tapped again, used to send another "voted on your poll" each time.
    post = poll.post
    if post and existing is None:
        voter = session.get(User, viewer_id)
        create_notification(
            session, post.user_id, "poll_vote", viewer_id, "post", post.id,
            f"{voter.anonymous_name if voter else 'Someone'} voted on your poll",
        )

    session.commit()
    session.refresh(poll)
    # With the viewer's choice: without it the app could not show which option
    # was picked, nor the results, until the page was reloaded.
    return {"poll": serialize_poll(session, poll, viewer_id, option_id)}


# ── Direct Messages ────────────────────────────────────────────────────────────

def get_or_create_conversation(session: Session, user_a_id: str, user_b_id: str) -> Conversation:
    # Normalize ordering so we don't get duplicate conversations
    a, b = sorted([user_a_id, user_b_id])
    find = select(Conversation).where(Conversation.user_a_id == a, Conversation.user_b_id == b)
    convo = session.scalar(find)
    if not convo:
        try:
            with session.begin_nested():
                convo = Conversation(user_a_id=a, user_b_id=b)
                session.add(convo)
        except IntegrityError:
            # The other person opened it in the same instant: use theirs.
            convo = session.scalar(find)
        session.commit()
        session.refresh(convo)
    return convo


def refuse_blocked_message(session: Session, sender_id: str, recipient_id: str) -> None:
    """No messages across a block, in either direction."""
    if session.scalar(select(Block.id).where(Block.blocker_id == recipient_id, Block.blocked_id == sender_id, Block.status == "active").limit(1)):
        raise HTTPException(status_code=403, detail="This person has blocked you.")
    if session.scalar(select(Block.id).where(Block.blocker_id == sender_id, Block.blocked_id == recipient_id, Block.status == "active").limit(1)):
        raise HTTPException(status_code=403, detail="You blocked this person. Unblock them to send a message.")


def send_direct_message(session: Session, sender_id: str, conversation_id: str, content: str, receipt_key: str | None = None) -> dict[str, object]:
    from . import receipts
    done = receipts.earlier(session, sender_id, receipt_key, "message")
    if done:     # sent before; only the answer was lost
        return serialize_direct_message(session.get(DirectMessage, done))
    convo = session.get(Conversation, conversation_id)
    if not convo:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if sender_id not in (convo.user_a_id, convo.user_b_id):
        raise HTTPException(status_code=403, detail="You are not part of this conversation.")

    recipient_id = convo.user_b_id if convo.user_a_id == sender_id else convo.user_a_id
    refuse_blocked_message(session, sender_id, recipient_id)

    # Task 6: encrypt at rest. `content` keeps a placeholder so the existing
    # NOT NULL constraint on that column holds; real plaintext lives only in
    # `encrypted_content` (Fernet token). serialize_conversation and the
    # messages router decrypt on read.
    cipher = encrypt_message(content)
    sender = session.get(User, sender_id)
    # From ghost mode a message is kept for its sender, who sees it as sent like
    # everything else they do, and is never shown to the recipient. It used to
    # arrive in the recipient's inbox (only its notification was suppressed),
    # which let a shadowbanned account keep messaging people.
    hidden = bool(sender is not None and not sender.is_banned and sender.moderation_status == "ghost_mode")
    msg = DirectMessage(
        conversation_id=conversation_id,
        sender_id=sender_id,
        content=stored_ciphertext_placeholder(),
        encrypted_content=cipher,
        hidden_from_recipient=hidden,
    )
    session.add(msg)
    if not hidden:
        convo.last_message_at = datetime.now(timezone.utc).replace(tzinfo=None)

    # Notify recipient
    create_notification(
        session, recipient_id, "dm", sender_id, "conversation", conversation_id,
        f"{sender.anonymous_name if sender else 'Someone'} sent you a message",
    )

    session.flush()
    receipts.remember(session, sender_id, receipt_key, "message", msg.id)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        done = receipts.earlier(session, sender_id, receipt_key, "message")
        if not done:
            raise
        msg = session.get(DirectMessage, done)
    session.refresh(msg)
    return serialize_direct_message(msg)


def new_conversations_today(session: Session, user_id: str) -> int:
    """Conversations this person opened (sent the first message of) in the last 24 hours."""
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
    first_sender = (select(DirectMessage.sender_id).where(DirectMessage.conversation_id == Conversation.id)
                    .order_by(DirectMessage.created_at, DirectMessage.id).limit(1).scalar_subquery())
    return session.scalar(select(func.count()).select_from(Conversation).where(
        or_(Conversation.user_a_id == user_id, Conversation.user_b_id == user_id),
        Conversation.created_at >= since,
        first_sender == user_id,
    )) or 0


# ── Admin / Moderation ─────────────────────────────────────────────────────────

def handle_report_action(
    session: Session,
    admin_id: str,
    report_id: str,
    action: str,
    reason: str,
    close_all: bool = False,
) -> dict[str, object]:
    admin = session.get(User, admin_id)
    if not admin or not admin.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required.")

    report = session.scalar(select(Report).where(Report.id == report_id).with_for_update().execution_options(populate_existing=True))
    if not report:
        raise HTTPException(status_code=404, detail="Report not found.")
    if report.status != "open":
        raise HTTPException(status_code=400, detail="Report already resolved.")

    report.status = action
    report.reviewed_by = admin_id
    report.resolved_at = datetime.now(timezone.utc).replace(tzinfo=None)

    target = None
    if report.target_type in ("post", "comment"):
        target = get_target(session, report.target_type, report.target_id)
        if target:
            target = session.scalar(select(type(target)).where(type(target).id == target.id).with_for_update(key_share=True).execution_options(populate_existing=True))

    if action == "delete_content" and target and isinstance(target, (Post, Comment)):
        if isinstance(target, Comment):
            soft_delete_comment(session, target)
        target.is_deleted = True
        owner_id = target.user_id
        penalty_id = f"content:{report.target_type}:{target.id}"
        already_penalised = session.scalar(select(AuraHistory.id).where(AuraHistory.user_id == owner_id, AuraHistory.target_type == report.target_type, AuraHistory.target_id == target.id, AuraHistory.reason.like("content removed by moderator:%")).limit(1))
        if not already_penalised:
            # One penalty per removed item, however many reports named it and
            # however many moderators act on them at once: the key is derived
            # from the item and the database accepts it a single time.
            claim(session, AuraPenalty, penalty_id=penalty_id, user_id=owner_id, admin_id=admin_id, target_type=report.target_type, target_id=target.id, amount=MODERATION_REMOVAL_PENALTY, reason=reason)
        from .aura import refresh_aura
        refresh_aura(session, owner_id, "Moderator adjustment", slot="moderation:" + report.id)

    elif action == "ban_user":
        if report.target_type == "user":
            ban_target = session.get(User, report.target_id)
        elif target:
            ban_target = session.get(User, target.user_id)
        else:
            ban_target = None
        if ban_target:
            from .moderation import set_account_status
            ban_target = session.scalar(select(User).where(User.id == ban_target.id).with_for_update(key_share=True).execution_options(populate_existing=True))
            if ban_target.is_admin:
                raise HTTPException(status_code=409, detail="Admin accounts require owner review.")
            set_account_status(session, ban_target, "banned", admin_id=admin_id, reason=reason, notify=False)
            from .aura import refresh_aura
            refresh_aura(session, ban_target.id, "Moderator ban", slot="ban:" + report.id)

    elif action == "warn":
        warned_user_id = report.target_id if report.target_type == "user" else (target.user_id if target else None)
        if warned_user_id:
            from .moderation import current_status, set_account_status
            # Locked read: another moderator may be changing this account now.
            warned = session.scalar(select(User).where(User.id == warned_user_id).with_for_update(key_share=True).execution_options(populate_existing=True))
            # A warning is the first step only. It must not lift an account
            # that is already in ghost mode back up to "warning".
            if warned and current_status(warned) == "active":
                set_account_status(session, warned, "warning", admin_id=admin_id, reason=reason, notify=False)
            create_notification(
                session, warned_user_id, "warning", admin_id, report.target_type, report.target_id,
                f"Moderator warning: {reason or 'Please review community guidelines.'}",
            )

    closed = 1
    if close_all:
        # The decision is about the item: the other open reports on it are
        # answered by it too (their side effects, such as a penalty, are not repeated).
        closed += session.execute(update(Report).where(
            Report.target_type == report.target_type, Report.target_id == report.target_id,
            Report.status == "open", Report.id != report.id,
        ).values(status=action, reviewed_by=admin_id, resolved_at=report.resolved_at)).rowcount or 0
    session.commit()
    return {"report_id": report.id, "status": report.status, "action": action, "closed": closed}
