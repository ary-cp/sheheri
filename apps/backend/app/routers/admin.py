"""
Sheheri · admin router

All routes here require an authenticated admin via require_admin (chains on
get_current_user). No more X-Viewer-Id header trust.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from ..database import ReleaseSessionRoute, get_db
from ..dependencies import require_admin
from ..models import Comment, Post, Report, User
from ..schemas import ReportAction
from ..services.moderation import set_account_status
from ..services.social import handle_report_action, serialize_user


router = APIRouter(prefix="/api/admin", tags=["admin"], route_class=ReleaseSessionRoute)


def _excerpt(text: str | None, size: int = 280) -> str:
    text = text or ""
    return text if len(text) <= size else text[: size - 1] + "…"


def _previews(db: Session, reports: list[Report]) -> dict[tuple[str, str], dict]:
    """What a moderator needs to decide, read in three queries for the page:
    the reported post or comment (or account), who wrote it, where it stands."""
    ids = {kind: [r.target_id for r in reports if r.target_type == kind] for kind in ("post", "comment", "user")}
    posts = {p.id: p for p in db.scalars(select(Post).where(Post.id.in_(ids["post"])))} if ids["post"] else {}
    comments = {c.id: c for c in db.scalars(select(Comment).where(Comment.id.in_(ids["comment"])))} if ids["comment"] else {}
    people_ids = set(ids["user"]) | {p.user_id for p in posts.values()} | {c.user_id for c in comments.values()} | {r.reporter_id for r in reports}
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(people_ids)))} if people_ids else {}

    def person(user_id):
        user = people.get(user_id)
        return {"id": user_id, "alias": user.anonymous_name if user else "Unavailable",
                "status": user.moderation_status if user else None, "is_banned": bool(user and user.is_banned)}

    out = {}
    for kind, target_id in {(r.target_type, r.target_id) for r in reports}:
        if kind == "post" and target_id in posts:
            p = posts[target_id]
            out[(kind, target_id)] = {"title": p.title, "text": _excerpt(p.content), "author": person(p.user_id), "removed": p.is_deleted,
                                      "created_at": p.created_at.isoformat() + "Z", "post_id": p.id}
        elif kind == "comment" and target_id in comments:
            c = comments[target_id]
            out[(kind, target_id)] = {"title": None, "text": _excerpt(c.content), "author": person(c.user_id), "removed": c.is_deleted,
                                      "created_at": c.created_at.isoformat() + "Z", "post_id": c.post_id}
        elif kind == "user":
            out[(kind, target_id)] = {"title": None, "text": None, "author": person(target_id), "removed": False, "created_at": None, "post_id": None}
    return out


@router.get("/reports/items")
def list_reported_items(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Open reports, one row per reported item, most recently reported first:
    how many people reported it, their latest reasons, and the item itself."""
    grouped = db.execute(
        select(Report.target_type, Report.target_id, func.count().label("n"), func.max(Report.created_at).label("latest"))
        .where(Report.status == "open")
        .group_by(Report.target_type, Report.target_id)
        .order_by(func.max(Report.created_at).desc(), Report.target_id)
        .offset(offset).limit(limit + 1)
    ).all()
    more = len(grouped) > limit
    grouped = grouped[:limit]
    keys = [(g.target_type, g.target_id) for g in grouped]
    recent = db.scalars(select(Report).where(Report.status == "open", tuple_(Report.target_type, Report.target_id).in_(keys))
                        .order_by(Report.created_at.desc())).all() if keys else []
    by_item: dict[tuple[str, str], list[Report]] = {}
    for report in recent:
        by_item.setdefault((report.target_type, report.target_id), []).append(report)
    sample = [r for item in by_item.values() for r in item[:3]]
    previews = _previews(db, sample)
    reporters = {u.id: u.anonymous_name for u in db.scalars(select(User).where(User.id.in_({r.reporter_id for r in sample})))} if sample else {}
    items = []
    for g in grouped:
        reports = by_item.get((g.target_type, g.target_id), [])
        items.append({
            "target_type": g.target_type, "target_id": g.target_id, "open_reports": g.n,
            "latest_report_at": g.latest.isoformat() + "Z",
            "report_id": reports[0].id if reports else None,
            "reasons": [{"text": r.description, "by": reporters.get(r.reporter_id), "at": r.created_at.isoformat() + "Z"} for r in reports[:3]],
            "target": previews.get((g.target_type, g.target_id)),
        })
    return {"items": items, "next_offset": offset + limit if more else None}


@router.get("/reports")
def list_reports(
    status: str = Query(default="open", max_length=20),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    reports = db.scalars(
        select(Report)
        .where(Report.status == status)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    more = len(reports) > limit
    reports = reports[:limit]
    previews = _previews(db, reports)
    # How many open reports each listed item has: one decision answers them all.
    keys = list({(r.target_type, r.target_id) for r in reports})
    open_counts = dict(((t, i), n) for t, i, n in db.execute(
        select(Report.target_type, Report.target_id, func.count()).where(Report.status == "open", tuple_(Report.target_type, Report.target_id).in_(keys))
        .group_by(Report.target_type, Report.target_id))) if keys else {}
    reporters = {u.id: u.anonymous_name for u in db.scalars(select(User).where(User.id.in_({r.reporter_id for r in reports})))} if reports else {}

    return {
        "reports": [
            {
                "id": r.id,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "reporter_id": r.reporter_id,
                "reporter_alias": reporters.get(r.reporter_id),
                "description": r.description,
                "status": r.status,
                "created_at": r.created_at.isoformat() + "Z",
                "target": previews.get((r.target_type, r.target_id)),
                "open_reports_on_target": open_counts.get((r.target_type, r.target_id), 0),
            }
            for r in reports
        ],
        "next_offset": offset + limit if more else None,
    }


@router.post("/reports/{report_id}/action")
def act_on_report(
    report_id: str,
    payload: ReportAction,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return handle_report_action(db, admin.id, report_id, payload.action, payload.reason, close_all=payload.close_all)


@router.get("/users")
def list_users(
    limit: int = Query(default=50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    users = db.scalars(
        select(User).order_by(User.created_at.desc()).limit(limit)
    ).all()
    return {"users": [serialize_user(u) for u in users]}


@router.post("/users/{user_id}/ban")
def ban_user(
    user_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    user = db.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    if user.is_admin:
        raise HTTPException(status_code=409, detail="Admin accounts require owner review.")
    # Same path as every other ban: status and flag move together, Aura is
    # zeroed and the decision is written to the audit log.
    set_account_status(db, user, "banned", admin_id=admin.id, reason="Banned from the admin panel.")
    db.commit()
    return {"banned": True, "user": serialize_user(user)}


@router.post("/users/{user_id}/unban")
def unban_user(
    user_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    user = db.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    # Only lifts a ban. An account in warning or ghost mode stays there.
    if user.is_banned or user.moderation_status == "banned":
        set_account_status(db, user, "active", admin_id=admin.id, reason="Unbanned from the admin panel.")
        db.commit()
    return {"banned": False, "user": serialize_user(user)}


# promote_to_admin route intentionally removed.
# Admin promotion must be done directly in the database by the
# owner. Keeping this endpoint creates an unchecked privilege
# escalation vector if any admin account is compromised.
