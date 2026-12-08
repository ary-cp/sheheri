import re
import unicodedata
from typing import Literal

from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StrictBool, field_validator, model_validator

from .text_rules import clean_line, clean_text


def _lines(value):
    """Single-line fields (titles, names, tags, poll options): one Unicode form,
    no invisible or direction characters, no line breaks."""
    if isinstance(value, list):
        return [clean_line(item) for item in value]
    return clean_line(value)


def _block(value):
    """Multi-line text (posts, comments, messages): the same, keeping line breaks."""
    return clean_text(value)


NULL_ISLAND = "Your phone did not give a real position (it said 0, 0). Turn on location or choose a place on the map."


def _real_position(latitude, longitude) -> None:
    """A phone without a GPS fix (or an emulator) reports exactly 0, 0: a
    spot in the Atlantic, where nobody would ever see the post or the place."""
    if latitude == 0 and longitude == 0:
        raise ValueError(NULL_ISLAND)


AccountStatusName = Literal["active", "warning", "ghost_mode", "banned"]
PlaceCategory = Literal["cafe", "restaurant", "shop", "campus", "library", "park", "sports", "other"]
PlaceStatus = Literal["pending", "approved", "rejected", "withdrawn"]


def normalize_place_text(value: str) -> str:
    """Case-folded, single-spaced form used to compare place names and aliases."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value).casefold().strip())


MEDIA_URL_MAX = 255   # the columns are VARCHAR(255)
_UPLOAD_PATH = re.compile(r"^/uploads/[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")


def clean_media_url(value: str | None) -> str | None:
    """An image address a post, comment or profile may carry.

    Only images uploaded through Sheheri: this server's /uploads/... files
    (stored as the relative path, whatever host the client put in front) or
    the configured Cloudinary account, plus any host listed in MEDIA_URL_HOSTS.
    Any other address would make every reader's browser call a server the
    author chose, which tells that server who read the post and when.
    """
    from urllib.parse import urlsplit
    from .config import get_settings
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > MEDIA_URL_MAX:
        raise ValueError(f"Image address is too long (at most {MEDIA_URL_MAX} characters).")
    if _UPLOAD_PATH.match(value):
        return value
    try:
        parts = urlsplit(value)
    except ValueError:
        raise ValueError("Invalid image address.")
    if parts.scheme in ("http", "https") and _UPLOAD_PATH.match(parts.path) and not parts.query and not parts.fragment:
        return parts.path
    settings = get_settings()
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and not parts.username and not parts.password and parts.port in (None, 443):
        cloud = (settings.cloudinary_cloud_name or "").strip()
        if host == "res.cloudinary.com" and cloud and parts.path.startswith(f"/{cloud}/"):
            return value
        if host and host in settings.extra_media_hosts:
            return value
    raise ValueError("Images must be uploaded through Sheheri.")


class ProfileUpdate(BaseModel):
    username: str | None = Field(default=None, max_length=60)
    anonymous_name: str | None = Field(default=None, min_length=3, max_length=40)
    bio: str | None = Field(default=None, max_length=240)
    pronouns: str | None = Field(default=None, max_length=40)
    age: int | None = Field(default=None, le=120)
    profile_image: str | None = None

    @field_validator("profile_image")
    @classmethod
    def uploaded_image(cls, value):
        return clean_media_url(value)

    @field_validator("age")
    @classmethod
    def adult(cls, value):
        # Accounts are for adults only (DPDP Act: a child's data needs a
        # parent's verifiable consent, which the app does not collect).
        from .config import get_settings
        minimum = get_settings().minimum_age
        if value is not None and value < minimum:
            raise ValueError(f"Sheheri is only for people aged {minimum} and older.")
        return value

    @field_validator("username", "pronouns", "anonymous_name", mode="before")
    @classmethod
    def one_line(cls, value):
        return _lines(value)

    @field_validator("bio", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)


class ConsentPayload(BaseModel):
    """The privacy notice the person read and accepted, and their age statement."""
    notice_version: str = Field(min_length=1, max_length=20)
    # Strictly true or false: the record is proof of a clear "yes, I am 18 or
    # older" (a lenient bool also took "yes", "on" and 1 for it).
    adult: StrictBool
    language: Literal["en", "hi"] = "en"


class BootstrapRequest(BaseModel):
    """POST /api/users/bootstrap: a new account needs an accepted notice."""
    consent: ConsentPayload | None = None


class NoticeShown(BaseModel):
    kind: Literal["privacy", "rules"]


class GrievanceCreate(BaseModel):
    """A complaint to the grievance officer, or a request about one's data."""
    category: Literal["intimate_image", "impersonation", "content", "account", "privacy", "other"]
    description: str = Field(min_length=10, max_length=4000)
    target: str | None = Field(default=None, max_length=300)       # a link or id of the post, comment or account concerned
    contact: str | None = Field(default=None, max_length=200)      # how to reach someone without an account
    language: Literal["en", "hi"] = "en"

    @field_validator("description", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)

    @field_validator("target", "contact", mode="before")
    @classmethod
    def one_line(cls, value):
        return _lines(value) or None


