from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Comment, Post
from ..schemas import BlockToggle, BookmarkToggle, CommentCreate, PostCreate, ReportCreate, VoteCreate
from ..services.social import (
    build_feed,
    build_post_detail,
    create_report,
    ensure_viewer,
    join_tags,
    serialize_comment,
    serialize_post,
    toggle_block,
    toggle_bookmark,
    toggle_vote,
)


router = APIRouter(prefix="/api", tags=["content"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "Sheheri Python backend is running."}


@router.get("/feed")
def get_feed(
    search: str | None = Query(default=None),
    category: str | None = Query(default=None),
    place: str | None = Query(default=None),
    sort: str = Query(default="trending"),
    limit: int = Query(default=18, ge=1, le=48),
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return build_feed(db, x_viewer_id, search, category, place, sort, limit)


@router.post("/posts")
def create_post(
    payload: PostCreate,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer = ensure_viewer(db, x_viewer_id)
    post = Post(
        user_id=viewer.id,
        title=payload.title.strip(),
        content=payload.content.strip(),
        image_url=str(payload.image_url) if payload.image_url else None,
        tags=join_tags(payload.tags),
        place=payload.place.strip(),
        category=payload.category.strip(),
    )
    db.add(post)
    db.commit()
    db.refresh(post)
    return {"post": serialize_post(db, post, viewer.id), "viewer": {"id": viewer.id}}


@router.get("/posts/{post_id}")
def get_post_detail(
    post_id: str,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return build_post_detail(db, post_id, x_viewer_id)


@router.post("/posts/{post_id}/comments")
def add_comment(
    post_id: str,
    payload: CommentCreate,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer = ensure_viewer(db, x_viewer_id)
    post = db.get(Post, post_id)
    if not post or post.is_deleted:
        raise HTTPException(status_code=404, detail="Post not found.")

    if payload.reply_to_id:
        parent = db.get(Comment, payload.reply_to_id)
        if not parent or parent.post_id != post_id:
            raise HTTPException(status_code=400, detail="Reply target is invalid.")

    comment = Comment(
        post_id=post_id,
        user_id=viewer.id,
        reply_to_id=payload.reply_to_id,
        content=payload.content.strip(),
        media_url=str(payload.media_url) if payload.media_url else None,
    )
    db.add(comment)
    post.comment_count += 1
    db.commit()
    db.refresh(comment)
    db.refresh(post)
    return {"comment": serialize_comment(db, comment, viewer.id), "post": serialize_post(db, post, viewer.id)}


@router.post("/votes")
def cast_vote(
    payload: VoteCreate,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer = ensure_viewer(db, x_viewer_id)
    target, next_value = toggle_vote(db, viewer.id, payload.target_type, payload.target_id, payload.value)
    return {"target": target, "viewer_vote": next_value}


@router.post("/bookmarks")
def bookmark_post(
    payload: BookmarkToggle,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer = ensure_viewer(db, x_viewer_id)
    return toggle_bookmark(db, viewer.id, payload.post_id)


@router.post("/reports")
def submit_report(
    payload: ReportCreate,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer = ensure_viewer(db, x_viewer_id)
    return create_report(db, viewer.id, payload.target_type, payload.target_id, payload.description)


@router.post("/blocks")
def block_user(
    payload: BlockToggle,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer = ensure_viewer(db, x_viewer_id)
    return toggle_block(db, viewer.id, payload.blocked_id)
