"""
Sheheri · users router

Anonymous bootstrap: POST /users/bootstrap creates a fresh anonymous viewer and
issues a session cookie. This is how a brand-new visitor enters the app without
Google login.

Public reads: /users/{id} returns ONLY safe fields (no email, google_sid, etc).
"""

# No `from __future__ import annotations` here: routes below are wrapped by the
# rate limiter, and FastAPI 0.116 resolved string annotations against the
# wrapper's module, so a body model became a missing query parameter (422).
import time
import unicodedata
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import ReleaseSessionRoute, get_db
from ..config import get_settings
from ..dependencies import SESSION_COOKIE, banned_session_owner, clear_auth_cookie, get_account_owner, get_current_user, get_optional_user, issue_token, renew_session_if_due, set_auth_cookie
from ..rate_limit import ip_key, limiter
from ..models import Post, User
from ..visibility import post_visibility, user_visibility
from ..schemas import AccountDeletion, BootstrapRequest, ConsentPayload, NoticeShown, ProfileUpdate
from ..services.account import delete_account, export_account
from ..services.consent import apply_consent, check_consent, consent_state, mark_reminded
from ..services.retention import queue_media
from ..text_rules import ALIAS_SKELETON_SQL, alias_skeleton, check_alias
from ..services.aura import public_status
from ..services.social import (
    AURA_BADGES,
    build_profile,
    ensure_viewer,
    generate_alias,
    serialize_user,
)


router = APIRouter(prefix="/api/users", tags=["users"], route_class=ReleaseSessionRoute)


# ── current user (auth required) ─────────────────────────────────────────


@router.get("/me")
def get_me(request: Request, response: Response, viewer: User = Depends(get_current_user)) -> dict[str, object]:
    """Returns the authenticated viewer. 401 if no valid session, 403 if banned.
    The app calls this when it opens: that is when the session is renewed."""
    renew_session_if_due(request, response, viewer)
    # The app works out "5m ago" against this clock, not the phone's, which can
    # be set wrong by days (round 4).
    server_time = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    return {"viewer": {**serialize_user(viewer, private=True), "is_admin": viewer.is_admin}, "server_time": server_time}