class GrievanceUpdate(BaseModel):
    status: Literal["in_progress", "resolved", "rejected"]
    response: str = Field(default="", max_length=4000)

    @field_validator("response", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)


class AccountDeletion(BaseModel):
    """DELETE /api/users/me: the current alias, typed by the person, confirms it."""
    confirm: str = Field(min_length=1, max_length=60)


class PostCreate(BaseModel):
    place_id: str | None = None
    title: str = Field(min_length=6, max_length=120)
    content: str = Field(min_length=16, max_length=2200)
    place: str = Field(min_length=2, max_length=120)
    category: str = Field(min_length=3, max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=6)
    image_url: str | None = None
    # Ephemeral posts
    is_ephemeral: bool = False
    # Location verification
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    # Optional poll
    poll_question: str | None = Field(default=None, max_length=200)
    poll_options: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("image_url")
    @classmethod
    def uploaded_image(cls, value):
        return clean_media_url(value)

    @field_validator("title", "place", "category", "tags", "poll_question", "poll_options", mode="before")
    @classmethod
    def one_line(cls, value):
        return _lines(value)

    @field_validator("content", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)

    @model_validator(mode="after")
    def real_position(self):
        _real_position(self.latitude, self.longitude)
        return self

    @field_validator("tags")
    @classmethod
    def short_tags(cls, values):
        if any(len(tag.strip()) > 40 for tag in values):
            raise ValueError("Each tag can be at most 40 characters.")
        return values

    @field_validator("poll_options")
    @classmethod
    def clean_options(cls, values):
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("Poll options cannot be empty.")
        # The option column is VARCHAR(120): longer text used to come back as a
        # misleading "cannot be stored (NUL character)" error on PostgreSQL.
        if any(len(value) > 120 for value in cleaned):
            raise ValueError("Each poll option can be at most 120 characters.")
        if len({value.casefold() for value in cleaned}) != len(cleaned):
            raise ValueError("Poll options must be different from each other.")
        return cleaned


class CommentCreate(BaseModel):
    content: str = Field(min_length=2, max_length=1200)
    reply_to_id: str | None = None
    media_url: str | None = None

    @field_validator("content", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)

    @field_validator("media_url")
    @classmethod
    def uploaded_image(cls, value):
        return clean_media_url(value)


class VoteCreate(BaseModel):
    target_type: Literal["post", "comment"]
    target_id: str
    # Desired state, not a toggle operation: retries have the same result.
    value: Literal[-1, 0, 1]


class BookmarkToggle(BaseModel):
    post_id: str
    # Optional desired state. Without it the call flips the save, as before;
    # with it a repeated request (double tap, network retry) changes nothing.
    saved: bool | None = None


class ReportCreate(BaseModel):
    target_type: Literal["user", "post", "comment"]
    target_id: str
    description: str = Field(min_length=8, max_length=320)

    @field_validator("description", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)


class BlockToggle(BaseModel):
    blocked_id: str


# ── Polls ──────────────────────────────────────────────────────────────────────

class PollVoteCreate(BaseModel):
    poll_id: str
    option_id: str


# ── Direct Messages ────────────────────────────────────────────────────────────

class ConversationStart(BaseModel):
    recipient_id: str
    content: str = Field(min_length=1, max_length=1200)

    @field_validator("content", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)


class MessageSend(BaseModel):
    content: str = Field(min_length=1, max_length=1200)

    @field_validator("content", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)


# ── Admin / Moderation ─────────────────────────────────────────────────────────

class ReportAction(BaseModel):
    action: Literal["dismiss", "warn", "delete_content", "ban_user"]
    reason: str = Field(default="", max_length=320)
    # Close every open report on the same item with this decision: one post
    # reported by 150 people is one decision, not 150.
    close_all: bool = False


# ── Places (community map) ─────────────────────────────────────────────────────

class PlaceInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    category: PlaceCategory
    description: str = Field(default="", max_length=500)
    aliases: list[str] = Field(default_factory=list, max_length=12)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    show_credit: bool = True

    @field_validator("name", "aliases", mode="before")
    @classmethod
    def one_line(cls, value):
        return _lines(value)

    @field_validator("description", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)

    # (No 0, 0 check here: a place is pinned by a tap on the map, not by the
    # phone's GPS, and an approval validates the stored place again.)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Place name is too short.")
        return value

    @field_validator("aliases")
    @classmethod
    def clean_aliases(cls, values):
        cleaned = list(dict.fromkeys(normalize_place_text(v) for v in values if v.strip()))
        # Checked after case-folding, which can lengthen text ("ß" becomes "ss").
        # The stored form is what a later approval validates again.
        if any(len(v) > 120 for v in cleaned):
            raise ValueError("Alias is too long.")
        return cleaned


