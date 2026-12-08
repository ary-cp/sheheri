"""Legal pages' details, and grievances.

GET  /api/legal                    who runs the service, the grievance officer,
                                   time limits and retention periods: the web
                                   app's /privacy, /terms and /grievance pages
                                   are built from this, so they always state
                                   what the server actually does.
POST /api/grievances               a complaint or a request about one's data,
                                   with or without an account (also from a
                                   banned account: an appeal). Acknowledged at
                                   once with a ticket number.
GET  /api/grievances/mine          the signed-in person's tickets
GET  /api/grievances/{id}          one ticket; someone without an account sends
                                   its key in the X-Ticket-Key header (not in
                                   the address: servers and proxies log those)
GET  /api/admin/grievances         the officer's queue, most urgent first
POST /api/admin/grievances/{id}    answer, resolve or reject; the person is told

Time limits (IT Rules 2021 as amended; confirm the 2026 figures with a lawyer):
intimate images and impersonation GRIEVANCE_URGENT_HOURS (2), other removal
requests GRIEVANCE_REMOVAL_HOURS (72), everything else GRIEVANCE_RESOLVE_DAYS (7).
"""
# No `from __future__ import annotations`: the rate-limited routes below take a
# body model, and FastAPI 0.116 then read it as a query parameter (422).
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Request
from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import ReleaseSessionRoute, get_db
from ..dependencies import SESSION_COOKIE, decode_token, get_account_owner, release_connection, require_admin
from ..models import Grievance, User
from ..rate_limit import limiter
from ..schemas import GrievanceCreate, GrievanceUpdate
from ..services import receipts
from ..services.social import create_notification

router = APIRouter(prefix="/api", tags=["legal"], route_class=ReleaseSessionRoute)

URGENT = ("intimate_image", "impersonation")
LABELS = {"intimate_image": "intimate image or nudity", "impersonation": "impersonation", "content": "content to remove",
          "account": "account or suspension", "privacy": "personal data request", "other": "other"}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def get_optional_owner(sheheri_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
                       db: Session = Depends(get_db)) -> User | None:
    """The account of the session, banned or not; None without one."""
    user_id = decode_token(sheheri_session) if sheheri_session else None
    user = db.get(User, user_id) if user_id else None
    release_connection(db)
    return user if user is not None and not user.is_deleted else None


def _filled(value: str | None) -> str | None:
    """A setting left empty in .env (LEGAL_ADDRESS=) is "not set", not an empty name."""
    return (value or "").strip() or None


@router.get("/legal")
def legal_details() -> dict[str, object]:
    s = get_settings()
    return {
        "notice_version": s.privacy_notice_version,
        "minimum_age": s.minimum_age,
        "operator": {"name": _filled(s.legal_entity_name), "address": _filled(s.legal_address)},
        "grievance_officer": {"name": _filled(s.grievance_officer_name), "email": _filled(s.grievance_email), "phone": _filled(s.grievance_phone)},
        "privacy_contact": {"email": _filled(s.privacy_contact_email) or _filled(s.grievance_email)},
        "grievance_timelines": {"urgent_hours": s.grievance_urgent_hours, "removal_hours": s.grievance_removal_hours,
                                "resolve_days": s.grievance_resolve_days},
        "retention": {"feed_history_days": s.feed_history_days, "expired_post_keep_days": s.expired_post_keep_days,
                      "notification_days": s.notification_retention_days, "grievance_days": s.grievance_retention_days,
                      "deleted_account_hold_days": s.deleted_account_hold_days, "sos_event_days": s.sos_event_retention_days,
                      "request_receipt_days": 7},
        "reminders": {"privacy_days": s.privacy_reminder_days, "rules_days": s.rules_reminder_days},
        "missing": s.legal_details_missing,
    }


def due_at(category: str, created: datetime) -> datetime:
    s = get_settings()
    if category in URGENT:
        return created + timedelta(hours=s.grievance_urgent_hours)
    if category == "content":
        return created + timedelta(hours=s.grievance_removal_hours)
    return created + timedelta(days=s.grievance_resolve_days)


def serialize_grievance(g: Grievance, *, officer: bool = False) -> dict[str, object]:
    out = {"id": g.id, "category": g.category, "status": g.status, "created_at": _iso(g.created_at), "acknowledged_at": _iso(g.created_at),
           "due_at": _iso(g.due_at), "response": g.response, "responded_at": _iso(g.responded_at), "closed_at": _iso(g.closed_at)}
    if officer:
        out.update({"description": g.description, "target": g.target, "contact": g.contact, "language": g.language,
                    "user_id": g.user_id, "handled_by": g.handled_by,
                    "overdue": g.status in ("open", "in_progress") and _now() > g.due_at})
    return out


