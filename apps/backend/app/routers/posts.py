from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Request
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_current_user, get_optional_user
from ..models import Comment, Place, Poll, PollOption, Post, User
from ..spatial import coarse_point, point_text
from ..services.retention import evidence_until, queue_media
from ..services.feed import build_feed as spatial_feed
from ..services.moderation import evaluate_user_task
from ..rate_limit import limiter
from ..schemas import BlockToggle, BookmarkToggle, CommentCreate, PostCreate, ReportCreate, VoteCreate
from ..services import receipts
from ..services.social import (
    _geocode_backend,
    _haversine_km,
    build_feed,
    build_post_detail,
    create_notification,
    create_report,
    get_blocked_ids,
    join_tags,
    serialize_comment,
    serialize_post,
    soft_delete_comment,
    toggle_block,
    toggle_bookmark,
    toggle_vote,
    visible_content,
)


router = APIRouter(prefix="/api", tags=["content"], route_class=ReleaseSessionRoute)


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "Sheheri Python backend is running."}


@router.get("/ready", include_in_schema=False)
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    """For a load balancer or uptime check: 200 only when the database answers
    (503 with Retry-After otherwise, from the OperationalError handler).
    /api/health stays a liveness check that never touches the database."""
    db.execute(text("SELECT 1"))
    return {"status": "ready"}


@router.get("/feed")
def get_feed(
    search: str | None = Query(default=None, max_length=100),
    category: str | None = Query(default=None, max_length=60),
    place: str | None = Query(default=None, max_length=120),
    sort: str = Query(default="fresh"),
    limit: int = Query(default=18, ge=1, le=48),
    cursor: str | None = Query(default=None),
    user_lat: float | None = Query(default=None, ge=-90, le=90),
    user_lng: float | None = Query(default=None, ge=-180, le=180),
    radius_m: int | None = Query(default=None, ge=100, le=50000),
    place_id: str | None = Query(default=None),
    viewer: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer_id = viewer.id if viewer else None
    return spatial_feed(db, viewer_id, search, category, place, sort, limit, cursor, user_lat, user_lng, radius_m, place_id)


@router.post("/posts")
@limiter.limit("10/minute")
def create_post(
    request: Request,
    payload: PostCreate = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    key = receipts.key_from(request)
    done = receipts.earlier(db, viewer.id, key, "post")
    if done:      # the same draft again: its answer was lost, the post was not
        return {"post": serialize_post(db, db.get(Post, done), viewer.id), "viewer": {"id": viewer.id}}
    # A selected public place is location context, never proof of attendance.
    if (payload.latitude is None) != (payload.longitude is None):
        raise HTTPException(422, "Supply both coordinates.")
    lat = payload.latitude
    lng = payload.longitude
    selected = None
    if payload.place_id:
        selected = db.get(Place, payload.place_id)
        if not selected or selected.status != "approved":
            raise HTTPException(404, "Approved place not found.")
        lat, lng = selected.latitude, selected.longitude
    elif lat is not None:
        # Not a listed place: keep only the neighbourhood (spatial.LOCATION_GRID_DEGREES).
        lat, lng = coarse_point(lat, lng)

    post = Post(
        user_id=viewer.id,
        title=payload.title.strip(),
        content=payload.content.strip(),
        image_url=payload.image_url,
        tags=join_tags(payload.tags),
        place=selected.name if selected else payload.place.strip(),
        place_id=selected.id if selected else None,
        category=payload.category.strip(),
        is_ephemeral=payload.is_ephemeral,
        expires_at=(datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=24)) if payload.is_ephemeral else None,
        is_verified_location=False,
        latitude=lat,
        longitude=lng,
        location=point_text(lat, lng) if lat is not None and lng is not None else None,
    )
    db.add(post)
    db.flush()

    # Create poll if provided
    if payload.poll_question and len(payload.poll_options) >= 2:
        poll = Poll(
            post_id=post.id,
            question=payload.poll_question.strip(),
            closes_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=3),
        )
        db.add(poll)
        db.flush()
        for label in payload.poll_options[:8]:
            db.add(PollOption(poll_id=poll.id, label=label.strip()))

    receipts.remember(db, viewer.id, key, "post", post.id)
    try:
        db.commit()
    except IntegrityError:
        # The same draft arrived twice at the same instant: the other copy won.
        db.rollback()
        done = receipts.earlier(db, viewer.id, key, "post")
        if not done:
            raise
        post = db.get(Post, done)
    db.refresh(post)
    return {"post": serialize_post(db, post, viewer.id), "viewer": {"id": viewer.id}}


