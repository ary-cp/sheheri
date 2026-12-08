from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_current_user
from ..models import Comment, Notification, User
from ..rate_limit import limiter
from ..services.social import serialize_notification


router = APIRouter(prefix="/api/notifications", tags=["notifications"], route_class=ReleaseSessionRoute)


def _now() -> datetime:
    # Match the DateTime column's naive-UTC convention.
    return datetime.now(timezone.utc).replace(tzinfo=None)


@router.get("")
def list_notifications(
    limit: int = Query(default=20, ge=1, le=50),
    unread_only: bool = Query(default=False),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    stmt = (
        select(Notification)
        .where(Notification.user_id == viewer.id)
        .order_by(Notification.created_at.desc())
        .options(selectinload(Notification.source_user))
    )
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))

    notifications = db.scalars(stmt.limit(limit)).all()
    # A reply or a vote on a comment opens the post the comment belongs to.
    comment_ids = [n.target_id for n in notifications if n.target_type == "comment"]
    post_of = dict(db.execute(select(Comment.id, Comment.post_id).where(Comment.id.in_(comment_ids))).all()) if comment_ids else {}
    unread_count = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.user_id == viewer.id,
            Notification.read_at.is_(None),
        )
    ) or 0

    return {
        "notifications": [serialize_notification(n, post_of.get(n.target_id) if n.target_type == "comment" else None) for n in notifications],
        "unread_count": unread_count,
    }


@router.post("/read-all")
@limiter.limit("30/minute")
def mark_all_read(
    request: Request,
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    # One UPDATE, not every unread row loaded and written back one by one.
    marked = db.execute(
        update(Notification)
        .where(Notification.user_id == viewer.id, Notification.read_at.is_(None))
        .values(read_at=_now())
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    return {"marked": marked}


@router.post("/{notification_id}/read")
@limiter.limit("120/minute")
def mark_one_read(
    request: Request,
    notification_id: str,
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    notif = db.get(Notification, notification_id)
    if not notif or notif.user_id != viewer.id:
        return {"ok": False}
    notif.read_at = _now()
    db.commit()
    return {"ok": True}


@router.get("/count")
def unread_count(
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    count = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.user_id == viewer.id,
            Notification.read_at.is_(None),
        )
    ) or 0
    return {"unread_count": count}
