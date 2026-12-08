"""Authenticated SMS adapter contract. A browser HTTP request is not offline SMS."""
import hashlib
import hmac
import json
import math
import re
import time
from datetime import timedelta
from urllib.parse import urlparse
import anyio
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from ..config import get_settings
from ..database import ReleaseSessionRoute, get_db, private_limiter
from ..dependencies import get_current_user
from ..models import User, utcnow
from ..models_sos import EmergencyEvent, EmergencyPresence, PushOutbox, PushSubscription, SmsBinding
from ..rate_limit import limiter
from ..schemas import PresenceInput, SmsPayload, SosAccepted, SubscriptionInput
from ..spatial import point_text, within_expression

router = APIRouter(prefix="/api", tags=["emergency"], route_class=ReleaseSessionRoute)
SOS_RADIUS_M = 500  # nearby alerts reach opted-in people inside this radius only


@router.post("/sos/presence")
@limiter.limit("30/minute")
def update_presence(request: Request, payload: PresenceInput, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.opt_in and (payload.latitude is None or payload.longitude is None):
        raise HTTPException(422, "Both coordinates are required for nearby alerts.")
    row = db.get(EmergencyPresence, viewer.id) or EmergencyPresence(user_id=viewer.id)
    row.opt_in = payload.opt_in; row.last_seen = utcnow()
    row.latitude = payload.latitude if payload.opt_in else None
    row.longitude = payload.longitude if payload.opt_in else None
    row.location = point_text(row.latitude, row.longitude) if payload.opt_in else None
    db.add(row); db.commit()
    return {"opt_in": row.opt_in}


@router.post("/push/subscriptions")
@limiter.limit("10/minute")
def subscribe(request: Request, payload: SubscriptionInput, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    parsed = urlparse(payload.endpoint)
    host = parsed.hostname or ""
    allowed = host in {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"} or host.endswith(".push.services.mozilla.com") or host.endswith(".notify.windows.com")
    if parsed.scheme != "https" or not allowed or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise HTTPException(422, "Unsupported push endpoint.")
    if set(payload.keys) != {"p256dh", "auth"} or any(not v or len(v) > 200 for v in payload.keys.values()):
        raise HTTPException(422, "Invalid push subscription keys.")
    digest = hashlib.sha256(payload.endpoint.encode()).hexdigest()
    row = db.get(PushSubscription, digest)
    if row and row.user_id != viewer.id:
        raise HTTPException(409, "Subscription belongs to another account.")
    if not row:
        row = PushSubscription(endpoint_hash=digest, user_id=viewer.id)
    row.subscription = payload.model_dump(); db.add(row); db.commit()
    return {"registered": True}


def sender_digest(phone):
    return hmac.new(get_settings().session_secret.encode(), phone.encode(), hashlib.sha256).hexdigest()


def ingest_sms(db, payload):
    # A verified sender binding must be populated by the chosen provider's OTP
    # enrollment flow. An arbitrary body user id is never sufficient authority.
    binding = db.get(SmsBinding, sender_digest(payload.sender))
    parts = payload.text.strip().split()
    if len(parts) != 4 or parts[0].upper() != "SOS":
        raise HTTPException(422, "Expected SOS, account id, latitude and longitude.")
    if not binding or binding.user_id != parts[1]:
        raise HTTPException(403, "SMS sender is not verified for this account.")
    user = db.scalar(select(User).where(User.id == binding.user_id).with_for_update(key_share=True))
    if not user or user.is_deleted or user.is_banned:
        raise HTTPException(403, "Account unavailable.")
    try:
        lat, lng = float(parts[2]), float(parts[3])
        if not math.isfinite(lat) or not math.isfinite(lng) or abs(lat) > 90 or abs(lng) > 180:
            raise ValueError()
    except ValueError:
        raise HTTPException(422, "Invalid emergency coordinates.")
    old = db.scalar(select(EmergencyEvent).where(EmergencyEvent.provider_message_id == payload.provider_message_id))
    if old:
        if old.user_id != user.id:
            raise HTTPException(409, "Gateway message id belongs to another alert.")
        return old, False
    # Prevent distinct gateway message ids from flooding a neighbourhood.
    recent = db.scalar(select(EmergencyEvent).where(EmergencyEvent.user_id == user.id, EmergencyEvent.created_at >= utcnow() - timedelta(minutes=2)))
    if recent:
        raise HTTPException(429, "An alert was already accepted recently.")
    event = EmergencyEvent(provider_message_id=payload.provider_message_id, user_id=user.id, latitude=lat, longitude=lng)
    db.add(event)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return db.scalar(select(EmergencyEvent).where(EmergencyEvent.provider_message_id == payload.provider_message_id)), False
    subscriptions = db.scalars(select(PushSubscription).join(EmergencyPresence, EmergencyPresence.user_id == PushSubscription.user_id).join(User, User.id == PushSubscription.user_id).where(
        EmergencyPresence.opt_in.is_(True), EmergencyPresence.last_seen >= utcnow() - timedelta(minutes=5),
        User.is_deleted.is_(False), User.is_banned.is_(False), User.id != user.id,
        within_expression(db, EmergencyPresence, lat, lng, SOS_RADIUS_M),
    )).all()
    for subscription in subscriptions:
        db.add(PushOutbox(event_id=event.id, endpoint_hash=subscription.endpoint_hash))
    db.commit()
    return event, True


# /sos/sms-fallback is the documented name for the offline fallback; /sos/sms is
# kept for gateways already configured against it. Both are the same handler.
@router.post("/sos/sms-fallback", status_code=202, response_model=SosAccepted)
@router.post("/sos/sms", status_code=202, response_model=SosAccepted)
@limiter.limit("30/minute")
async def sms_webhook(request: Request, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.sos_sms_enabled or not settings.sos_gateway_secret or len(settings.sos_gateway_secret) < 32 or not settings.sos_vapid_private_key or not settings.sos_vapid_subject:
        raise HTTPException(503, "SMS emergency transport is not configured.")
    raw = await request.body()
    if len(raw) > 4096:
        raise HTTPException(413, "SMS payload is too large.")
    timestamp = request.headers.get("X-Sheheri-Timestamp", "")
    signature = request.headers.get("X-Sheheri-Signature", "")
    try:
        if abs(time.time() - int(timestamp)) > 300:
            raise ValueError()
    except (ValueError, OverflowError):
        raise HTTPException(401, "Gateway request expired or invalid.")
    expected = hmac.new(settings.sos_gateway_secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    # Compared as bytes: compare_digest raises on non-ASCII text, and a junk
    # header must be a 401, not a server error.
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        raise HTTPException(401, "Invalid SMS gateway signature.")
    try:
        payload = SmsPayload.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "Invalid SMS gateway payload.")
    # On threads of its own: run on the event loop, this database work stopped
    # every other request of the process while it waited (up to the 30-second
    # pool timeout under a burst), and an SOS must not queue behind ordinary
    # requests for a thread either.
    event, created = await anyio.to_thread.run_sync(ingest_sms, db, payload, limiter=private_limiter("sos", 4))
    if created:
        from ..sos_worker import deliver_event
        tasks.add_task(deliver_event, event.id)
    return {"status": "queued" if created else "already_accepted", "event_id": event.id, "delivery_guaranteed": False}
