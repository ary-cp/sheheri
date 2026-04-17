from __future__ import annotations

from collections import Counter
from datetime import datetime
from random import choice, randint

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import AuraHistory, Block, Bookmark, Comment, Post, Report, User, Vote


ADJECTIVES = [
    "midnight",
    "quiet",
    "neon",
    "hidden",
    "restless",
    "local",
    "velvet",
    "street",
    "silver",
    "amber",
]

NOUNS = [
    "signal",
    "poet",
    "rider",
    "echo",
    "sparrow",
    "window",
    "pulse",
    "cipher",
    "lantern",
    "atlas",
]


def serialize_user(user: User) -> dict[str, object]:
    return {
        "id": user.id,
        "username": user.username,
        "anonymous_name": user.anonymous_name,
        "bio": user.bio,
        "pronouns": user.pronouns,
        "age": user.age,
        "profile_image": user.profile_image,
        "created_at": user.created_at.isoformat(),
        "is_deleted": user.is_deleted,
        "is_banned": user.is_banned,
        "aura": user.aura,
    }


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


def generate_alias(session: Session) -> str:
    while True:
        alias = f"{choice(ADJECTIVES)}_{choice(NOUNS)}_{randint(11, 999)}"
        existing = session.scalar(select(User).where(User.anonymous_name == alias))
        if not existing:
            return alias


def get_target(session: Session, target_type: str, target_id: str) -> Post | Comment | User:
    model_map = {"post": Post, "comment": Comment, "user": User}
    model = model_map.get(target_type)
    if not model:
        raise HTTPException(status_code=400, detail="Unsupported target type.")
    target = session.get(model, target_id)
    if not target:
        raise HTTPException(status_code=404, detail=f"{target_type.title()} not found.")
    return target


def get_blocked_ids(session: Session, viewer_id: str | None) -> set[str]:
    if not viewer_id:
        return set()
    rows = session.scalars(
        select(Block.blocked_id).where(Block.blocker_id == viewer_id, Block.status == "active")
    ).all()
    return set(rows)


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


def serialize_post(session: Session, post: Post, viewer_id: str | None = None) -> dict[str, object]:
    return {
        "id": post.id,
        "title": post.title,
        "content": post.content,
        "image_url": post.image_url,
        "tags": split_tags(post.tags),
        "place": post.place,
        "category": post.category,
        "created_at": post.created_at.isoformat(),
        "vote_score": post.vote_score,
        "comment_count": post.comment_count,
        "bookmark_count": post.bookmark_count,
        "report_count": post.report_count,
        "viewer_vote": get_viewer_vote(session, viewer_id, "post", post.id),
        "viewer_bookmarked": is_bookmarked(session, viewer_id, post.id),
        "author": serialize_user(post.user),
    }


def serialize_comment(session: Session, comment: Comment, viewer_id: str | None = None) -> dict[str, object]:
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
        "viewer_vote": get_viewer_vote(session, viewer_id, "comment", comment.id),
        "author": serialize_user(comment.user),
    }


def apply_aura_change(
    session: Session, user_id: str, change: int, reason: str, target_id: str, target_type: str
) -> None:
    if change == 0:
        return
    user = session.get(User, user_id)
    if not user:
        return
    user.aura += change
    session.add(
        AuraHistory(
            user_id=user_id,
            target_id=target_id,
            target_type=target_type,
            change=change,
            reason=reason,
        )
    )


def ensure_viewer(session: Session, viewer_id: str | None) -> User:
    if viewer_id:
        viewer = session.get(User, viewer_id)
        if viewer:
            return viewer
    viewer = User(anonymous_name=generate_alias(session), username="City Insider", bio="New to the street.")
    session.add(viewer)
    session.commit()
    session.refresh(viewer)
    return viewer


def build_feed(
    session: Session,
    viewer_id: str | None,
    search: str | None,
    category: str | None,
    place: str | None,
    sort: str,
    limit: int,
) -> dict[str, object]:
    blocked_ids = get_blocked_ids(session, viewer_id)
    stmt = select(Post).where(Post.is_deleted.is_(False))
    if blocked_ids:
        stmt = stmt.where(Post.user_id.not_in(blocked_ids))

    if search:
        token = f"%{search.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Post.title).like(token),
                func.lower(Post.content).like(token),
                func.lower(Post.place).like(token),
                func.lower(Post.tags).like(token),
            )
        )
    if category and category.lower() != "all":
        stmt = stmt.where(Post.category == category)
    if place and place.lower() != "all":
        stmt = stmt.where(Post.place == place)

    posts = session.scalars(stmt).all()
    now = datetime.utcnow()

    def rank(item: Post) -> float:
        age_hours = max((now - item.created_at).total_seconds() / 3600, 1.0)
        if sort == "fresh":
            return item.created_at.timestamp()
        if sort == "aura":
            return float(item.user.aura)
        return (
            item.vote_score * 4
            + item.comment_count * 2.5
            + item.bookmark_count * 3
            + (10 / (age_hours ** 0.35))
        )

    ranked = sorted(posts, key=rank, reverse=True)[:limit]
    place_counts = Counter(post.place for post in posts)
    tag_counts = Counter(tag for post in posts for tag in split_tags(post.tags))
    categories = sorted({post.category for post in posts})
    spotlight = max((post.user for post in posts), key=lambda user: user.aura, default=None)

    return {
        "posts": [serialize_post(session, post, viewer_id) for post in ranked],
        "filters": {
            "categories": categories,
            "places": [name for name, _count in place_counts.most_common(8)],
            "top_tags": [{"name": name, "count": count} for name, count in tag_counts.most_common(8)],
        },
        "spotlight": serialize_user(spotlight) if spotlight else None,
        "stats": {
            "total_posts": len(posts),
            "total_places": len(place_counts),
            "total_tags": len(tag_counts),
        },
    }


