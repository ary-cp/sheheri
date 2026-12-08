"""Report/view evidence, the automatic 3-step ladder's admin surface, and audited
moderator decisions. The ladder itself lives in services/moderation.py."""
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_current_user, require_admin
from ..models import FeedExposure, ModerationAction, ModerationAutoAction, Post, Report, User, utcnow
from ..rate_limit import limiter
from ..schemas import AuraEligibilityDecision, ModerationDecision, ModerationSweepResult
from ..services.moderation import Policy, current_status, describe_plan, make_plan, run_sweep, serialize_auto_action, set_account_status, standing_of
from ..visibility import post_visibility

router = APIRouter(prefix="/api", tags=["moderation"], route_class=ReleaseSessionRoute)


@router.post("/posts/{post_id}/view")
@limiter.limit("120/minute")
def record_view(request: Request, post_id: str, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    post = db.scalar(select(Post).where(Post.id == post_id, post_visibility(viewer.id)))
    if not post:
        raise HTTPException(404, "Post not found.")
    if post.user_id == viewer.id:
        return {"recorded": False}
    db.add(FeedExposure(post_id=post_id, viewer_id=viewer.id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"recorded": False}
    return {"recorded": True}


def moderation_evidence(db, policy=None, limit=None, offset=0):
    """Authors with a live report in the window, most different reporters
    first: the raw counts an admin reads, plus `auto`, the qualified numbers and
    next step the ladder sees. `auto` is only worked out once enough different
    people have reported.

    With `limit`, one page of them, and the views of only the listed authors:
    at 100,000 people the whole list took 5.8 s (4,143 authors, every feed view
    of the week counted for all of them), up to a minute under load."""
    policy = policy or Policy.from_settings()
    now = utcnow()
    cutoff = now - timedelta(days=policy.window_days)
    unique_reporters = func.count(func.distinct(Report.reporter_id))
    page = reported_authors(cutoff).order_by(unique_reporters.desc(), func.count(Report.id).desc(), Post.user_id)
    if limit is not None:
        page = page.limit(limit).offset(offset)
    reports = db.execute(page).all()
    listed = [row[0] for row in reports]
    views = dict(db.execute(
        select(Post.user_id, func.count(FeedExposure.id)).join(FeedExposure, FeedExposure.post_id == Post.id)
        .where(FeedExposure.created_at >= cutoff, Post.user_id.in_(listed)).group_by(Post.user_id)
    ).all()) if listed else {}
    authors = {user.id: user for user in db.scalars(select(User).where(User.id.in_(listed)))} if listed else {}
    results = []
    for user_id, count, reporters in reports:
        total_views = views.get(user_id, 0)
        ratio = count / total_views if total_views else None
        eligible = total_views >= policy.min_views and reporters >= policy.min_reporters
        tier = (3 if ratio >= policy.ban_ratio else 2 if ratio >= policy.ghost_ratio else 1 if ratio >= policy.warn_ratio else 0) if eligible else 0
        user = authors.get(user_id)
        plan = make_plan(db, user, policy, now) if user and reporters >= policy.min_reporters else None
        results.append({
            "user_id": user_id, "alias": user.anonymous_name if user else "Unavailable", "status": current_status(user) if user else None,
            "reports": count, "unique_reporters": reporters, "views": total_views, "ratio": ratio, "suggested_tier": tier, "requires_review": tier > 0,
            "auto": describe_plan(plan, policy) if plan else None,
        })
    return results


def reported_authors(cutoff):
    """Per author with a live report since `cutoff`: reports, different reporters."""
    return (
        select(Post.user_id, func.count(Report.id), func.count(func.distinct(Report.reporter_id)))
        .join(Report, (Report.target_id == Post.id) & (Report.target_type == "post"))
        .where(Report.created_at >= cutoff, Report.status != "dismiss")
        .group_by(Post.user_id)
    )


def restricted_accounts(db, policy, limit=200):
    """Every account that is not in good standing right now, who put it there
    and, for an automatic shadowban, when it ends. Without this list a
    shadowbanned account that nobody reports any more is invisible to admins."""
    rows = db.scalars(select(User).where(User.is_deleted.is_(False), (User.moderation_status != "active") | User.is_banned.is_(True)).order_by(User.id).limit(limit)).all()
    listed = []
    for user in rows:
        status = current_status(user)
        if status == "active":
            continue
        standing = standing_of(db, user.id)
        timed = status == "ghost_mode" and standing.automatic_ghost
        listed.append({
            "user_id": user.id, "alias": user.anonymous_name, "status": status,
            "set_by": "automatic" if standing.automatic else "moderator" if standing.anchor else "unknown",
            "since": standing.anchor.isoformat() if standing.anchor else None,
            "ends_at": (standing.anchor + timedelta(days=policy.ghost_days)).isoformat() if timed else None,
        })
    return listed


@router.get("/admin/moderation")
def evidence(
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    policy = Policy.from_settings()
    recent = db.scalars(select(ModerationAutoAction).order_by(ModerationAutoAction.created_at.desc(), ModerationAutoAction.penalty_id.desc()).limit(50)).all()
    candidates = moderation_evidence(db, policy, limit=limit, offset=offset)
    total = db.scalar(select(func.count()).select_from(reported_authors(utcnow() - timedelta(days=policy.window_days)).subquery())) or 0
    return {
        "window_days": policy.window_days, "minimum_views": policy.min_views, "minimum_reporters": policy.min_reporters,
        "policy": policy.describe(),
        "candidates": candidates,
        "candidates_total": total,
        "next_offset": offset + len(candidates) if offset + len(candidates) < total else None,
        "restricted": restricted_accounts(db, policy),
        "recent_auto_actions": [serialize_auto_action(action) for action in recent],
    }


@router.post("/admin/moderation/run", response_model=ModerationSweepResult)
def run_auto_moderation(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Run the automatic ladder now instead of waiting for the next sweep."""
    bind = db.get_bind()
    # Hand this request's connection back first: the sweep opens its own, and a
    # small pool must not have to supply two for one request.
    db.close()
    return run_sweep(lambda: Session(bind, expire_on_commit=False, autoflush=False))


@router.post("/admin/users/{user_id}/moderation")
def moderate(user_id: str, payload: ModerationDecision, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True))
    if not user:
        raise HTTPException(404, "User not found.")
    if user.is_admin:
        raise HTTPException(409, "Admin accounts require owner review.")
    changed = set_account_status(db, user, payload.action, admin_id=admin.id, reason=payload.reason)
    if not changed:
        # Confirming the status an account already has is still a decision, and
        # it is recorded as one. From here on the status is the moderator's: an
        # automatic shadowban stops being timed, and the engine starts over.
        db.add(ModerationAction(user_id=user.id, admin_id=admin.id, action=payload.action, reason=payload.reason.strip()))
    db.commit()
    return {"status": user.moderation_status, "changed": changed}


@router.post('/admin/aura/users/{user_id}/eligibility')
def set_aura_eligibility(user_id: str, payload: AuraEligibilityDecision, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if len(payload.reason.strip()) < 8:
        raise HTTPException(422, 'Explain the review decision in at least 8 characters.')
    user = db.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not user:
        raise HTTPException(404, 'User not found.')
    if user.is_admin:
        raise HTTPException(409, 'Admin accounts require owner review.')
    if user.aura_vote_eligible == payload.eligible:
        return {'eligible': payload.eligible, 'changed': False}
    user.aura_vote_eligible = payload.eligible
    db.add(ModerationAction(user_id=user.id, admin_id=admin.id, action='aura_release' if payload.eligible else 'aura_hold', reason=payload.reason.strip()))
    db.commit()
    return {'eligible': payload.eligible, 'changed': True, 'effective': 'next Aura batch'}
