"""The privacy notice, and consent to it, before an account exists.

The DPDP Act 2023 (sections 5 and 6) asks for a notice before or when consent
is asked, consent given by a clear affirmative action, and the proof of it kept
by the service; the IT Rules 2021 ask an intermediary to remind people of its
rules and privacy policy at least once a year and, since 2026, of what breaking
the rules leads to at least once every three months.

So: a new account is only made together with an accepted notice (the person
ticks "I am 18 or older" and taps Agree; POST /api/users/bootstrap carries
both), every acceptance is a row in consent_records, and /api/users/me tells
the app when the notice changed (accept again) or a reminder is due.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import ConsentRecord, User


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def check_consent(consent) -> None:
    """Refuse unless `consent` accepts the current notice as an adult."""
    settings = get_settings()
    if consent is None:
        raise HTTPException(status_code=428, detail="Read the privacy notice and accept it to continue.")
    if consent.notice_version != settings.privacy_notice_version:
        raise HTTPException(status_code=409, detail="The privacy notice has changed since you opened it. Please read it again.")
    if consent.adult is not True:
        raise HTTPException(status_code=403, detail=f"Sheheri is only for people aged {settings.minimum_age} and older.")


def apply_consent(session: Session, user: User, consent, source: str = "web") -> None:
    """Record an accepted notice (call check_consent first). The caller commits."""
    now = _now()
    session.add(ConsentRecord(user_id=user.id, notice_version=consent.notice_version, language=consent.language,
                              adult_declared=True, source=source, given_at=now))
    user.consent_version = consent.notice_version
    user.consent_at = now
    # The notice states the rules, the privacy policy and the consequences of
    # breaking the rules: accepting it counts as both reminders.
    user.privacy_reminded_at = now
    user.rules_reminded_at = now


def _due(last: datetime | None, days: int, now: datetime) -> bool:
    return bool(days) and (last is None or now - last >= timedelta(days=days))


def consent_state(user: User, now: datetime | None = None) -> dict[str, object]:
    """What the app must ask or show this account (part of its own record)."""
    settings = get_settings()
    now = now or _now()
    required = user.consent_version != settings.privacy_notice_version
    return {
        "notice_version": settings.privacy_notice_version,
        "accepted_version": user.consent_version,
        "accepted_at": user.consent_at.isoformat() + "Z" if user.consent_at else None,
        "required": required,
        "privacy_reminder_due": not required and _due(user.privacy_reminded_at, settings.privacy_reminder_days, now),
        "rules_reminder_due": not required and _due(user.rules_reminded_at, settings.rules_reminder_days, now),
    }


def mark_reminded(user: User, kind: str) -> None:
    now = _now()
    if kind == "privacy":
        user.privacy_reminded_at = now
    elif kind == "rules":
        user.rules_reminded_at = now
    else:
        raise HTTPException(status_code=422, detail="Unknown notice.")