@router.patch("/me")
@limiter.limit("20/hour")
def update_me(
    request: Request,
    payload: ProfileUpdate,
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    changes = payload.model_dump(exclude_unset=True)
    if not changes.get("anonymous_name") or changes["anonymous_name"] == viewer.anonymous_name:
        changes.pop("anonymous_name", None)   # saving the bio resends the alias unchanged: no checks for it
    else:
        # People decide whom to trust by the alias: no staff-like names, no
        # look-alike of someone else's alias (case and separators ignored).
        try:
            changes["anonymous_name"] = check_alias(changes["anonymous_name"])
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
        exists = db.scalar(
            select(User.id).where(
                text(f"{ALIAS_SKELETON_SQL} = :skeleton").bindparams(skeleton=alias_skeleton(changes["anonymous_name"])),
                User.id != viewer.id,
            ).limit(1)
        )
        if exists:
            raise HTTPException(status_code=409, detail="That alias is already taken. Choose another one.")

    if "profile_image" in changes and changes["profile_image"] != viewer.profile_image:
        queue_media(db, viewer.profile_image)        # the old photo is erased from storage
    for field, value in changes.items():
        setattr(viewer, field, value)
    try:
        db.commit()
    except IntegrityError:
        # Somebody else took the alias between the check above and this write.
        db.rollback()
        raise HTTPException(status_code=409, detail="That alias is already taken. Choose another one.")
    db.refresh(viewer)
    return {"viewer": {**serialize_user(viewer, private=True), "is_admin": viewer.is_admin}}


@router.delete("/me")
@limiter.limit("3/hour")
def delete_me(request: Request, payload: AccountDeletion, viewer: User = Depends(get_account_owner), db: Session = Depends(get_db)) -> JSONResponse:
    """Delete the account for good (services/account.py says what goes and
    what stays). The person confirms by typing their current alias. A banned
    account can too: erasure is a right a ban does not take away."""
    # One Unicode form on both sides: ज़ typed as one character (U+095B) or as
    # ज + nukta is the same alias on screen; the stored one is NFC.
    typed = unicodedata.normalize("NFC", payload.confirm).strip().casefold()
    if typed != unicodedata.normalize("NFC", viewer.anonymous_name).casefold():
        raise HTTPException(status_code=422, detail="Type your alias exactly to confirm.")
    removed = delete_account(db, viewer.id)
    sealed_days = removed.pop("sealed_for_days", 0)
    response = JSONResponse({"deleted": True, "removed": removed, "sealed_record_days": sealed_days})
    clear_auth_cookie(response)
    return response


@router.get("/me/export")
@limiter.limit("5/hour")
def export_me(request: Request, viewer: User = Depends(get_account_owner), db: Session = Depends(get_db)) -> JSONResponse:
    """A copy of everything the app keeps about this person, as a file (also
    for a banned account)."""
    return JSONResponse(export_account(db, viewer),
                        headers={"Content-Disposition": 'attachment; filename="sheheri-my-data.json"'})


@router.get("/me/account-status")
def account_status(viewer: User = Depends(get_account_owner)) -> dict[str, object]:
    """For the suspended screen: which account this is, and that it may still
    download its data, delete itself and appeal."""
    return {"id": viewer.id, "alias": viewer.anonymous_name, "status": viewer.moderation_status, "banned": viewer.is_banned}


@router.post("/me/consent")
@limiter.limit("20/hour")
def accept_notice(request: Request, payload: ConsentPayload, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, object]:
    """An account made before the notice (or before it changed) accepts it."""
    check_consent(payload)
    apply_consent(db, viewer, payload)
    db.commit()
    db.refresh(viewer)
    return {"viewer": {**serialize_user(viewer, private=True), "is_admin": viewer.is_admin}}


@router.post("/me/notices")
@limiter.limit("30/hour")
def notice_shown(request: Request, payload: NoticeShown, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, object]:
    """The app showed a reminder (rules every three months, privacy policy once a year)."""
    mark_reminded(viewer, payload.kind)
    db.commit()
    return {"consent": consent_state(viewer)}


# ── anonymous bootstrap ──────────────────────────────────────────────────


@router.post("/bootstrap")
@limiter.limit(get_settings().bootstrap_rate_limit, key_func=ip_key)
def bootstrap_user(
    request: Request,
    payload: BootstrapRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
) -> JSONResponse:
    """
    First-touch endpoint. If the visitor already has a valid session cookie,
    return that user. Otherwise create a fresh anonymous viewer, issue a JWT,
    set the cookie, and return.

    A new account needs the privacy notice accepted, by someone who says they
    are an adult: {"consent": {"notice_version": ..., "adult": true}}. Without
    it 428 (accept first), 409 (the notice changed meanwhile), 403 (under the
    minimum age); no account is made (DPDP Act 2023, sections 6 and 9).

    A cookie of a banned account answers 403 instead: a new account here made
    every ban last until the next reload. Limited per IP address
    (BOOTSTRAP_RATE_LIMIT): it creates accounts, and anyone can call it.
    """
    consent = payload.consent if payload is not None else None
    if viewer:
        if consent is not None and viewer.consent_version != get_settings().privacy_notice_version:
            check_consent(consent)              # an existing account that accepts the notice now
            viewer = db.merge(viewer)
            apply_consent(db, viewer, consent)
            db.commit()
            db.refresh(viewer)
        response = JSONResponse({"viewer": {**serialize_user(viewer, private=True), "is_admin": viewer.is_admin}})
        renew_session_if_due(request, response, viewer)
        return response
    if banned_session_owner(db, request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(status_code=403, detail="Account is banned.")

    check_consent(consent)
    fresh = ensure_viewer(db, None, consent=consent)
    token = issue_token(fresh.id)
    response = JSONResponse({"viewer": {**serialize_user(fresh, private=True), "is_admin": fresh.is_admin}})
    set_auth_cookie(response, token)
    return response


# ── public reads ─────────────────────────────────────────────────────────


# Rankings are the same for everybody but an account in ghost mode (which must
# still find itself), so they are worked out at most once a minute per process.
RANKINGS_CACHE_SECONDS = 60


@router.get("/rankings")
def get_rankings(request: Request, db: Session = Depends(get_db), viewer: User | None = Depends(get_optional_user)) -> dict[str, object]:
    """Top 50 users by aura. No identity fields exposed."""
    if viewer is not None and viewer.moderation_status == "ghost_mode":
        return build_rankings(db, viewer.id)
    cached = getattr(request.app.state, "rankings_cache", None)
    now = time.monotonic()
    if cached is None or cached[0] <= now:
        cached = request.app.state.rankings_cache = (now + RANKINGS_CACHE_SECONDS, build_rankings(db, None))
    return cached[1]


def build_rankings(db: Session, viewer_id: str | None) -> dict[str, object]:
    # With the viewer: a shadowbanned account must find itself and its own
    # posts here exactly as before, or the ranking page gives the shadowban away.
    users = db.scalars(
        select(User)
        .where(user_visibility(viewer_id))
        .order_by(User.aura.desc())
        .limit(50)
    ).all()

    # Bulk count posts per user in one query (Postgres-friendly).
    post_counts: dict[str, int] = {}
    if users:
        rows = db.execute(
            select(Post.user_id, func.count(Post.id))
            .where(post_visibility(viewer_id), Post.user_id.in_([u.id for u in users]))
            .group_by(Post.user_id)
        ).all()
        post_counts = {uid: int(count) for uid, count in rows}

    def _badge(aura: int) -> str:
        for threshold, label in AURA_BADGES:
            if aura >= threshold:
                return label
        return "Observer"

    return {
        "rankings": [
            {
                "id": user.id,
                "anonymous_name": user.anonymous_name,
                "aura": user.aura,
                "aura_badge": _badge(user.aura),
                "bio": user.bio,
                "post_count": post_counts.get(user.id, 0),
            }
            for user in users
        ],
    }


@router.get("/{user_id}")
def get_public_user(
    user_id: str,
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
) -> dict[str, object]:
    """
    Public profile fields only. Used by the /profile/[userId] page. Never
    returns google_sid, email, or any other identity-revealing fields.
    """
    user = db.get(User, user_id)
    if not user or user.is_deleted:
        raise HTTPException(status_code=404, detail="User not found.")

    post_count = db.scalar(
        select(func.count(Post.id)).where(
            Post.user_id == user_id,
            # Same reason as in the rankings: its owner sees a shadowbanned
            # account's posts counted, everyone else does not.
            post_visibility(viewer.id if viewer else None),
        )
    ) or 0

    def _badge(aura: int) -> str:
        for threshold, label in AURA_BADGES:
            if aura >= threshold:
                return label
        return "Observer"

    return {
        "id": user.id,
        "anonymous_name": user.anonymous_name,
        "aura": user.aura,
        "aura_badge": _badge(user.aura),
        "bio": user.bio,
        "pronouns": user.pronouns,
        "profile_image": user.profile_image,
        "created_at": user.created_at.isoformat(),
        "post_count": int(post_count),
        "is_banned": user.is_banned,
        # The published score with its policy version, publication time and
        # next update time. The breakdown and lifetime statistics are private
        # and only come from /{user_id}/profile, for the owner.
        "aura_status": public_status(db, user_id),
    }


@router.get("/{user_id}/profile")
def get_profile(
    user_id: str,
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
) -> dict[str, object]:
    """Detailed self-profile (posts, bookmarks, aura history, blocks)."""
    return build_profile(db, user_id, viewer.id if viewer else None)
