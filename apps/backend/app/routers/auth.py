"""
Sheheri · auth router

On Google OAuth callback we mint a JWT, write it to an httpOnly `sheheri_session`
cookie, then 302 back to the frontend. The frontend never sees the token — it
rides along on every request automatically.

Signing in with Google or GitHub for the first time links that sign-in to the
anonymous account the browser is using, so its alias, posts and Aura stay. It
used to create a second, empty account and leave the first one unreachable.
A sign-in that is already linked switches to its account (a new device). The
provider's name or login is not stored: on an anonymous network it would be
the one thing that identifies the person.
"""

from __future__ import annotations

import httpx
from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import ReleaseSessionRoute, get_db
from ..dependencies import (
    SESSION_COOKIE,
    clear_auth_cookie,
    get_optional_user,
    issue_token,
    set_auth_cookie,
    token_claims,
)
from ..models import User
from ..rate_limit import ip_key, limiter
from ..services.social import serialize_user


settings = get_settings()
router = APIRouter(prefix="/api/auth", tags=["auth"], route_class=ReleaseSessionRoute)
oauth = OAuth()

if settings.google_ready:
    oauth.register(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )

if settings.github_ready:
    oauth.register(
        name="github",
        client_id=settings.github_client_id,
        client_secret=settings.github_client_secret,
        access_token_url="https://github.com/login/oauth/access_token",
        access_token_params=None,
        authorize_url="https://github.com/login/oauth/authorize",
        authorize_params=None,
        api_base_url="https://api.github.com/",
        client_kwargs={"scope": "user:email"},
    )


def _ensure_provider_ready(name: str) -> None:
    ready = getattr(settings, f"{name}_ready", False)
    if not ready:
        raise HTTPException(status_code=404, detail=f"{name.capitalize()} OAuth is not enabled.")


def _back_to_login(error: str) -> RedirectResponse:
    """A cancelled or failed sign-in returns to the app's login page with a
    reason, instead of leaving the person on an error page of the API."""
    return RedirectResponse(f"{settings.frontend_base_url}/login?error={error}", status_code=302)


def _signed_in(db: Session, column: str, provider_id: str, session_token: str | None) -> tuple[User | None, str | None]:
    """The account for this Google or GitHub identity: (account, error).

    Runs on a worker thread: the database is synchronous, and this used to run
    on the event loop, pausing every other request of the process meanwhile.
    """
    field = getattr(User, column)
    existing = db.scalar(select(User).where(field == provider_id))
    if existing is not None:
        return existing, None
    claims = token_claims(session_token)
    current = db.get(User, claims["sub"]) if claims else None
    if current is not None and current.is_banned:
        return None, "banned"
    if current is not None and not current.is_deleted and getattr(current, column) is None:
        account = current                       # keep the anonymous account in use
    else:
        # No usable account in this browser: a new one needs the privacy
        # notice accepted first, which happens in the app (DPDP Act section 6).
        return None, "consent"
    setattr(account, column, provider_id)
    try:
        db.commit()
    except IntegrityError:
        # The same sign-in finished twice at once: the other request linked it.
        db.rollback()
        existing = db.scalar(select(User).where(field == provider_id))
        return (existing, None) if existing is not None else (None, "failed")
    db.refresh(account)
    return account, None


def _finish(viewer: User, provider: str) -> RedirectResponse:
    response = RedirectResponse(f"{settings.frontend_base_url}/login/callback?{provider}=1", status_code=302)
    set_auth_cookie(response, issue_token(viewer.id))
    return response


@router.get("/config")
def auth_config() -> dict[str, bool]:
    return {
        "google_oauth_enabled": settings.google_ready,
        "github_oauth_enabled": settings.github_ready,
    }


@router.get("/me")
@limiter.limit("10/minute")
def auth_me(
    request: Request,
    viewer: User | None = Depends(get_optional_user),
) -> dict[str, object]:
    """
    Returns the currently-authenticated user (based on the session cookie) or
    `{authenticated: False}` if there's no valid session.
    """
    if not viewer:
        return {"authenticated": False}
    return {
        "authenticated": True,
        "viewer": serialize_user(viewer, private=True),
        "google_linked": bool(viewer.google_sid),
        "github_linked": bool(viewer.github_sid),
    }


@router.get("/google")
@limiter.limit("10/minute", key_func=ip_key)
async def auth_google(request: Request):
    _ensure_provider_ready("google")
    redirect_uri = settings.google_redirect_uri
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/github")
@limiter.limit("10/minute", key_func=ip_key)
async def auth_github(request: Request):
    _ensure_provider_ready("github")
    redirect_uri = settings.github_redirect_uri
    return await oauth.github.authorize_redirect(request, redirect_uri)


@router.get("/github/callback")
@limiter.limit("10/minute", key_func=ip_key)
async def auth_github_callback(request: Request, db: Session = Depends(get_db)):
    _ensure_provider_ready("github")
    try:
        token = await oauth.github.authorize_access_token(request)
        resp = await oauth.github.get("user", token=token)
        user_info = resp.json()
    except OAuthError as error:
        return _back_to_login("cancelled" if error.error == "access_denied" else "failed")
    except (httpx.HTTPError, ValueError):
        return _back_to_login("failed")

    github_id = user_info.get("id") if isinstance(user_info, dict) else None
    if not github_id:
        return _back_to_login("failed")
    viewer, error = await run_in_threadpool(_signed_in, db, "github_sid", str(github_id), request.cookies.get(SESSION_COOKIE))
    if error:
        return _back_to_login(error)
    return _finish(viewer, "github")


@router.get("/google/callback")
@limiter.limit("10/minute", key_func=ip_key)
async def auth_google_callback(request: Request, db: Session = Depends(get_db)):
    _ensure_provider_ready("google")
    try:
        token = await oauth.google.authorize_access_token(request)
        user_info = token.get("userinfo")
        if not user_info:
            user_info = await oauth.google.userinfo(token=token)
    except OAuthError as error:
        return _back_to_login("cancelled" if error.error == "access_denied" else "failed")
    except (httpx.HTTPError, ValueError):
        return _back_to_login("failed")

    google_sub = user_info.get("sub") if user_info else None
    if not google_sub:
        return _back_to_login("failed")
    viewer, error = await run_in_threadpool(_signed_in, db, "google_sid", str(google_sub), request.cookies.get(SESSION_COOKIE))
    if error:
        return _back_to_login(error)
    return _finish(viewer, "google")


@router.post("/logout")
@limiter.limit("10/minute")
def auth_logout(request: Request):
    response = JSONResponse({"success": True})
    clear_auth_cookie(response)
    return response
