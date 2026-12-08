"""Automatic account penalties: Warning -> Ghost Mode -> Ban.

The signal is the share of the people who saw an author's recent posts that
reported them:

    ratio = people who reported / people who saw the posts

Each person counts once, however many of the author's posts they saw or
reported: five accounts reporting ten posts each are five reporters, not fifty
reports. That stops one account from being counted many times. It does not
stop several accounts: sign-up is anonymous and free, and for an author with a
small audience the minimum sample is small too. With the default thresholds
five day-old accounts are enough for a warning and a shadowban when about
forty-five other people saw the posts, and ten for ban-level evidence. This is
why the automatic ladder stops at ghost mode unless MODERATION_AUTO_MAX_STEP
is set to "banned": a shadowban is timed and ends by itself, a ban does not.

How the ladder works:

- Every step needs its own evidence. Only posts written AFTER the account's
  last status change count, so a warning wipes the slate: the next step is
  about what the author posted after being warned, not the same reports again.
  Older posts that are still up are for moderators to deal with.
- Nothing happens on a small sample (minimum audience, minimum reporters).
- A report or view counts only if its account was old enough when it was made
  and is in good standing now. Brand-new accounts are not evidence in either
  direction.
- active -> warning -> ghost_mode -> (released to warning) -> banned. Hidden
  posts cannot gather reports, so an automatic shadowban is timed. After the
  release, what the author wrote from the start of the shadowban onwards is
  the evidence for the next step: those posts only became visible then.
- A cooldown separates the steps, and admins are told at each one.
- The engine never touches admin accounts, never undoes or overrides a
  moderator's decision, and treats any moderator decision as a fresh start,
  including a decision that confirms the status the account already has.
- Switching enforcement off stops every step up. A shadowban that is already
  running still ends on its date.
- Each step is claimed in the moderation_auto_actions ledger, in the same
  transaction as the status change, under a key that names the transition.
  A repeated or concurrent evaluation loses the claim and changes nothing.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, union
from sqlalchemy.orm import Session, aliased

from ..config import get_settings
from ..ledger import claim
from ..models import ACCOUNT_STATUSES, AuraHistory, FeedExposure, ModerationAction, ModerationAutoAction, Post, Report, User, utcnow

log = logging.getLogger("sheheri.moderation")

POLICY_VERSION = "auto-mod-v2"
LADDER = ACCOUNT_STATUSES  # active, warning, ghost_mode, banned
RANK = {status: index for index, status in enumerate(LADDER)}

USER_NOTICES = {
    "warning": "Community warning: several people reported your recent posts. Please keep it respectful, or your posts may be limited.",
    "banned": "Your account was suspended after repeated community reports.",
}


@dataclass(frozen=True)
class Policy:
    enabled: bool = True
    # Automation stops here. "banned" lets it ban as well; see the note above.
    max_step: str = "ghost_mode"
    window_days: int = 7
    min_views: int = 50
    min_reporters: int = 5
    warn_ratio: float = 0.05
    ghost_ratio: float = 0.10
    ban_ratio: float = 0.20
    cooldown_hours: int = 24
    ghost_days: int = 7
    min_account_age_hours: int = 24

    @classmethod
    def from_settings(cls) -> "Policy":
        settings = get_settings()
        return cls(
            enabled=settings.moderation_auto_enforce,
            max_step=settings.moderation_auto_max_step,
            window_days=settings.moderation_window_days,
            min_views=settings.moderation_min_views,
            min_reporters=settings.moderation_min_reporters,
            warn_ratio=settings.moderation_warn_ratio,
            ghost_ratio=settings.moderation_ghost_ratio,
            ban_ratio=settings.moderation_ban_ratio,
            cooldown_hours=settings.moderation_cooldown_hours,
            ghost_days=settings.moderation_ghost_days,
            min_account_age_hours=settings.moderation_min_account_age_hours,
        )

    def describe(self) -> dict:
        return {"policy_version": POLICY_VERSION, **asdict(self)}


@dataclass(frozen=True)
class Evidence:
    reporters: int   # people who reported at least one of the posts
    audience: int    # people who saw at least one of them (reporters included)
    since: datetime  # only posts written after this moment were looked at

    @property
    def ratio(self) -> float | None:
        return self.reporters / self.audience if self.audience else None


@dataclass(frozen=True)
class Standing:
    """Where the account is since a moderator last decided anything about it."""
    anchor: datetime | None      # moment of the latest status change, if any
    automatic_ghost: bool        # that latest change was the engine's own shadowban
    served_ghost: bool           # the engine has already shadowbanned it once
    evidence_from: datetime | None = None   # posts written after this are the evidence for the next step
    automatic: bool = False      # the latest status change was the engine's, not a moderator's


@dataclass(frozen=True)
class Plan:
    current: str               # where the account is now
    supported: str             # the step the evidence supports, before any cap
    next_step: str | None      # the status this evaluation would move it to
    blocked_by: str | None     # why next_step is not being applied right now
    retry_after: datetime | None
    evidence: Evidence
    anchor: datetime | None


def current_status(user: User) -> str:
    # is_banned is the older flag and decides whether the account is banned.
    # The opposite mismatch (status says banned, flag does not) is a ban that
    # an old admin button lifted: the account works, so it counts as active.
    if user.is_banned:
        return "banned"
    return user.moderation_status if user.moderation_status in ("warning", "ghost_mode") else "active"


# ── evidence ────────────────────────────────────────────────────────────────


def old_enough_when(db: Session, account_created, acted_at, hours: int):
    """The account was at least `hours` old at the moment it reported or viewed."""
    if db.get_bind().dialect.name == "postgresql":
        return account_created <= acted_at - func.make_interval(0, 0, 0, 0, hours)
    return func.julianday(acted_at) - func.julianday(account_created) >= hours / 24.0


def standing_of(db: Session, user_id: str) -> Standing:
    decided = db.scalar(select(func.max(ModerationAction.created_at)).where(ModerationAction.user_id == user_id, ModerationAction.action.in_(LADDER)))
    steps = select(ModerationAutoAction.from_status, ModerationAutoAction.to_status, ModerationAutoAction.created_at).where(ModerationAutoAction.user_id == user_id)
    if decided:
        steps = steps.where(ModerationAutoAction.created_at > decided)
    steps = db.execute(steps.order_by(ModerationAutoAction.created_at)).all()
    if not steps:
        return Standing(decided, False, False, decided)
    latest = steps[-1]
    shadowbans = [step.created_at for step in steps if step.to_status == "ghost_mode"]
    evidence_from = latest.created_at
    if latest.from_status == "ghost_mode" and shadowbans:
        # Just released. Nobody could see, or report, what was written during
        # the shadowban until now, so those posts belong to the next round.
        evidence_from = shadowbans[-1]
    return Standing(latest.created_at, latest.to_status == "ghost_mode", bool(shadowbans), evidence_from, True)


def collect_evidence(db: Session, user_id: str, policy: Policy, now: datetime, anchor: datetime | None = None) -> Evidence:
    since = now - timedelta(days=policy.window_days)
    if anchor and anchor > since:
        since = anchor

    def in_good_standing(person):
        return (person.is_deleted.is_(False), person.is_banned.is_(False), person.moderation_status.in_(("active", "warning")))

    reporter, viewer = aliased(User), aliased(User)
    reporters = (
        select(Report.reporter_id.label("person"))
        .select_from(Report)
        .join(Post, Post.id == Report.target_id)
        .join(reporter, reporter.id == Report.reporter_id)
        .where(
            Report.target_type == "post",
            Post.user_id == user_id,
            Post.created_at > since,
            Report.status != "dismiss",
            Report.reporter_id != user_id,
            *in_good_standing(reporter),
            old_enough_when(db, reporter.created_at, Report.created_at, policy.min_account_age_hours),
        )
    )
    viewers = (
        select(FeedExposure.viewer_id.label("person"))
        .select_from(FeedExposure)
        .join(Post, Post.id == FeedExposure.post_id)
        .join(viewer, viewer.id == FeedExposure.viewer_id)
        .where(
            Post.user_id == user_id,
            Post.created_at > since,
            FeedExposure.viewer_id != user_id,
            *in_good_standing(viewer),
            old_enough_when(db, viewer.created_at, FeedExposure.created_at, policy.min_account_age_hours),
        )
    )
    reported = db.scalar(select(func.count()).select_from(reporters.distinct().subquery())) or 0
    # Someone who reported a post has seen it, whether or not a view was logged.
    audience = db.scalar(select(func.count()).select_from(union(viewers, reporters).subquery())) or 0
    return Evidence(int(reported), int(audience), since)


def supported_status(evidence: Evidence, policy: Policy) -> str:
    """The step this evidence justifies, ignoring where the account is today."""
    if evidence.audience < policy.min_views or evidence.reporters < policy.min_reporters:
        return "active"
    ratio = evidence.reporters / evidence.audience
    for status, threshold in (("banned", policy.ban_ratio), ("ghost_mode", policy.ghost_ratio), ("warning", policy.warn_ratio)):
        if ratio >= threshold:
            return status
    return "active"


def make_plan(db: Session, user: User, policy: Policy, now: datetime) -> Plan:
    """What an evaluation would do for this account right now. Read-only."""
    current = current_status(user)
    standing = standing_of(db, user.id)
    evidence = collect_evidence(db, user.id, policy, now, standing.evidence_from)
    supported = supported_status(evidence, policy)
    step = blocked = retry = None

    if current == "ghost_mode":
        # Hidden posts cannot be reported, so the engine's own shadowban ends by
        # the clock. A shadowban a moderator set is theirs to lift.
        if standing.automatic_ghost:
            step, release = "warning", standing.anchor + timedelta(days=policy.ghost_days)
            if release > now:
                blocked, retry = "ghost_term", release
    elif current in ("active", "warning"):
        if current == "active":
            target = "warning"
        elif standing.served_ghost and supported == "banned":
            target = "banned"
        else:
            target = "ghost_mode"
        if RANK[target] > RANK[policy.max_step]:
            target = policy.max_step  # automation stops here; the rest is an admin's call
        if RANK[current] < RANK[target] <= RANK[supported]:
            step = target
            ready = standing.anchor + timedelta(hours=policy.cooldown_hours) if standing.anchor and current != "active" else None
            if ready and ready > now:
                blocked, retry = "cooldown", ready

    if step and (user.is_admin or user.is_deleted):
        blocked, retry = "protected_account", None
    elif step and not policy.enabled and RANK[step] > RANK[current]:
        # Off means nobody is moved up. A timed shadowban still ends on time:
        # otherwise switching enforcement off would turn it into a permanent one.
        blocked, retry = "auto_enforce_off", None
    return Plan(current, supported, step, blocked, retry, evidence, standing.anchor)


def describe_plan(plan: Plan, policy: Policy) -> dict:
    evidence = plan.evidence
    return {
        "reporters": evidence.reporters,
        "audience": evidence.audience,
        "ratio": round(evidence.ratio, 4) if evidence.ratio is not None else None,
        "since": evidence.since.isoformat(),
        "supported_status": plan.supported,
        "next_step": plan.next_step,
        "blocked_by": plan.blocked_by,
        "retry_after": plan.retry_after.isoformat() if plan.retry_after else None,
        # The evidence supports more than automation is allowed to do.
        "awaiting_admin": RANK[plan.supported] > max(RANK[plan.current], RANK[policy.max_step]),
    }


def serialize_auto_action(action: ModerationAutoAction) -> dict:
    return {
        "penalty_id": action.penalty_id,
        "user_id": action.user_id,
        "from_status": action.from_status,
        "to_status": action.to_status,
        "reporters": action.reporters,
        "audience": action.audience,
        "ratio": action.ratio,
        "policy_version": action.policy_version,
        "created_at": action.created_at.isoformat(),
    }


# ── the one place an account changes status ─────────────────────────────────


def set_account_status(db: Session, user: User, status: str, *, admin_id: str | None, reason: str, automatic: bool = False, notify: bool = True) -> bool:
    """Move an account to active / warning / ghost_mode / banned.

    Keeps the older is_banned flag in step with the status, zeroes Aura on a
    ban, writes the admin audit row and decides whether the account is told.
    The caller holds the row lock. Returns False if nothing had to change.
    """
    if status not in RANK:
        raise ValueError("Unknown account status.")
    banned = status == "banned"
    if user.moderation_status == status and user.is_banned == banned:
        return False
    previous = current_status(user)
    user.moderation_status = status
    user.is_banned = banned
    reason = reason.strip()
    if banned:
        if user.aura:
            db.add(AuraHistory(user_id=user.id, target_id=user.id, target_type="user", change=-user.aura, reason=("Automatic ban: " if automatic else "Moderator ban: ") + reason[:120]))
        user.aura = 0
    if admin_id:
        db.add(ModerationAction(user_id=user.id, admin_id=admin_id, action=status, reason=reason))
    # Ghost mode is a shadowban: going into it, or being let out of it, must
    # not tell the account anything.
    silent = status == "ghost_mode" or (previous == "ghost_mode" and not banned)
    if notify and not silent:
        from .social import create_notification
        summary = USER_NOTICES[status] if automatic else "Account review: " + reason
        create_notification(db, user.id, "warning" if automatic and status == "warning" else "moderation", admin_id, "user", user.id, summary)
    return True


def _notify_admins(db: Session, user: User, plan: Plan, policy: Policy) -> None:
    from .social import create_notification
    # Kept under the 200 characters a notification holds, also for a 40-character alias.
    summary = (
        f"Auto-moderation: {user.anonymous_name}: {plan.current} to {plan.next_step}. "
        f"{plan.evidence.reporters} of {plan.evidence.audience} people who saw their recent posts reported them."
    )
    if RANK[plan.supported] > RANK[policy.max_step]:
        # The reports go further than automation is allowed to: say whose turn it is.
        summary += f" Reports are at {'ban' if plan.supported == 'banned' else 'shadowban'} level: a moderator decides."
    admins = db.scalars(select(User.id).where(User.is_admin.is_(True), User.is_deleted.is_(False), User.is_banned.is_(False))).all()
    for admin_id in admins:
        create_notification(db, admin_id, "moderation_auto", None, "user", user.id, summary)


# ── the engine ──────────────────────────────────────────────────────────────


def evaluate_user(db: Session, user_id: str, *, now: datetime | None = None, policy: Policy | None = None) -> ModerationAutoAction | None:
    """Apply at most one step to one account. The caller owns the transaction."""
    policy = policy or Policy.from_settings()
    now = now or utcnow()
    # One writer per account on PostgreSQL. NO KEY UPDATE does not block the
    # foreign-key checks of other requests that merely mention this account
    # (a vote, a notification), and SKIP LOCKED means a busy row is left for
    # the next sweep instead of making this evaluation queue behind it.
    user = db.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True, skip_locked=True).execution_options(populate_existing=True))
    if not user:
        return None
    if not policy.enabled and current_status(user) != "ghost_mode":
        return None   # switched off: the only thing left to do is end a shadowban on time
    plan = make_plan(db, user, policy, now)
    if not plan.next_step or plan.blocked_by:
        return None
    # The key names this exact transition. Anyone else evaluating the same
    # account from the same starting point builds the same key and loses.
    penalty_id = f"auto:{user.id}:{plan.next_step}:{plan.anchor.isoformat() if plan.anchor else 'start'}"
    claimed = claim(
        db, ModerationAutoAction,
        penalty_id=penalty_id, user_id=user.id, from_status=plan.current, to_status=plan.next_step,
        reporters=plan.evidence.reporters, audience=plan.evidence.audience, ratio=round(plan.evidence.ratio or 0.0, 6),
        policy_version=POLICY_VERSION, created_at=now,
    )
    if not claimed:
        return None
    set_account_status(db, user, plan.next_step, admin_id=None, reason="recent posts were reported by too large a share of the people who saw them", automatic=True)
    if RANK[plan.next_step] > RANK[plan.current]:
        _notify_admins(db, user, plan, policy)
    db.flush()
    return db.get(ModerationAutoAction, penalty_id)


def candidate_user_ids(db: Session, policy: Policy, now: datetime) -> list[str]:
    """Accounts worth a full evaluation. Deliberately a superset: authors whose
    recent posts drew enough different reporters, and everyone in ghost mode
    (a timed shadowban may be due for release). evaluate_user applies the rules."""
    cutoff = now - timedelta(days=policy.window_days)
    reported = (
        select(Post.user_id)
        .select_from(Report)
        .join(Post, Post.id == Report.target_id)
        .where(Report.target_type == "post", Report.created_at > cutoff, Post.created_at > cutoff, Report.status != "dismiss")
        .group_by(Post.user_id)
        .having(func.count(func.distinct(Report.reporter_id)) >= policy.min_reporters)
    )
    ghosted = select(User.id).where(User.moderation_status == "ghost_mode", User.is_banned.is_(False))
    if not policy.enabled:
        return sorted(set(db.scalars(ghosted)))
    return sorted(set(db.scalars(reported)) | set(db.scalars(ghosted)))


def run_sweep(session_factory=None, *, now: datetime | None = None, policy: Policy | None = None) -> dict:
    """Evaluate every candidate, one short transaction per account.

    Report-time evaluation covers new evidence. The sweep covers what only the
    clock can trigger: a cooldown ending, a shadowban running out, or enough
    views finally arriving. With enforcement switched off it still runs, for
    the shadowbans that are due to end and for nothing else.
    """
    if session_factory is None:
        from ..database import SessionLocal as session_factory
    policy = policy or Policy.from_settings()
    result: dict = {"enabled": policy.enabled, "checked": 0, "failed": 0, "applied": []}
    with session_factory() as db:
        candidates = candidate_user_ids(db, policy, now or utcnow())
    for user_id in candidates:
        result["checked"] += 1
        try:
            with session_factory() as db:
                action = evaluate_user(db, user_id, now=now, policy=policy)
                db.commit()
                if action:
                    result["applied"].append(serialize_auto_action(action))
        except Exception:
            result["failed"] += 1
            log.exception("Automatic moderation failed for profile %s; transaction rolled back", user_id)
    return result


def evaluate_user_task(user_id: str, bind=None) -> None:
    """Background-task entry point: own session, own transaction, never raises."""
    try:
        if bind is None:
            from ..database import SessionLocal
            session = SessionLocal()
        else:
            session = Session(bind, expire_on_commit=False, autoflush=False)
        with session as db:
            evaluate_user(db, user_id)
            db.commit()
    except Exception:
        log.exception("Automatic moderation failed for profile %s; transaction rolled back", user_id)