class PlaceSubmit(PlaceInput):
    """POST /api/places/submit. A likely duplicate is refused unless the contributor
    has seen the candidates and confirms that this is a different place."""
    confirmed_distinct: bool = False


class ReviewInput(BaseModel):
    action: Literal["approve", "reject"]
    reason: str = Field(default="", max_length=500)
    confirmed_distinct: bool = False


class CreditInput(BaseModel):
    show_credit: bool


class ApprovePlaceRequest(BaseModel):
    """POST /api/admin/approve_place."""
    place_id: str = Field(min_length=1, max_length=40)
    reason: str = Field(default="", max_length=500)
    confirmed_distinct: bool = False


class PlaceCredit(BaseModel):
    id: str | None
    alias: str


class DuplicateMatch(BaseModel):
    name_similarity: float
    alias: bool


class PlaceOut(BaseModel):
    id: str
    name: str
    category: str
    description: str
    aliases: list[str]
    latitude: float
    longitude: float
    status: PlaceStatus
    post_count: int = 0
    distance_m: float | None = None
    discoverer: PlaceCredit | None = None
    is_owner: bool = False
    show_credit: bool | None = None
    review_note: str | None = None
    created_at: str
    # Present on duplicate candidates only: why this place was matched.
    match: DuplicateMatch | None = None
    business: dict | None = None


class PlaceSubmitResponse(BaseModel):
    place: PlaceOut
    candidates: list[PlaceOut]
    # False when an identical pending submission of yours already existed
    # (double tap or retry) and was returned instead of creating a second pin.
    created: bool


class RewardOut(BaseModel):
    reward_id: str
    amount: int


class ApprovePlaceResponse(BaseModel):
    place: PlaceOut
    # True only for the request that actually granted the First Discoverer Aura.
    rewarded: bool
    reward: RewardOut | None = None


# ── Moderation ─────────────────────────────────────────────────────────────────

class ModerationDecision(BaseModel):
    action: AccountStatusName
    reason: str = Field(min_length=8, max_length=500)


class AuraEligibilityDecision(BaseModel):
    eligible: bool
    reason: str = Field(min_length=8, max_length=500)


class AutoModerationAction(BaseModel):
    penalty_id: str
    user_id: str
    from_status: AccountStatusName
    to_status: AccountStatusName
    reporters: int
    audience: int
    ratio: float
    policy_version: str
    created_at: str


class ModerationSweepResult(BaseModel):
    enabled: bool
    checked: int
    failed: int
    applied: list[AutoModerationAction]


# ── Emergency (SOS) ────────────────────────────────────────────────────────────

class PresenceInput(BaseModel):
    opt_in: bool
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def real_position(self):
        if self.opt_in:
            _real_position(self.latitude, self.longitude)
        return self


class SubscriptionInput(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: dict[str, str]


class SmsPayload(BaseModel):
    """What the SMS gateway forwards. `text` is "SOS <account id> <lat> <lng>"."""
    provider_message_id: str = Field(min_length=1, max_length=120)
    sender: str = Field(pattern=r"^\+[1-9]\d{7,14}$")
    text: str = Field(max_length=200)


class SosAccepted(BaseModel):
    status: Literal["queued", "already_accepted"]
    event_id: str
    delivery_guaranteed: bool = False


class BusinessRegister(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    business_name: str = Field(min_length=2, max_length=120)
    business_category: Literal["Cafe & Food", "Retail", "Fitness", "Services"]
    business_phone: str = Field(min_length=8, max_length=20, pattern=r"^\+?[0-9][0-9 ()-]{6,18}[0-9]$")
    business_address: str = Field(min_length=5, max_length=255)

    @field_validator("business_name", "business_address", mode="before")
    @classmethod
    def one_line(cls, value):
        return _lines(value)


class FlashOfferCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    place_id: str | None = Field(default=None, min_length=1, max_length=40)
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=8, max_length=2200)
    discount_tag: str = Field(min_length=2, max_length=40)
    expires_at: datetime | None = None

    @field_validator("title", "discount_tag", mode="before")
    @classmethod
    def one_line(cls, value):
        return _lines(value)

    @field_validator("description", mode="before")
    @classmethod
    def text_block(cls, value):
        return _block(value)

    @field_validator("expires_at")
    @classmethod
    def utc_expiry(cls, value):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Expiry must include a timezone.")
        return value.astimezone(timezone.utc).replace(tzinfo=None)


class BusinessVerification(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["approve", "revoke"]
    place_id: str | None = Field(default=None, min_length=1, max_length=40)
    reason: str = Field(min_length=8, max_length=500)
