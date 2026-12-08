"""Private recipient location and durable emergency push delivery records."""
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base
from .models import make_id, utcnow
from .spatial import location_type


class SmsBinding(Base):
    __tablename__ = "sms_bindings"
    sender_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, unique=True)
    verified_at: Mapped[object] = mapped_column(DateTime, default=utcnow, nullable=False)


class EmergencyPresence(Base):
    __tablename__ = "emergency_presence"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location: Mapped[str | None] = mapped_column(location_type, nullable=True)
    opt_in: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_seen: Mapped[object] = mapped_column(DateTime, default=utcnow, nullable=False)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    endpoint_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    subscription: Mapped[dict] = mapped_column(JSON, nullable=False)


class EmergencyEvent(Base):
    __tablename__ = "emergency_events"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("sos"))
    provider_message_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime, default=utcnow, nullable=False)


class PushOutbox(Base):
    __tablename__ = "push_outbox"
    __table_args__ = (UniqueConstraint("event_id", "endpoint_hash", name="uq_sos_event_endpoint"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("psh"))
    event_id: Mapped[str] = mapped_column(ForeignKey("emergency_events.id"), nullable=False, index=True)
    endpoint_hash: Mapped[str] = mapped_column(ForeignKey("push_subscriptions.endpoint_hash"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retry_at: Mapped[object | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[object | None] = mapped_column(DateTime, nullable=True)
