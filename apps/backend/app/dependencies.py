"""
Sheheri · auth dependencies

All write routes must depend on `get_current_user`. Public read routes that want
to personalize results (viewer_vote, viewer_bookmarked, blocked authors) use
`get_optional_user` — it returns None when no JWT is present instead of raising.

Identity lives in an httpOnly `sheheri_session` cookie holding a JWT signed with
SESSION_SECRET. The JWT payload is `{sub: user_id, iat, exp}` with a 90-day TTL
(configurable via JWT_TTL_DAYS), renewed once a day while the person keeps
using the app (see renew_session_if_due). We never accept the legacy
X-Viewer-Id header anymore — that was spoofable, which is the bug we're fixing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Cookie, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from .config import get_settings
from .database import get_db
from .models import User


settings = get_settings()

JWT_ALGORITHM = "HS256"
# Session cookie name — changing this invalidates every existing session.
SESSION_COOKIE = "sheheri_session"


# ── token primitives ────────────────────────────────────────────────────────


# A session is re-issued, with a fresh expiry, when it is older than this and
# its owner opens the app. Without it every anonymous identity ended, silently
# and for good, a fixed number of days after the first visit.
RENEW_AFTER = timedelta(days=1)


def issue_token(user_id: str) -> str:
    """Sign a JWT carrying the user id, valid for JWT_TTL_DAYS."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=settings.jwt_ttl_days)
    payload = {
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, settings.session_secret, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> Optional[str]:
    """Return the subject (user id) if the token is valid and unexpired; else None."""
    claims = token_claims(token)
    return claims.get("sub") if claims else None


def token_claims(token: str | None) -> dict | None:
    """The claims of a valid, unexpired session token; None otherwise."""
    if not token:
        return None
    try:
        return jwt.decode(
            token,
            settings.session_secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return None


def set_auth_cookie(response: Response, token: str) -> None:
    """Write the session cookie with safe defaults (httpOnly, SameSite=Lax,
    Secure on an https deployment)."""
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.jwt_ttl_days * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax", secure=settings.secure_cookies, httponly=True)


def renew_session_if_due(request: Request, response: Response, user: User) -> bool:
    """Sliding expiry: re-issue the cookie of a person who is using the app,
    at most once a day. Returns True when a new cookie was set."""
    claims = token_claims(request.cookies.get(SESSION_COOKIE))
    if not claims or claims.get("sub") != user.id:
        return False
    issued = claims.get("iat")
    now = datetime.now(timezone.utc)
    if isinstance(issued, (int, float)) and now - datetime.fromtimestamp(issued, timezone.utc) < RENEW_AFTER:
        return False
    set_auth_cookie(response, issue_token(user.id))
    return True


def banned_session_owner(db: Session, token: str | None) -> User | None:
    """The banned account a still-valid session cookie belongs to, if any.
    get_optional_user treats such a cookie as no session at all, which made
    anonymous sign-up hand a banned person a fresh account on every reload."""
    claims = token_claims(token)
    if not claims:
        return None
    user = db.get(User, claims["sub"])
    return user if user is not None and user.is_banned and not user.is_deleted else None


# ── FastAPI dependencies ─────────────────────────────────────────────────────


def release_connection(db: Session) -> None:
    """End the read that loaded the viewer. The endpoint runs as a separate step
    on the thread pool; holding a pooled connection while waiting for that step
    lets a burst of requests hold every connection while waiting for threads,
    and every thread while waiting for connections. The viewer object stays
    loaded (the session does not expire it on commit)."""
    if db.in_transaction():
        db.commit()


def get_current_user(
    sheheri_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    db: Session = Depends(get_db),
) -> User:
    """
    Write routes: require a valid JWT cookie resolving to an existing, non-banned,
    non-deleted user. Raises 401 otherwise.
    """
    if not sheheri_session:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    user_id = decode_token(sheheri_session)
    if not user_id:
        raise HTTPException(status_code=401, detail="Session expired or invalid.")
    user = db.get(User, user_id)
    if not user or user.is_deleted:
        raise HTTPException(status_code=401, detail="User unavailable.")
    if user.is_banned:
        raise HTTPException(status_code=403, detail="Account is banned.")
    release_connection(db)
    return user


def get_optional_user(
    sheheri_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    db: Session = Depends(get_db),
) -> User | None:
    """
    Public read routes: returns the user if there's a valid session, else None.
    Never raises for missing/invalid tokens — lets the endpoint decide what to do
    with an anonymous viewer.
    """
    if not sheheri_session:
        return None
    user_id = decode_token(sheheri_session)
    if not user_id:
        return None
    user = db.get(User, user_id)
    release_connection(db)
    if not user or user.is_deleted or user.is_banned:
        return None
    return user


def get_account_owner(
    sheheri_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    db: Session = Depends(get_db),
) -> User:
    """Like get_current_user, but a banned account passes too. Only for what a
    person keeps the right to after a ban: a copy of their data, deleting the
    account, and complaints or appeals to the grievance officer."""
    if not sheheri_session:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    user_id = decode_token(sheheri_session)
    if not user_id:
        raise HTTPException(status_code=401, detail="Session expired or invalid.")
    user = db.get(User, user_id)
    if not user or user.is_deleted:
        raise HTTPException(status_code=401, detail="User unavailable.")
    release_connection(db)
    return user


def require_admin(viewer: User = Depends(get_current_user)) -> User:
    """Admin routes: chains on get_current_user and enforces is_admin."""
    if not viewer.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required.")
    return viewer