@router.post("/grievances")
@limiter.limit("5/hour")
def file_grievance(request: Request, payload: GrievanceCreate, owner: User | None = Depends(get_optional_owner),
                   db: Session = Depends(get_db)) -> dict[str, object]:
    if owner is None and not payload.contact:
        raise HTTPException(status_code=422, detail="Without an account, leave an email address or phone number so the grievance officer can answer you.")
    # The same complaint sent again on a weak signal (its answer was lost) is
    # one ticket, not two: the app sends one Idempotency-Key per draft.
    key_header = receipts.key_from(request) if owner is not None else None
    if owner is not None:
        done = receipts.earlier(db, owner.id, key_header, "grievance")
        if done and (earlier := db.get(Grievance, done)) is not None:
            return {"grievance": serialize_grievance(earlier)}
    created = _now()
    key = None if owner is not None else secrets.token_urlsafe(18)
    grievance = Grievance(user_id=owner.id if owner else None, category=payload.category, target=payload.target,
                          description=payload.description, contact=payload.contact, language=payload.language,
                          status="open", created_at=created, due_at=due_at(payload.category, created),
                          access_key_hash=_hash(key) if key else None)
    db.add(grievance)
    db.flush()
    if owner is not None:
        receipts.remember(db, owner.id, key_header, "grievance", grievance.id)
    urgent = payload.category in URGENT
    for admin_id in db.scalars(select(User.id).where(User.is_admin.is_(True), User.is_deleted.is_(False))):
        create_notification(db, admin_id, "grievance_new", None, "grievance", grievance.id,
                            ("URGENT, answer within %d h: " % get_settings().grievance_urgent_hours if urgent else "New complaint: ")
                            + LABELS[payload.category])
    try:
        db.commit()
    except IntegrityError:
        # Both copies arrived at the same instant: the other one is the ticket.
        db.rollback()
        done = receipts.earlier(db, owner.id, key_header, "grievance") if owner is not None else None
        if not done:
            raise
        return {"grievance": serialize_grievance(db.get(Grievance, done))}
    out = serialize_grievance(grievance)
    if key:
        out["access_key"] = key          # shown once: with the ticket number it shows the status later
    return {"grievance": out}


@router.get("/grievances/mine")
def my_grievances(owner: User = Depends(get_account_owner), db: Session = Depends(get_db)) -> dict[str, object]:
    rows = db.scalars(select(Grievance).where(Grievance.user_id == owner.id).order_by(Grievance.created_at.desc()).limit(50)).all()
    return {"grievances": [serialize_grievance(g) for g in rows]}


@router.get("/grievances/{grievance_id}")
@limiter.limit("30/hour")
def grievance_status(request: Request, grievance_id: str, key: str | None = Header(default=None, alias="X-Ticket-Key", max_length=64),
                     owner: User | None = Depends(get_optional_owner), db: Session = Depends(get_db)) -> dict[str, object]:
    grievance = db.get(Grievance, grievance_id)
    allowed = grievance is not None and (
        (owner is not None and grievance.user_id == owner.id)
        or (key is not None and grievance.access_key_hash is not None and secrets.compare_digest(grievance.access_key_hash, _hash(key))))
    if not allowed:
        raise HTTPException(status_code=404, detail="No such ticket.")
    return {"grievance": serialize_grievance(grievance)}


@router.get("/admin/grievances")
def officer_queue(status: str = Query(default="open", pattern="^(open|closed|all)$"), _admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)) -> dict[str, object]:
    query = select(Grievance)
    if status == "open":
        query = query.where(Grievance.status.in_(("open", "in_progress")))
    elif status == "closed":
        query = query.where(Grievance.status.in_(("resolved", "rejected")))
    urgent_first = case((Grievance.category.in_(URGENT), 0), else_=1)
    rows = db.scalars(query.order_by(Grievance.due_at, urgent_first, Grievance.created_at).limit(200)).all()
    return {"grievances": [serialize_grievance(g, officer=True) for g in rows]}


@router.post("/admin/grievances/{grievance_id}")
def answer_grievance(grievance_id: str, payload: GrievanceUpdate, admin: User = Depends(require_admin),
                     db: Session = Depends(get_db)) -> dict[str, object]:
    grievance = db.scalar(select(Grievance).where(Grievance.id == grievance_id).with_for_update())
    if grievance is None:
        raise HTTPException(status_code=404, detail="No such ticket.")
    if grievance.status in ("resolved", "rejected"):
        raise HTTPException(status_code=409, detail="This ticket is already closed.")
    if payload.status in ("resolved", "rejected") and not payload.response:
        raise HTTPException(status_code=422, detail="Write the answer the person will read.")
    now = _now()
    grievance.status = payload.status
    grievance.handled_by = admin.id
    if payload.response:
        grievance.response = payload.response
        grievance.responded_at = now
    if payload.status in ("resolved", "rejected"):
        grievance.closed_at = now
        if grievance.user_id:
            create_notification(db, grievance.user_id, "grievance", None, "grievance", grievance.id,
                                f"The grievance officer answered your ticket {grievance.id}")
    db.commit()
    return {"grievance": serialize_grievance(grievance, officer=True)}