@router.get("/posts/{post_id}")
def get_post_detail(
    post_id: str,
    viewer: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return build_post_detail(db, post_id, viewer.id if viewer else None)


@router.post("/posts/{post_id}/comments")
@limiter.limit("20/minute")
def add_comment(
    request: Request,
    post_id: str,
    payload: CommentCreate = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    key = receipts.key_from(request)
    done = receipts.earlier(db, viewer.id, key, "comment")
    if done:
        comment = db.get(Comment, done)
        return {"comment": serialize_comment(db, comment, viewer.id), "post": serialize_post(db, db.get(Post, comment.post_id), viewer.id)}
    post = visible_content(db, viewer.id, "post", post_id)

    if payload.reply_to_id:
        parent = db.get(Comment, payload.reply_to_id)
        if not parent or parent.post_id != post_id or parent.user_id in get_blocked_ids(db, viewer.id):
            raise HTTPException(status_code=400, detail="Reply target is invalid.")

    comment = Comment(
        post_id=post_id,
        user_id=viewer.id,
        reply_to_id=payload.reply_to_id,
        content=payload.content.strip(),
        media_url=payload.media_url,
    )
    db.add(comment)
    db.flush()
    receipts.remember(db, viewer.id, key, "comment", comment.id)
    # Counted in the database: two comments arriving at once each read the old
    # count in Python and wrote it back plus one, and one of them was lost.
    db.execute(update(Post).where(Post.id == post_id).values(comment_count=Post.comment_count + 1))

    # Notify the post author about the new comment
    create_notification(
        db, post.user_id, "comment", viewer.id, "post", post.id,
        f"{viewer.anonymous_name} commented on your story",
    )

    # If replying to someone, notify them too
    if payload.reply_to_id:
        parent = db.get(Comment, payload.reply_to_id)
        if parent and parent.user_id != viewer.id:
            create_notification(
                db, parent.user_id, "reply", viewer.id, "comment", parent.id,
                f"{viewer.anonymous_name} replied to your comment",
            )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        done = receipts.earlier(db, viewer.id, key, "comment")
        if not done:
            raise
        comment = db.get(Comment, done)
    db.refresh(comment)
    db.refresh(post)
    return {"comment": serialize_comment(db, comment, viewer.id), "post": serialize_post(db, post, viewer.id)}


@router.delete("/posts/{post_id}")
@limiter.limit("30/minute")
def delete_own_post(request: Request, post_id: str, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, object]:
    """The author removes a post: hidden from everyone at once. Its location
    and photo link are cleared; the text is kept for moderation, and Aura
    counts it as before (deleting a downvoted post must not raise Aura)."""
    post = db.scalar(select(Post).where(Post.id == post_id).with_for_update())
    if post is None or post.user_id != viewer.id:
        raise HTTPException(status_code=404, detail="Post not found.")
    if not post.is_deleted:
        post.is_deleted = True
        post.latitude = post.longitude = post.location = None
        # The photo is erased from storage too (at once, or after the evidence
        # period when the post was reported: services/retention.py).
        queue_media(db, post.image_url, after=evidence_until(db, "post", post.id))
        post.image_url = None
    db.commit()
    return {"id": post.id, "deleted": True}


@router.delete("/comments/{comment_id}")
@limiter.limit("30/minute")
def delete_own_comment(request: Request, comment_id: str, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, object]:
    comment = db.scalar(select(Comment).where(Comment.id == comment_id).with_for_update())
    if comment is None or comment.user_id != viewer.id:
        raise HTTPException(status_code=404, detail="Comment not found.")
    soft_delete_comment(db, comment)
    if comment.media_url:
        queue_media(db, comment.media_url, after=evidence_until(db, "comment", comment.id))
        comment.media_url = None
    db.commit()
    return {"id": comment.id, "post_id": comment.post_id, "deleted": True}


@router.post("/votes")
@limiter.limit("30/minute")
def cast_vote(
    request: Request,
    payload: VoteCreate = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    target, next_value = toggle_vote(db, viewer.id, payload.target_type, payload.target_id, payload.value)
    return {"target": target, "viewer_vote": next_value}


@router.post("/bookmarks")
@limiter.limit("60/minute")
def bookmark_post(
    request: Request,
    payload: BookmarkToggle = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return toggle_bookmark(db, viewer.id, payload.post_id, payload.saved)


@router.post("/reports")
@limiter.limit("5/minute")
def submit_report(
    request: Request,
    tasks: BackgroundTasks,
    payload: ReportCreate = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    result = create_report(db, viewer.id, payload.target_type, payload.target_id, payload.description)
    if result["status"] == "submitted" and payload.target_type == "post":
        # New evidence: re-check the author's report/view ratio after the
        # response is sent. The reporter never waits on, or sees, the outcome.
        author_id = db.scalar(select(Post.user_id).where(Post.id == payload.target_id))
        if author_id:
            tasks.add_task(evaluate_user_task, author_id, db.get_bind())
    return result


@router.post("/blocks")
@limiter.limit("30/minute")
def block_user(
    request: Request,
    payload: BlockToggle = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return toggle_block(db, viewer.id, payload.blocked_id)
