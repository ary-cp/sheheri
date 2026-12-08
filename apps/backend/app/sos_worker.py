"""Durable push outbox; run this worker after restarts to retry queued deliveries."""
import json
from datetime import timedelta
from sqlalchemy import or_, select
from .config import get_settings
from .database import SessionLocal
from .models import utcnow
from .models_sos import EmergencyEvent, EmergencyPresence, PushOutbox, PushSubscription


def deliver_event(event_id=None):
    settings = get_settings()
    if not settings.sos_sms_enabled or not settings.sos_vapid_private_key or not settings.sos_vapid_subject:
        return
    try:
        from pywebpush import webpush
    except ImportError:
        # Remain queued; no claim of delivery when the transport is unavailable.
        return
    with SessionLocal() as db:
        stmt = select(PushOutbox).where(PushOutbox.status == "queued", PushOutbox.attempts < 5, or_(PushOutbox.retry_at.is_(None), PushOutbox.retry_at <= utcnow()))
        if event_id:
            stmt = stmt.where(PushOutbox.event_id == event_id)
        rows = db.scalars(stmt.order_by(PushOutbox.id).limit(100).with_for_update(skip_locked=True)).all()
        for row in rows:
            event = db.get(EmergencyEvent, row.event_id)
            subscription = db.get(PushSubscription, row.endpoint_hash)
            presence = db.get(EmergencyPresence, subscription.user_id) if subscription else None
            row.attempts += 1
            # Stale emergency locations must not create alerts hours later.
            if not event or not subscription or not presence or not presence.opt_in or utcnow() - event.created_at > timedelta(minutes=10):
                row.status = "expired"
                continue
            try:
                webpush(subscription_info=subscription.subscription, data=json.dumps({"title": "Nearby SOS", "body": "Someone nearby requested help. Delivery does not guarantee a response.", "event_id": event.id, "latitude": event.latitude, "longitude": event.longitude}), vapid_private_key=settings.sos_vapid_private_key, vapid_claims={"sub": settings.sos_vapid_subject}, ttl=120, timeout=5)
                row.status = "delivered"; row.delivered_at = utcnow()
            except Exception:
                row.retry_at = utcnow() + timedelta(seconds=min(120, 10 * 2 ** row.attempts))
                if row.attempts >= 5:
                    row.status = "failed"
        db.commit()


if __name__ == "__main__":
    deliver_event()
