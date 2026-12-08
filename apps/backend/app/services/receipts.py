"""Idempotency keys: a write sent twice is carried out once.

On a weak mobile signal the answer to "publish" can be lost after the post was
stored; the person taps again and the post appeared twice (a comment or a
message the same). The web app now sends an Idempotency-Key header that stays
the same for every retry of one draft. The first request stores a receipt with
the key in the same transaction as the post; a repeat finds the receipt and is
answered with the stored post. Two copies arriving at the same instant are
settled by the receipt's primary key: one commits, the other rolls back and
answers with the winner.
"""
from __future__ import annotations

import re
from datetime import timedelta

from fastapi import HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import RequestReceipt, utcnow

HEADER = "idempotency-key"
_VALID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
KEEP = timedelta(days=7)


def key_from(request: Request) -> str | None:
    key = request.headers.get(HEADER)
    if key is None or key == "":
        return None
    if not _VALID.match(key):
        raise HTTPException(status_code=422, detail="Idempotency-Key must be 8 to 64 letters, digits, - or _.")
    return key


def earlier(db: Session, user_id: str, key: str | None, kind: str) -> str | None:
    """The id this key already produced, or None."""
    if key is None:
        return None
    row = db.execute(select(RequestReceipt.kind, RequestReceipt.target_id)
                     .where(RequestReceipt.user_id == user_id, RequestReceipt.idempotency_key == key)).first()
    if row is None:
        return None
    if row.kind != kind:
        raise HTTPException(status_code=409, detail="This request key was already used for something else.")
    return row.target_id


def remember(db: Session, user_id: str, key: str | None, kind: str, target_id: str) -> None:
    if key is not None:
        db.add(RequestReceipt(user_id=user_id, idempotency_key=key, kind=kind, target_id=target_id, created_at=utcnow()))


def purge(db: Session) -> int:
    result = db.execute(delete(RequestReceipt).where(RequestReceipt.created_at < utcnow() - KEEP))
    db.commit()
    return result.rowcount or 0
