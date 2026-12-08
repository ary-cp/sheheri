"""
Sheheri · messages router

NOTE on encryption: DMs use Fernet symmetric encryption at rest (Task 6). This
is NOT end-to-end encryption — the server still has the key, which means:
  * If someone compromises the DB without the app key, they see nothing useful.
  * If someone compromises the app server (has access to ENCRYPTION_KEY), they
    can read everything.
For real E2E we'd need per-user keypairs + client-side encryption. Out of scope.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_current_user
from ..models import Conversation, DirectMessage, User
from ..rate_limit import limiter
from ..schemas import ConversationStart, MessageSend
from ..services import receipts
from ..services.dm_crypto import decrypt_message, encrypt_message, stored_ciphertext_placeholder
from ..services.social import (
    get_or_create_conversation,
    message_visible_to,
    new_conversations_today,
    refuse_blocked_message,
    send_direct_message,
    serialize_conversation,
    serialize_direct_message,
)


router = APIRouter(prefix="/api/messages", tags=["messages"], route_class=ReleaseSessionRoute)


@router.get("/conversations")
def list_conversations(
    limit: int = Query(default=50, ge=1, le=100),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    # Only conversations with at least one message this person may see: one
    # opened from ghost mode stays invisible to the person it was sent to.
    convos = db.scalars(
        select(Conversation)
        .where(
            (Conversation.user_a_id == viewer.id) | (Conversation.user_b_id == viewer.id),
            exists().where(DirectMessage.conversation_id == Conversation.id, message_visible_to(viewer.id)),
        )
        .order_by(Conversation.last_message_at.desc())
        .limit(limit)
    ).all()
    return {
        "conversations": [serialize_conversation(db, c, viewer.id) for c in convos],
    }


@router.post("/conversations")
@limiter.limit("10/minute")
def start_conversation(
    request: Request,
    payload: ConversationStart = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if viewer.id == payload.recipient_id:
        raise HTTPException(status_code=400, detail="Cannot message yourself.")

    recipient = db.get(User, payload.recipient_id)
    if not recipient or recipient.is_deleted or recipient.is_banned:
        raise HTTPException(status_code=404, detail="Recipient not found.")

    refuse_blocked_message(db, viewer.id, payload.recipient_id)

    key = receipts.key_from(request)
    a, b = sorted([viewer.id, payload.recipient_id])
    known = db.scalar(select(Conversation.id).where(Conversation.user_a_id == a, Conversation.user_b_id == b))
    if known is None and receipts.earlier(db, viewer.id, key, "message") is None:
        # Spam: a new account used to be able to open a conversation with
        # anyone whose id it saw, ten a minute without end. A daily number of
        # new conversations; people who already talk are not limited.
        allowance = get_settings().dm_new_conversations_per_day
        if viewer.created_at > datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24):
            allowance = max(1, allowance // 5)
        if new_conversations_today(db, viewer.id) >= allowance:
            raise HTTPException(status_code=429, detail=f"You can start {allowance} new conversations a day. Try again tomorrow.")

    convo = get_or_create_conversation(db, viewer.id, payload.recipient_id)
    msg = send_direct_message(db, viewer.id, convo.id, payload.content, receipt_key=key)

    return {
        "conversation": serialize_conversation(db, convo, viewer.id),
        "message": msg,
    }


@router.get("/conversations/{conversation_id}")
def get_conversation_messages(
    conversation_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    convo = db.get(Conversation, conversation_id)
    if not convo:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if viewer.id not in (convo.user_a_id, convo.user_b_id):
        raise HTTPException(status_code=403, detail="Not your conversation.")

    messages = db.scalars(
        select(DirectMessage)
        .where(DirectMessage.conversation_id == conversation_id, message_visible_to(viewer.id))
        .order_by(DirectMessage.created_at.desc())
        .limit(limit)
    ).all()

    # Mark incoming messages as read. Naive UTC to match the DateTime column.
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for msg in messages:
        if msg.sender_id != viewer.id and msg.read_at is None:
            msg.read_at = now
    db.commit()

    # Decrypt messages for response. Falls back to `content` for legacy messages
    # that predate encryption.
    payload_messages = []
    for msg in reversed(messages):
        serialized = serialize_direct_message(msg)
        if msg.encrypted_content:
            try:
                serialized["content"] = decrypt_message(msg.encrypted_content)
            except Exception:
                serialized["content"] = "[message unavailable]"
        payload_messages.append(serialized)

    return {
        "conversation": serialize_conversation(db, convo, viewer.id),
        "messages": payload_messages,
    }


@router.post("/conversations/{conversation_id}")
@limiter.limit("20/minute")
def send_message(
    request: Request,
    conversation_id: str,
    payload: MessageSend = Body(...),
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    msg = send_direct_message(db, viewer.id, conversation_id, payload.content, receipt_key=receipts.key_from(request))
    return {"message": msg}
