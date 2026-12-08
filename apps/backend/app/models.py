from __future__ import annotations

import enum
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, JSON, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym

from .database import Base
from .spatial import location_type


def utcnow() -> datetime:
    # Task 4: datetime.utcnow() is deprecated in Python 3.12+. We compute the
    # tz-aware UTC instant, then strip tzinfo because our DateTime columns are
    # naive (SQLite) — this keeps writes consistent with historic rows and
    # avoids mixing tz-aware and naive values when loading.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def make_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


class AccountStatus(str, enum.Enum):
    """users.moderation_status: the clean state plus the three penalty steps."""
    ACTIVE = "active"
    WARNING = "warning"
    GHOST_MODE = "ghost_mode"  # shadowban: content stays visible to its author only
    BANNED = "banned"


ACCOUNT_STATUSES: tuple[str, ...] = tuple(status.value for status in AccountStatus)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("moderation_status IN ('active','warning','ghost_mode','banned')", name="ck_user_moderation_status"),
        # Small partial index: "who is restricted right now" without scanning every user.
        Index("ix_users_restricted", "moderation_status", postgresql_where=text("moderation_status <> 'active'"), sqlite_where=text("moderation_status <> 'active'")),
        # Rankings and the trending leaderboard sort everybody by Aura (migration 009).
        Index("ix_users_aura", "aura"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("usr"))
    google_sid: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    github_sid: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    twitter_sid: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    username: Mapped[str | None] = mapped_column(String(60), nullable=True)
    anonymous_name: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    pronouns: Mapped[str | None] = mapped_column(String(40), nullable=True)
    age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profile_image: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    aura: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    aura_vote_eligible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    moderation_status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    is_verified_business: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False, index=True)
    business_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    business_category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    business_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    business_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The privacy notice this account accepted, and when (consent_records keeps
    # every acceptance); when the reminders the IT Rules ask for were last shown.
    consent_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    privacy_reminded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rules_reminded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Spec names for the same columns. The live table keeps its column names.
    alias: Mapped[str] = synonym("anonymous_name")
    aura_score: Mapped[int] = synonym("aura")
    account_status: Mapped[str] = synonym("moderation_status")

    posts: Mapped[list["Post"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    comments: Mapped[list["Comment"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    bookmarks: Mapped[list["Bookmark"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Place(Base):
    __tablename__ = "places"
    __table_args__ = (
        CheckConstraint("status IN ('pending','approved','rejected','withdrawn')", name="ck_place_status"),
        CheckConstraint("latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180", name="ck_place_coords"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("plc"))
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text()).with_variant(JSON(), "sqlite"), default=list, nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    location: Mapped[str] = mapped_column(location_type, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)
    creator_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    show_credit: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Discoverer credit is independent of the merchant's reviewed ownership.
    business_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)


class FlashOffer(Base):
    __tablename__ = "flash_offers"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_flash_offer_expiry"),
        Index("ix_flash_offers_business_active_expiry", "business_id", "is_active", "expires_at"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("off"))
    business_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    place_id: Mapped[str | None] = mapped_column(ForeignKey("places.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    discount_tag: Mapped[str] = mapped_column(String(40), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: utcnow() + timedelta(hours=24), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False, index=True)


class BusinessReview(Base):
    __tablename__ = "business_reviews"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("brv"))
    business_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    admin_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    place_id: Mapped[str | None] = mapped_column(ForeignKey("places.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class PlaceEdit(Base):
    __tablename__ = "place_edits"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("edt"))
    place_id: Mapped[str] = mapped_column(ForeignKey("places.id"), nullable=False, index=True)
    creator_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    proposed: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    review_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class LifetimeInteraction(Base):
    """Immutable first reaction/save; retained when a vote or save is removed."""
    __tablename__ = "lifetime_interactions"
    __table_args__ = (
        UniqueConstraint("actor_id", "target_type", "target_id", "channel", name="uq_lifetime_actor_target_channel"),
        CheckConstraint("(channel = 'vote' AND kind IN ('likes','dislikes')) OR (channel = 'save' AND kind = 'bookmarks')", name="ck_lifetime_kind"),
        CheckConstraint("actor_id <> recipient_id", name="ck_lifetime_not_self"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("lti"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    recipient_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[str] = mapped_column(String(40), nullable=False)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(15), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AuraPenalty(Base):
    __tablename__ = "aura_penalties"
    penalty_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    admin_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[str] = mapped_column(String(40), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    __table_args__ = (CheckConstraint("amount > 0", name="ck_aura_penalty_positive"),)


class AuraSnapshot(Base):
    """One published Aura state. Immediate slots (a discovery, a moderation
    action) keep one row per event. The regular "batch" slot keeps one row per
    distinct state: while the score stays the same, bucket and created_at move
    forward to the latest publication instead of a new row being added, and
    payload["snapshot_bucket"] still names the bucket that state first appeared in."""
    __tablename__ = "aura_snapshots"
    __table_args__ = (
        UniqueConstraint("user_id", "policy_version", "bucket", "slot", name="uq_aura_snapshot_slot"),
        CheckConstraint("raw_aura >= 0 AND display_aura >= 0", name="ck_aura_snapshot_nonnegative"),
        # "The latest snapshot of this profile" without sorting its whole history.
        Index("ix_aura_snapshots_user_latest", "user_id", "policy_version", "created_at", "id"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("asp"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    policy_version: Mapped[str] = mapped_column(String(40), nullable=False)
    bucket: Mapped[int] = mapped_column(BigInteger, nullable=False)
    slot: Mapped[str] = mapped_column(String(120), default="batch", nullable=False)
    raw_aura: Mapped[float] = mapped_column(Float, nullable=False)
    display_aura: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AuraReward(Base):
    __tablename__ = "aura_rewards"
    __table_args__ = (CheckConstraint("amount >= 0", name="ck_aura_reward_nonnegative"),)
    reward_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    place_id: Mapped[str] = mapped_column(ForeignKey("places.id"), nullable=False, unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class ModerationAction(Base):
    __tablename__ = "moderation_actions"
    __table_args__ = (Index("ix_moderation_actions_user_created", "user_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("mod"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    admin_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class ModerationAutoAction(Base):
    """Ledger of automatic moderation steps, including the release of a timed
    shadowban back to "warning".

    penalty_id names the transition itself (account, new status, and the moment
    of the status change it follows), so a repeated or concurrent evaluation of
    the same step cannot record, or apply, it twice.
    """
    __tablename__ = "moderation_auto_actions"
    __table_args__ = (
        CheckConstraint("to_status IN ('warning','ghost_mode','banned')", name="ck_auto_action_step"),
        Index("ix_moderation_auto_actions_user_created", "user_id", "created_at"),
    )
    penalty_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    from_status: Mapped[str] = mapped_column(String(20), nullable=False)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    # People, each counted once: how many reported, out of how many saw the posts.
    reporters: Mapped[int] = mapped_column(Integer, nullable=False)
    audience: Mapped[int] = mapped_column(Integer, nullable=False)
    ratio: Mapped[float] = mapped_column(Float, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class FeedExposure(Base):
    __tablename__ = "feed_exposures"
    __table_args__ = (
        UniqueConstraint("post_id", "viewer_id", name="uq_exposure_viewer_post"),
        # One person's history (account deletion and export): without it a
        # deletion read all 3.8 million rows and ran past the statement timeout.
        Index("ix_feed_exposures_viewer", "viewer_id"),
        # Erasing feed history older than FEED_HISTORY_DAYS (migration 012).
        Index("ix_feed_exposures_created", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("exp"))
    post_id: Mapped[str] = mapped_column(ForeignKey("posts.id"), nullable=False, index=True)
    viewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("pst"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    image_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)
    place: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    # TODO: MOHALLAS — add `mohalla_id: Mapped[str | None] = mapped_column(ForeignKey("mohallas.id"))`
    # once the mohalla (neighborhood) feature ships. Also index for grouped feeds.
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    vote_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bookmark_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    report_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Ephemeral posts (auto-expire after 24h)
    is_ephemeral: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    # Location verification
    is_verified_location: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location: Mapped[str | None] = mapped_column(location_type, nullable=True)
    place_id: Mapped[str | None] = mapped_column(ForeignKey("places.id"), nullable=True, index=True)

    user: Mapped["User"] = relationship(back_populates="posts")
    comments: Mapped[list["Comment"]] = relationship(back_populates="post", cascade="all, delete-orphan")
    bookmarks: Mapped[list["Bookmark"]] = relationship(back_populates="post", cascade="all, delete-orphan")
    poll: Mapped["Poll | None"] = relationship(back_populates="post", uselist=False, cascade="all, delete-orphan")


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("cmt"))
    post_id: Mapped[str] = mapped_column(ForeignKey("posts.id"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    reply_to_id: Mapped[str | None] = mapped_column(ForeignKey("comments.id"), nullable=True, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    media_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    vote_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    report_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user: Mapped["User"] = relationship(back_populates="comments")
    post: Mapped["Post"] = relationship(back_populates="comments")
    reply_to: Mapped["Comment | None"] = relationship(remote_side="Comment.id")


class Vote(Base):
    """The current vote of one account on one item. A cleared vote is no row."""
    __tablename__ = "votes"
    __table_args__ = (
        UniqueConstraint("user_id", "target_type", "target_id", name="uq_vote_actor_target"),
        CheckConstraint("net_addition IN (-1, 1)", name="ck_vote_value"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("vte"))
    target_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    net_addition: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("reporter_id", "target_type", "target_id", name="uq_report_actor_target"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("rpt"))
    target_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    reporter_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Bookmark(Base):
    __tablename__ = "bookmarks"
    __table_args__ = (UniqueConstraint("user_id", "post_id", name="uq_bookmark_user_post"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("bmk"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    post_id: Mapped[str] = mapped_column(ForeignKey("posts.id"), nullable=False, index=True)
    saved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="bookmarks")
    post: Mapped["Post"] = relationship(back_populates="bookmarks")


class AuraHistory(Base):
    __tablename__ = "aura_history"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("aur"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    change: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Block(Base):
    __tablename__ = "blocks"
    __table_args__ = (UniqueConstraint("blocker_id", "blocked_id", name="uq_block_pair"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("blk"))
    blocker_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    blocked_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    blocked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)


class ConsentRecord(Base):
    """Every acceptance of the privacy notice (migration 012). The DPDP Act
    puts the proof that notice was given and consent obtained on the service,
    so rows are only added, and they stay when the account is deleted."""
    __tablename__ = "consent_records"
    __table_args__ = (Index("ix_consent_records_user", "user_id", "given_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("cns"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(20), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="en")
    adult_declared: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="web")
    given_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


GRIEVANCE_CATEGORIES = ("intimate_image", "impersonation", "content", "account", "privacy", "other")


class Grievance(Base):
    """A complaint to the grievance officer (IT Rules 2021, rule 3(2)), or a
    request about one's personal data (DPDP Act section 13). Anyone can file
    one, with or without an account (migration 012)."""
    __tablename__ = "grievances"
    __table_args__ = (
        CheckConstraint("status IN ('open','in_progress','resolved','rejected')", name="ck_grievance_status"),
        Index("ix_grievances_status_due", "status", "due_at"),
        Index("ix_grievances_user", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("grv"))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    target: Mapped[str | None] = mapped_column(String(300), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    contact: Mapped[str | None] = mapped_column(String(200), nullable=True)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="en")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    response: Mapped[str | None] = mapped_column(Text, nullable=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    handled_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # For someone without an account: the ticket number and this key show its status.
    access_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class MediaDeletion(Base):
    """An uploaded photo to erase from storage once no live post, comment or
    profile uses it (migration 012). Photos of reported content wait for the
    deleted-account hold to end."""
    __tablename__ = "media_deletions"
    __table_args__ = (Index("ix_media_deletions_due", "delete_after"),)

    url: Mapped[str] = mapped_column(String(255), primary_key=True)
    queued_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    delete_after: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)


class DeletedAccountHold(Base):
    """What a deleted account leaves behind for lawful requests, for a limited
    time (DELETED_ACCOUNT_HOLD_DAYS, migration 011): its sign-in details and
    the posts and comments of it that were removed or reported, as they were.
    Sealed with ENCRYPTION_KEY; no route reads it (services/account.read_hold
    for an operator answering a court or police request). The moderation
    sweep erases it after purge_after."""
    __tablename__ = "deleted_account_holds"
    __table_args__ = (Index("ix_deleted_account_holds_purge", "purge_after"),)

    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    purge_after: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    sealed: Mapped[str] = mapped_column(Text, nullable=False)


class RequestReceipt(Base):
    """A write the API already carried out for an Idempotency-Key. A phone on a
    weak signal resends a post whose answer it never received; with the same
    key the API answers with what it stored the first time instead of storing
    it again (migration 010). Kept 7 days."""
    __tablename__ = "request_receipts"
    __table_args__ = (Index("ix_request_receipts_created", "created_at"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


# ── Notifications ──────────────────────────────────────────────────────────────

class Notification(Base):
    __tablename__ = "notifications"
    # One person's notifications, newest first, without sorting all of them (migration 009).
    __table_args__ = (Index("ix_notifications_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("ntf"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    # kind values: "vote", "comment", "reply", "bookmark", "poll_vote", "dm", "aura_milestone"
    source_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[str] = mapped_column(String(40), nullable=False)
    summary: Mapped[str] = mapped_column(String(200), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)

    source_user: Mapped["User | None"] = relationship(foreign_keys=[source_user_id])


# ── Polls ──────────────────────────────────────────────────────────────────────

class Poll(Base):
    __tablename__ = "polls"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("pol"))
    post_id: Mapped[str] = mapped_column(ForeignKey("posts.id"), unique=True, nullable=False)
    question: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    closes_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    post: Mapped["Post"] = relationship(back_populates="poll")
    options: Mapped[list["PollOption"]] = relationship(back_populates="poll", cascade="all, delete-orphan")


class PollOption(Base):
    __tablename__ = "poll_options"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("plo"))
    poll_id: Mapped[str] = mapped_column(ForeignKey("polls.id"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    vote_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    poll: Mapped["Poll"] = relationship(back_populates="options")


class PollVote(Base):
    __tablename__ = "poll_votes"
    __table_args__ = (UniqueConstraint("poll_id", "user_id", name="uq_poll_vote_user"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("plv"))
    poll_id: Mapped[str] = mapped_column(ForeignKey("polls.id"), nullable=False, index=True)
    option_id: Mapped[str] = mapped_column(ForeignKey("poll_options.id"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


# ── Direct Messages ────────────────────────────────────────────────────────────

class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("user_a_id", "user_b_id", name="uq_conversation_pair"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("cnv"))
    user_a_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    user_b_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    last_message_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    messages: Mapped[list["DirectMessage"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")
    user_a: Mapped["User"] = relationship(foreign_keys=[user_a_id])
    user_b: Mapped["User"] = relationship(foreign_keys=[user_b_id])


class DirectMessage(Base):
    __tablename__ = "direct_messages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: make_id("msg"))
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), nullable=False, index=True)
    sender_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    # `content` stays for legacy plaintext rows. New writes go to encrypted_content
    # (Task 6). Keeping `content` non-null for back-compat — we write a placeholder
    # when storing ciphertext.
    content: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Sent while the sender was in ghost mode (shadowbanned): the sender sees it
    # as sent, the recipient never sees it (migration 009).
    hidden_from_recipient: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
    sender: Mapped["User"] = relationship(foreign_keys=[sender_id])