def build_post_detail(session: Session, post_id: str, viewer_id: str | None) -> dict[str, object]:
    post = session.get(Post, post_id)
    if not post or post.is_deleted:
        raise HTTPException(status_code=404, detail="Post not found.")

    blocked_ids = get_blocked_ids(session, viewer_id)
    comments = session.scalars(
        select(Comment)
        .where(Comment.post_id == post_id, Comment.is_deleted.is_(False))
        .order_by(Comment.created_at.asc())
    ).all()
    filtered = [comment for comment in comments if comment.user_id not in blocked_ids]
    related = session.scalars(
        select(Post)
        .where(
            Post.id != post_id,
            Post.is_deleted.is_(False),
            or_(Post.place == post.place, Post.category == post.category),
        )
        .limit(4)
    ).all()

    return {
        "post": serialize_post(session, post, viewer_id),
        "comments": [serialize_comment(session, comment, viewer_id) for comment in filtered],
        "related_posts": [serialize_post(session, other, viewer_id) for other in related],
    }


def build_profile(session: Session, user_id: str, viewer_id: str | None) -> dict[str, object]:
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    posts = session.scalars(
        select(Post).where(Post.user_id == user_id, Post.is_deleted.is_(False)).order_by(Post.created_at.desc())
    ).all()
    bookmarks = session.scalars(
        select(Bookmark).where(Bookmark.user_id == user_id).order_by(Bookmark.saved_at.desc())
    ).all()
    aura_events = session.scalars(
        select(AuraHistory).where(AuraHistory.user_id == user_id).order_by(AuraHistory.created_at.desc()).limit(12)
    ).all()
    blocks = session.scalars(select(Block).where(Block.blocker_id == user_id, Block.status == "active")).all()
    comment_total = session.scalar(
        select(func.count(Comment.id)).where(Comment.user_id == user_id, Comment.is_deleted.is_(False))
    ) or 0

    return {
        "viewer": serialize_user(user),
        "can_edit": viewer_id == user_id,
        "stats": {
            "posts": len(posts),
            "comments": int(comment_total),
            "bookmarks": len(bookmarks),
            "aura": user.aura,
            "blocks": len(blocks),
        },
        "posts": [serialize_post(session, post, viewer_id) for post in posts],
        "bookmarks": [serialize_post(session, bookmark.post, viewer_id) for bookmark in bookmarks if bookmark.post],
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
        "blocked_users": [serialize_user(session.get(User, item.blocked_id)) for item in blocks if session.get(User, item.blocked_id)],
    }


def toggle_vote(session: Session, viewer_id: str, target_type: str, target_id: str, value: int) -> tuple[dict[str, object], int]:
    target = get_target(session, target_type, target_id)
    owner_id = getattr(target, "user_id", target.id)
    if owner_id == viewer_id:
        raise HTTPException(status_code=400, detail="You cannot vote on your own content.")

    existing = session.scalar(
        select(Vote).where(Vote.user_id == viewer_id, Vote.target_type == target_type, Vote.target_id == target_id)
    )
    current_value = existing.net_addition if existing else 0

    if existing and existing.net_addition == value:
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
        apply_aura_change(session, target.user_id, delta, f"{target_type} vote update", target.id, target_type)

    session.commit()
    session.refresh(target)
    payload = serialize_post(session, target, viewer_id) if isinstance(target, Post) else serialize_comment(session, target, viewer_id)
    return payload, next_value


def toggle_bookmark(session: Session, viewer_id: str, post_id: str) -> dict[str, object]:
    post = session.get(Post, post_id)
    if not post or post.is_deleted:
        raise HTTPException(status_code=404, detail="Post not found.")

    existing = session.scalar(select(Bookmark).where(Bookmark.user_id == viewer_id, Bookmark.post_id == post_id))
    if existing:
        session.delete(existing)
        post.bookmark_count = max(post.bookmark_count - 1, 0)
        apply_aura_change(session, post.user_id, -2, "bookmark removed", post.id, "post")
        saved = False
    else:
        session.add(Bookmark(user_id=viewer_id, post_id=post_id))
        post.bookmark_count += 1
        apply_aura_change(session, post.user_id, 2, "story bookmarked", post.id, "post")
        saved = True

    session.commit()
    session.refresh(post)
    return {"saved": saved, "post": serialize_post(session, post, viewer_id)}


def create_report(session: Session, viewer_id: str, target_type: str, target_id: str, description: str) -> dict[str, object]:
    target = get_target(session, target_type, target_id)
    session.add(Report(reporter_id=viewer_id, target_type=target_type, target_id=target_id, description=description))
    if isinstance(target, (Post, Comment)):
        target.report_count += 1
    session.commit()
    return {"status": "submitted"}


def toggle_block(session: Session, viewer_id: str, blocked_id: str) -> dict[str, object]:
    if viewer_id == blocked_id:
        raise HTTPException(status_code=400, detail="You cannot block yourself.")
    blocked_user = session.get(User, blocked_id)
    if not blocked_user:
        raise HTTPException(status_code=404, detail="User not found.")

    record = session.scalar(select(Block).where(Block.blocker_id == viewer_id, Block.blocked_id == blocked_id))
    if record and record.status == "active":
        record.status = "released"
        active = False
    elif record:
        record.status = "active"
        record.blocked_at = datetime.utcnow()
        active = True
    else:
        session.add(Block(blocker_id=viewer_id, blocked_id=blocked_id))
        active = True
    session.commit()
    return {"blocked": active, "blocked_user": serialize_user(blocked_user)}
