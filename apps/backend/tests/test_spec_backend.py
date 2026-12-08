"""Spec endpoints, the automatic moderation ladder and the query-count guarantees.

Isolated like the other regressions: never connects to .env's remote database.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import hashlib
import hmac
import itertools
import json
import time
import unittest
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import MagicMock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.services.moderation as moderation_service
from app.config import get_settings
from app.database import Base, get_db
from app.dependencies import issue_token
from app.ledger import claim
from app.models import AuraHistory, AuraReward, FeedExposure, ModerationAction, ModerationAutoAction, Notification, Place, Post, Report, User, utcnow
from app.models_sos import EmergencyEvent, EmergencyPresence, PushOutbox, PushSubscription, SmsBinding
from app.rate_limit import limiter
from app.routers import admin, moderation, places, posts, sos, trending, users
from app.schemas import PlaceInput
from app.services.feed import build_feed, decode_cursor, encode_cursor
from app.services.moderation import Evidence, Policy, collect_evidence, describe_plan, evaluate_user, evaluate_user_task, make_plan, run_sweep, standing_of, supported_status
from app.services.social import create_report, handle_report_action
from app.spatial import distance_m, point_text

# Small sample sizes so a test needs a dozen accounts, not hundreds. The whole
# ladder, ban included; what ships by default stops at ghost mode (see CAPPED).
POLICY = Policy(min_views=10, min_reporters=3, cooldown_hours=24, min_account_age_hours=24, max_step="banned")
CAPPED = Policy(min_views=10, min_reporters=3, cooldown_hours=24, min_account_age_hours=24)


class SpecBackendTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        self.names = itertools.count(1)
        self.author = User(anonymous_name="amber_lane", aura=0)
        self.viewer = User(anonymous_name="paper_plane")
        self.admin = User(anonymous_name="reviewer", is_admin=True)
        self.db.add_all([self.author, self.viewer, self.admin]); self.db.commit()
        app = FastAPI(); app.state.limiter = limiter
        limiter.enabled = False
        for router in (posts.router, places.router, moderation.router, sos.router, users.router, admin.router, trending.router):
            app.include_router(router)
        def dependency():
            with Session(self.engine, expire_on_commit=False, autoflush=False) as session:
                yield session
        app.dependency_overrides[get_db] = dependency
        self.client = TestClient(app)
        self.login(self.viewer)

    def tearDown(self):
        self.client.close(); self.db.close(); self.engine.dispose()

    # ── fixtures ────────────────────────────────────────────────────────────

    def login(self, user):
        self.client.cookies.set("sheheri_session", issue_token(user.id))

    def session(self):
        return Session(self.engine, expire_on_commit=False, autoflush=False)

    def post(self, **values):
        defaults = dict(user_id=self.author.id, title="A local question", content="Anyone know what is happening around here?", place="Campus", category="Campus", latitude=0, longitude=0, location=point_text(0, 0))
        defaults.update(values)
        row = Post(**defaults); self.db.add(row); self.db.commit(); return row

    def place(self, **values):
        defaults = dict(name="Campus Food Court", category="restaurant", aliases=["fc", "foodcourt"], latitude=0, longitude=0, location=point_text(0, 0), creator_id=self.author.id, status="pending")
        defaults.update(values); row = Place(**defaults); self.db.add(row); self.db.commit(); return row

    def people(self, count, age_days=60, **values):
        rows = [User(anonymous_name=f"person_{next(self.names)}", created_at=utcnow() - timedelta(days=age_days), **values) for _ in range(count)]
        self.db.add_all(rows); self.db.commit(); return rows

    def seen_by(self, post, viewers, when=None):
        stamp = {"created_at": when} if when else {}
        self.db.add_all([FeedExposure(post_id=post.id, viewer_id=person.id, **stamp) for person in viewers]); self.db.commit()

    def reported_by(self, post, reporters, when=None, status="open"):
        stamp = {"created_at": when} if when else {}
        self.db.add_all([Report(target_type="post", target_id=post.id, reporter_id=person.id, description="This breaks the community rules", status=status, **stamp) for person in reporters]); self.db.commit()

    def round_of_reports(self, crowd, reporters=3, at=None, author=None):
        """The author writes a post at `at`; `crowd` sees it and the first `reporters` of them report it."""
        stamp = {"created_at": at} if at else {}
        post = self.post(user_id=(author or self.author).id, **stamp)
        when = at + timedelta(minutes=5) if at else None
        self.seen_by(post, crowd, when=when); self.reported_by(post, crowd[:reporters], when=when)
        return post

    def step(self, at, policy=POLICY, user=None):
        action = evaluate_user(self.db, (user or self.author).id, now=at, policy=policy); self.db.commit()
        return action.to_status if action else None

    def count(self, model, *where):
        return self.db.scalar(select(func.count()).select_from(model).where(*where))

    def feed(self, **kwargs):
        args = dict(session=self.db, viewer_id=self.viewer.id, search=None, category=None, place=None, sort="fresh", limit=3, cursor=None, user_lat=None, user_lng=None)
        args.update(kwargs); return build_feed(**args)

    @contextmanager
    def statements(self):
        seen = []
        def record(conn, cursor, statement, parameters, context, executemany):
            seen.append(statement)
        event.listen(self.engine, "before_cursor_execute", record)
        try:
            yield seen
        finally:
            event.remove(self.engine, "before_cursor_execute", record)

    # ── automatic moderation: the evidence ──────────────────────────────────

    def test_small_sample_changes_nothing(self):
        crowd = self.people(12)
        self.round_of_reports(crowd[:9], reporters=3)                          # 9 people saw it: below the minimum of 10
        self.assertIsNone(self.step(utcnow()))
        self.round_of_reports(crowd, reporters=2)                              # 12 saw it now, and 2 more reports from the same 2 people
        evidence = collect_evidence(self.db, self.author.id, POLICY, utcnow())
        self.assertEqual((evidence.reporters, evidence.audience), (3, 12))
        self.reported_by(self.post(), crowd[:1])
        self.db.execute(Report.__table__.delete().where(Report.reporter_id == crowd[2].id)); self.db.commit()
        self.assertIsNone(self.step(utcnow()))                                 # only 2 different reporters: below the minimum of 3
        self.db.refresh(self.author)
        self.assertEqual((self.author.moderation_status, self.count(ModerationAutoAction)), ("active", 0))

    def test_each_person_counts_once_so_a_small_group_cannot_outweigh_the_audience(self):
        # 100 ordinary readers, one post each. Five accounts then view and report all ten posts.
        posts = [self.post() for _ in range(10)]
        for index, reader in enumerate(self.people(100)):
            self.seen_by(posts[index % 10], [reader])
        puppets = self.people(5)
        for post in posts:
            self.seen_by(post, puppets); self.reported_by(post, puppets)
        self.assertEqual(self.count(Report), 50)
        evidence = collect_evidence(self.db, self.author.id, Policy(), utcnow())
        self.assertEqual((evidence.reporters, evidence.audience), (5, 105))   # 5 people, not 50 reports
        self.assertIsNone(self.step(utcnow(), policy=Policy()))                 # 4.8% of the audience: nothing happens
        self.db.refresh(self.author); self.assertEqual(self.author.moderation_status, "active")

    def test_a_reporter_is_part_of_the_audience_even_without_a_logged_view(self):
        post = self.post(); crowd = self.people(60)
        self.seen_by(post, crowd[:50]); self.reported_by(post, crowd[50:55])   # these 5 never logged a view
        evidence = collect_evidence(self.db, self.author.id, POLICY, utcnow())
        self.assertEqual((evidence.reporters, evidence.audience, round(evidence.ratio, 3)), (5, 55, 0.091))

    def test_only_reports_on_posts_are_evidence(self):
        post = self.post(); crowd = self.people(12)
        self.seen_by(post, crowd)
        # Reports on a reply and on the account, carrying the post's own id on purpose:
        # even then they are not reports on the post.
        self.db.add_all([Report(target_type=kind, target_id=post.id, reporter_id=person.id, description="This breaks the community rules")
                         for person, kind in zip(crowd, ["comment", "user"] * 3)])
        self.db.commit()
        evidence = collect_evidence(self.db, self.author.id, POLICY, utcnow())
        self.assertEqual((evidence.reporters, evidence.audience), (0, 12))
        self.assertEqual(run_sweep(self.session, policy=POLICY)["checked"], 0)  # not even a candidate
        self.assertIsNone(self.step(utcnow()))

    def test_only_accounts_in_good_standing_and_old_enough_at_the_time_count(self):
        now = utcnow(); post = self.post(created_at=now - timedelta(days=2)); crowd = self.people(10)
        self.author.created_at = now - timedelta(days=60); self.db.commit()    # old enough, so only "it is the author" excludes them
        self.seen_by(post, crowd)
        new = self.people(3, age_days=0)
        banned = self.people(3, is_banned=True, moderation_status="banned")
        ghosts = self.people(3, moderation_status="ghost_mode")
        deleted = self.people(3, is_deleted=True)
        self.reported_by(post, new + banned + ghosts + deleted + [self.author])
        self.seen_by(post, new + banned + ghosts + deleted + [self.author])
        self.reported_by(post, crowd[:3], status="dismiss")                     # an admin judged these false
        # Two days old today, but only an hour old when it reported and viewed.
        late = self.people(3, age_days=2)
        early = now - timedelta(days=2) + timedelta(hours=1)
        self.reported_by(post, late, when=early); self.seen_by(post, late, when=early)
        evidence = collect_evidence(self.db, self.author.id, POLICY, now)
        self.assertEqual((evidence.reporters, evidence.audience), (0, 10))
        self.assertIsNone(self.step(now))
        self.assertEqual(self.count(Report), 19)                                # every report is still there for a human
        # The same two-day-old accounts reporting another post today do count.
        other = self.post(); self.seen_by(other, late); self.reported_by(other, late)
        evidence = collect_evidence(self.db, self.author.id, POLICY, utcnow())
        self.assertEqual((evidence.reporters, evidence.audience), (3, 13))

    def test_old_posts_are_not_evidence(self):
        now = utcnow(); crowd = self.people(210)
        old = self.post(created_at=now - timedelta(days=8))
        self.seen_by(old, crowd[:200], when=now - timedelta(days=8))
        self.seen_by(old, crowd[200:], when=now - timedelta(hours=2))          # ten fresh views...
        self.reported_by(old, crowd[:3], when=now - timedelta(hours=1))        # ...and three reports today from old viewers
        evidence = collect_evidence(self.db, self.author.id, POLICY, now)
        self.assertEqual((evidence.reporters, evidence.audience), (0, 0))      # the post is outside the window: not 3 of 10
        self.assertIsNone(self.step(now))

    # ── automatic moderation: the ladder ────────────────────────────────────

    def test_first_step_is_a_warning_even_when_the_ratio_supports_a_ban(self):
        self.round_of_reports(self.people(10), reporters=3)                     # 30% of the audience
        now = utcnow()
        action = evaluate_user(self.db, self.author.id, now=now, policy=POLICY); self.db.commit()
        self.assertEqual((action.from_status, action.to_status), ("active", "warning"))
        self.assertEqual((action.reporters, action.audience, action.ratio, action.policy_version), (3, 10, 0.3, "auto-mod-v2"))
        self.assertEqual(action.penalty_id, f"auto:{self.author.id}:warning:start")
        self.db.refresh(self.author)
        self.assertEqual(self.author.moderation_status, "warning"); self.assertFalse(self.author.is_banned)
        self.assertEqual(list(self.db.scalars(select(Notification.kind).where(Notification.user_id == self.author.id))), ["warning"])
        self.assertEqual(self.count(Notification, Notification.user_id == self.admin.id, Notification.kind == "moderation_auto"), 1)

    def test_every_step_needs_new_posts_reported_after_the_last_one(self):
        crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.author.aura = 40; self.db.commit()
        self.round_of_reports(crowd, at=hours(-2))
        self.assertEqual(self.step(hours(0)), "warning")
        self.assertIsNone(self.step(hours(30)))                                 # same reports, cooldown long over: nothing
        self.round_of_reports(crowd, at=hours(31))
        self.assertIsNone(self.step(hours(20)))                                 # (still inside the cooldown at +20 h)
        self.assertEqual(self.step(hours(32)), "ghost_mode")
        self.round_of_reports(crowd, at=hours(33))                              # written while hidden: no step from ghost to ban
        self.assertIsNone(self.step(hours(32 + 6 * 24)))
        self.assertEqual(self.step(hours(32 + 7 * 24 + 1)), "warning")          # the timed shadowban ends
        released = hours(32 + 7 * 24 + 1)
        self.assertIsNone(self.step(released + timedelta(hours=30)))            # nothing new since the release
        self.round_of_reports(crowd, at=released + timedelta(hours=1))
        self.assertIsNone(self.step(released + timedelta(hours=2)))             # cooldown after the release
        self.assertEqual(self.step(released + timedelta(hours=25)), "banned")
        self.assertIsNone(self.step(released + timedelta(days=9)))
        self.db.refresh(self.author)
        self.assertEqual((self.author.is_banned, self.author.moderation_status, self.author.aura), (True, "banned", 0))
        ledger = self.db.execute(select(ModerationAutoAction.from_status, ModerationAutoAction.to_status).order_by(ModerationAutoAction.created_at)).all()
        self.assertEqual([tuple(row) for row in ledger], [("active", "warning"), ("warning", "ghost_mode"), ("ghost_mode", "warning"), ("warning", "banned")])
        history = self.db.scalars(select(AuraHistory).where(AuraHistory.user_id == self.author.id)).all()
        self.assertEqual([(h.change, h.reason[:14]) for h in history], [(-40, "Automatic ban:")])
        # Told about the warning and the ban. Never about the shadowban or its end.
        self.assertEqual(list(self.db.scalars(select(Notification.kind).where(Notification.user_id == self.author.id).order_by(text("rowid")))), ["warning", "moderation"])
        self.assertEqual(self.count(Notification, Notification.user_id == self.admin.id, Notification.kind == "moderation_auto"), 3)

    def test_a_ban_needs_a_served_shadowban_and_ban_level_evidence(self):
        crowd = self.people(50); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, reporters=3, at=hours(-1))                 # 6%: a warning and no more
        self.assertEqual(self.step(hours(0)), "warning")
        self.round_of_reports(crowd, reporters=3, at=hours(1))
        self.assertIsNone(self.step(hours(30)))                                 # 6% again does not reach ghost mode
        self.round_of_reports(crowd, reporters=20, at=hours(31))                # 40% on a newer post
        self.assertEqual(self.step(hours(32)), "ghost_mode")                    # ban-level evidence, but ghost comes first
        released = hours(32 + 7 * 24 + 1)
        self.assertEqual(self.step(released), "warning")
        self.round_of_reports(crowd, reporters=6, at=released + timedelta(hours=1))   # 12%: ghost-level, not ban-level
        self.assertEqual(self.step(released + timedelta(hours=25)), "ghost_mode")     # shadowbanned again, not banned
        self.db.refresh(self.author); self.assertFalse(self.author.is_banned)

    def test_max_step_leaves_the_ban_to_an_admin(self):
        capped = Policy(min_views=10, min_reporters=3, max_step="ghost_mode")
        crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0), capped), "warning")
        self.round_of_reports(crowd, at=hours(1)); self.assertEqual(self.step(hours(25), capped), "ghost_mode")
        released = hours(25 + 7 * 24 + 1); self.assertEqual(self.step(released, capped), "warning")
        self.round_of_reports(crowd, at=released + timedelta(hours=1))
        plan = make_plan(self.db, self.author, capped, released + timedelta(hours=25))
        self.assertEqual((plan.supported, plan.next_step), ("banned", "ghost_mode"))
        self.assertTrue(describe_plan(plan, capped)["awaiting_admin"])
        self.assertEqual(self.step(released + timedelta(hours=25), capped), "ghost_mode")
        self.db.refresh(self.author); self.assertFalse(self.author.is_banned)
        warn_only = Policy(min_views=10, min_reporters=3, max_step="warning")
        other = self.people(1)[0]
        self.round_of_reports(crowd, author=other); self.assertEqual(self.step(utcnow(), warn_only, other), "warning")
        self.round_of_reports(crowd, author=other, at=utcnow() + timedelta(hours=1))
        self.assertIsNone(self.step(utcnow() + timedelta(hours=30), warn_only, other))

    def test_enforcement_off_only_reports_what_it_would_do(self):
        self.round_of_reports(self.people(10))
        off = Policy(enabled=False, min_views=10, min_reporters=3)
        self.assertIsNone(self.step(utcnow(), off))
        plan = make_plan(self.db, self.author, off, utcnow())
        self.assertEqual((plan.next_step, plan.blocked_by), ("warning", "auto_enforce_off"))
        self.assertEqual(run_sweep(self.session, policy=off), {"enabled": False, "checked": 0, "failed": 0, "applied": []})
        self.db.refresh(self.author); self.assertEqual(self.author.moderation_status, "active")
        # A shadowban the engine set while it was on still ends on its date. Switching
        # enforcement off must not turn a seven-day shadowban into a permanent one.
        other = self.people(1)[0]; crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, author=other, at=hours(-1)); self.assertEqual(self.step(hours(0), user=other), "warning")
        self.round_of_reports(crowd, author=other, at=hours(1)); self.assertEqual(self.step(hours(25), user=other), "ghost_mode")
        early = run_sweep(self.session, now=hours(26), policy=off)
        self.assertEqual((early["checked"], early["applied"]), (1, []))
        done = run_sweep(self.session, now=hours(25 + 7 * 24), policy=off)
        self.assertEqual([(a["user_id"], a["from_status"], a["to_status"]) for a in done["applied"]], [(other.id, "ghost_mode", "warning")])
        self.round_of_reports(crowd, author=other, at=hours(26 + 7 * 24))
        self.assertIsNone(self.step(hours(60 + 7 * 24), off, other))           # and still nothing moves up
        self.db.refresh(other); self.assertEqual(other.moderation_status, "warning")

    def test_the_same_step_cannot_be_recorded_twice(self):
        self.round_of_reports(self.people(10))
        now = utcnow()
        first = make_plan(self.db, self.author, POLICY, now)                    # two workers read the same starting point...
        self.assertEqual(self.step(now), "warning")
        self.assertIsNone(self.step(now))
        # ...and the slower one builds the very key the faster one already holds.
        key = f"auto:{self.author.id}:{first.next_step}:start"
        self.assertEqual(self.db.scalar(select(ModerationAutoAction.penalty_id)), key)
        values = dict(penalty_id=key, user_id=self.author.id, from_status="active", to_status="warning", reporters=3, audience=10, ratio=0.3, policy_version="test", created_at=now)
        self.assertFalse(claim(self.db, ModerationAutoAction, **values))
        # A worker that loses the claim leaves the account exactly as it found it.
        self.round_of_reports(self.people(10), at=now + timedelta(hours=1))
        with patch.object(moderation_service, "claim", return_value=False):
            self.assertIsNone(evaluate_user(self.db, self.author.id, now=now + timedelta(hours=30), policy=POLICY))
        self.assertEqual(self.author.moderation_status, "warning")
        self.assertEqual((self.count(ModerationAutoAction), self.count(Notification, Notification.kind == "moderation_auto")), (1, 1))
        self.db.rollback()

    def decide(self, action, user=None, reason="Reviewed by a moderator"):
        self.login(self.admin)
        return self.client.post(f"/api/admin/users/{(user or self.author).id}/moderation", json={"action": action, "reason": reason}).json()

    def test_any_moderator_decision_is_a_fresh_start(self):
        # Everything happens in the last three days, so the seven-day window is not what protects anybody here.
        crowd = self.people(10); start = utcnow() - timedelta(days=3); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0)), "warning")
        self.round_of_reports(crowd, at=hours(1)); self.assertEqual(self.step(hours(25)), "ghost_mode")
        self.round_of_reports(crowd, at=hours(26))
        # A moderator lowers the penalty. The engine must not put it back on the same evidence...
        self.assertEqual(self.decide("warning"), {"status": "warning", "changed": True})
        for later in (timedelta(hours=1), timedelta(days=1), timedelta(days=2), timedelta(days=9)):
            self.assertIsNone(self.step(utcnow() + later))
        self.assertEqual(collect_evidence(self.db, self.author.id, POLICY, utcnow() + timedelta(days=1), standing_of(self.db, self.author.id).evidence_from).reporters, 0)
        # ...and a shadowban a moderator sets is theirs to lift, not the clock's.
        self.decide("ghost_mode")
        self.assertIsNone(self.step(utcnow() + timedelta(days=30)))
        self.db.refresh(self.author); self.assertEqual(self.author.moderation_status, "ghost_mode")

    def test_a_shadowban_a_moderator_set_is_never_turned_into_a_ban(self):
        crowd = self.people(10)
        self.decide("ghost_mode", reason="Shadowbanned by hand while the reports are read")
        self.db.refresh(self.author)
        # Ban-level reports on what was written after that decision. Still nobody but a moderator moves this account.
        later = utcnow() + timedelta(hours=1)
        self.round_of_reports(crowd, at=later)
        for days in (1, 2, 5):
            plan = make_plan(self.db, self.author, POLICY, later + timedelta(days=days))
            self.assertEqual((plan.current, plan.supported, plan.next_step), ("ghost_mode", "banned", None))
            self.assertIsNone(self.step(later + timedelta(days=days)))
        self.db.refresh(self.author); self.assertEqual((self.author.moderation_status, self.author.is_banned), ("ghost_mode", False))

    def test_a_restore_by_a_moderator_wipes_the_earlier_automatic_steps(self):
        crowd = self.people(10); start = utcnow() - timedelta(days=3); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0)), "warning")
        self.round_of_reports(crowd, at=hours(1)); self.assertEqual(self.step(hours(25)), "ghost_mode")
        self.assertEqual(self.decide("active", reason="Appeal accepted after review"), {"status": "active", "changed": True})   # the only moderator decision
        standing = standing_of(self.db, self.author.id)
        self.assertEqual((standing.automatic, standing.automatic_ghost, standing.served_ghost), (False, False, False))
        # New trouble starts at a warning again, and the next step is a shadowban, not the ban
        # that a shadowban served before the restore would have allowed.
        later = utcnow() + timedelta(hours=1)
        self.round_of_reports(crowd, at=later)
        self.assertEqual(self.step(later + timedelta(minutes=10)), "warning")   # at once: no cooldown before a first warning
        self.round_of_reports(crowd, at=later + timedelta(hours=2))
        self.assertEqual(self.step(later + timedelta(hours=26)), "ghost_mode")

    def test_a_moderator_confirming_an_automatic_shadowban_makes_it_theirs(self):
        crowd = self.people(10); start = utcnow() - timedelta(days=3); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0)), "warning")
        self.round_of_reports(crowd, at=hours(1)); self.assertEqual(self.step(hours(25)), "ghost_mode")
        self.login(self.admin)
        with patch.object(Policy, "from_settings", classmethod(lambda cls: POLICY)):
            listed = {row["user_id"]: row for row in self.client.get("/api/admin/moderation").json()["restricted"]}
        self.assertEqual(listed[self.author.id], {"user_id": self.author.id, "alias": "amber_lane", "status": "ghost_mode", "set_by": "automatic",
                                                 "since": hours(25).isoformat(), "ends_at": (hours(25) + timedelta(days=7)).isoformat()})
        # The moderator agrees with it. Nothing changes for the account, but it is a decision and is recorded as one.
        self.assertEqual(self.decide("ghost_mode", reason="Confirmed after reading the posts"), {"status": "ghost_mode", "changed": False})
        self.assertEqual([(a.action, a.reason, a.admin_id) for a in self.db.scalars(select(ModerationAction)).all()], [("ghost_mode", "Confirmed after reading the posts", self.admin.id)])
        self.assertEqual(self.count(Notification, Notification.user_id == self.author.id, Notification.kind == "moderation"), 0)   # still silent
        for days in (7, 8, 30):
            self.assertIsNone(self.step(utcnow() + timedelta(days=days)))       # no longer on the clock
        self.db.refresh(self.author); self.assertEqual(self.author.moderation_status, "ghost_mode")
        with patch.object(Policy, "from_settings", classmethod(lambda cls: POLICY)):
            listed = {row["user_id"]: row for row in self.client.get("/api/admin/moderation").json()["restricted"]}
        self.assertEqual((listed[self.author.id]["set_by"], listed[self.author.id]["ends_at"]), ("moderator", None))

    def test_the_shipped_default_leaves_bans_to_a_moderator(self):
        from app.config import Settings
        # The default in the code itself, whatever a local .env sets.
        self.assertEqual((Policy().max_step, Settings.model_fields["moderation_auto_max_step"].default), ("ghost_mode", "ghost_mode"))
        crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0), CAPPED), "warning")
        self.round_of_reports(crowd, at=hours(1)); self.assertEqual(self.step(hours(25), CAPPED), "ghost_mode")
        released = hours(25 + 7 * 24); self.assertEqual(self.step(released, CAPPED), "warning")
        self.round_of_reports(crowd, at=released + timedelta(hours=1))         # 30 % again: ban-level, after a served shadowban
        self.assertEqual(self.step(released + timedelta(hours=25), CAPPED), "ghost_mode")   # shadowbanned again, timed again
        self.db.refresh(self.author); self.assertEqual((self.author.is_banned, self.author.moderation_status), (False, "ghost_mode"))
        notices = list(self.db.scalars(select(Notification.summary).where(Notification.user_id == self.admin.id, Notification.kind == "moderation_auto").order_by(text("rowid"))))
        self.assertEqual(len(notices), 3)
        for notice in notices:                                                  # each time the admins are told whose turn it is
            self.assertTrue(notice.endswith("Reports are at ban level: a moderator decides."), notice)
        self.assertTrue(notices[-1].startswith("Auto-moderation: amber_lane: warning to ghost_mode. 3 of 10 people"), notices[-1])
        # With bans switched on there is nothing left to a moderator, and the notice does not say so.
        other = self.people(1)[0]
        self.round_of_reports(crowd, author=other); self.assertEqual(self.step(utcnow(), POLICY, other), "warning")
        last = self.db.scalar(select(Notification.summary).where(Notification.user_id == self.admin.id, Notification.target_id == other.id))
        self.assertNotIn("a moderator decides", last)
        # The longest alias and five-digit counts still fit the notification column.
        longest = User(anonymous_name="x" * 40); self.db.add(longest); self.db.commit()
        plan = moderation_service.Plan("warning", "banned", "ghost_mode", None, None, Evidence(99999, 99999, utcnow()), None)
        moderation_service._notify_admins(self.db, longest, plan, CAPPED); self.db.commit()
        full = self.db.scalar(select(Notification.summary).where(Notification.target_id == longest.id))
        self.assertTrue(len(full) <= 200 and full.endswith("a moderator decides."), full)

    def test_thresholds_are_reached_not_exceeded_and_the_minimum_sample_is_exact(self):
        policy = Policy(min_views=100, min_reporters=5)
        level = lambda reporters, audience, rules=policy: supported_status(Evidence(reporters, audience, utcnow()), rules)
        self.assertEqual([level(5, 100), level(10, 100), level(20, 100)], ["warning", "ghost_mode", "banned"])       # exactly 5 %, 10 %, 20 %
        self.assertEqual([level(49, 1000), level(99, 1000), level(199, 1000)], ["active", "warning", "ghost_mode"])   # a tenth of a point short
        self.assertEqual(level(50, 99), "active")                               # one reader short of the minimum, however many reported
        small = Policy(min_views=10, min_reporters=5)
        self.assertEqual([level(4, 10, small), level(5, 10, small)], ["active", "banned"])   # one reporter short, then exactly enough

    def test_the_cooldown_and_the_shadowban_end_exactly_on_time(self):
        crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0)), "warning")
        self.round_of_reports(crowd, at=hours(1))
        a_second_early = hours(24) - timedelta(seconds=1)
        plan = make_plan(self.db, self.author, POLICY, a_second_early)
        self.assertEqual((plan.next_step, plan.blocked_by, plan.retry_after), ("ghost_mode", "cooldown", hours(24)))
        self.assertIsNone(self.step(a_second_early))
        self.assertEqual(self.step(hours(24)), "ghost_mode")                    # on ban-level evidence, and still only a shadowban
        # In ghost mode the engine has exactly one move, the release, and not before its time.
        for hour in (25, 100, 24 + 7 * 24 - 1):
            plan = make_plan(self.db, self.author, POLICY, hours(hour))
            self.assertEqual((plan.next_step, plan.blocked_by, plan.retry_after), ("warning", "ghost_term", hours(24 + 7 * 24)), hour)
            self.assertIsNone(self.step(hours(hour)))
        self.assertEqual(self.step(hours(24 + 7 * 24)), "warning")

    def test_after_a_release_what_was_written_during_the_shadowban_is_the_new_evidence(self):
        wide = Policy(min_views=10, min_reporters=3, max_step="banned", window_days=30)   # so that the window is not what decides here
        crowd = self.people(10); start = utcnow() - timedelta(days=20); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0), wide), "warning")
        earlier = self.round_of_reports(crowd, at=hours(1))
        shadowbanned = hours(25); self.assertEqual(self.step(shadowbanned, wide), "ghost_mode")
        released = shadowbanned + timedelta(days=7)
        during = self.post(created_at=released - timedelta(days=1))             # written while hidden: nobody could see or report it yet
        self.assertEqual(self.step(released, wide), "warning")
        # It is public now. People see it and report it; two more also report the post from before the shadowban.
        after = released + timedelta(hours=1)
        self.seen_by(during, crowd, when=after); self.reported_by(during, crowd[:3], when=after)
        self.reported_by(earlier, crowd[3:5], when=after)
        plan = make_plan(self.db, self.author, wide, released + timedelta(hours=25))
        self.assertEqual((plan.evidence.since, plan.evidence.reporters, plan.evidence.audience), (shadowbanned, 3, 10))   # the earlier post already led to that shadowban
        self.assertEqual(plan.anchor, released)                                 # the cooldown and the ledger key still run from the release
        self.assertIsNone(self.step(released + timedelta(hours=23), wide))
        action = evaluate_user(self.db, self.author.id, now=released + timedelta(hours=25), policy=wide); self.db.commit()
        self.assertEqual((action.to_status, action.penalty_id), ("banned", f"auto:{self.author.id}:banned:{released.isoformat()}"))

    def test_the_window_still_applies_after_a_step(self):
        crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0)), "warning")
        self.round_of_reports(crowd, at=hours(1))                               # written after the warning ...
        eight_days_on = hours(1 + 8 * 24)                                       # ... and eight days before this evaluation
        evidence = collect_evidence(self.db, self.author.id, POLICY, eight_days_on, hours(0))
        self.assertEqual((evidence.reporters, evidence.audience, evidence.since), (0, 0, eight_days_on - timedelta(days=7)))
        self.assertIsNone(self.step(eight_days_on))

    def test_a_warning_does_not_expire_by_itself(self):
        crowd = self.people(10, age_days=120); start = utcnow() - timedelta(days=60); days = lambda d: start + timedelta(days=d)
        self.round_of_reports(crowd, at=days(0)); self.assertEqual(self.step(days(0) + timedelta(hours=1)), "warning")
        # Forty quiet days later the account is still on its warning: new trouble is the next step up, not a first warning again.
        self.assertIsNone(self.step(days(40)))
        self.round_of_reports(crowd, at=days(40))
        self.assertEqual(self.step(days(40) + timedelta(hours=1)), "ghost_mode")

    def test_warned_accounts_still_count_as_readers_and_reporters(self):
        post = self.post(); warned = self.people(10, moderation_status="warning")
        self.seen_by(post, warned); self.reported_by(post, warned[:3])
        evidence = collect_evidence(self.db, self.author.id, POLICY, utcnow())
        self.assertEqual((evidence.reporters, evidence.audience), (3, 10))

    def test_an_aura_hold_is_not_a_moderation_decision(self):
        crowd = self.people(10); start = utcnow() - timedelta(days=3); hours = lambda h: start + timedelta(hours=h)
        self.round_of_reports(crowd, at=hours(-1)); self.assertEqual(self.step(hours(0)), "warning")
        self.login(self.admin)
        held = self.client.post(f"/api/admin/aura/users/{self.author.id}/eligibility", json={"eligible": False, "reason": "Suspected coordinated voting"})
        self.assertTrue(held.json()["changed"])
        standing = standing_of(self.db, self.author.id)
        self.assertEqual((standing.anchor, standing.automatic), (hours(0), True))   # still the engine's warning: no fresh start
        self.round_of_reports(crowd, at=hours(1)); self.assertEqual(self.step(hours(25)), "ghost_mode")

    def test_deleted_accounts_are_left_alone_and_the_report_time_check_never_raises(self):
        self.round_of_reports(self.people(10))
        self.author.is_deleted = True; self.db.commit()
        self.assertEqual(make_plan(self.db, self.author, POLICY, utcnow()).blocked_by, "protected_account")
        self.assertIsNone(self.step(utcnow()))
        with patch.object(moderation_service, "evaluate_user", side_effect=RuntimeError("simulated failure")), self.assertLogs("sheheri.moderation", level="ERROR"):
            self.assertIsNone(evaluate_user_task(self.author.id, self.engine))

    def test_admin_accounts_are_never_moderated_automatically(self):
        self.round_of_reports(self.people(10), author=self.admin)
        self.assertIsNone(self.step(utcnow(), user=self.admin))
        self.assertEqual(make_plan(self.db, self.admin, POLICY, utcnow()).blocked_by, "protected_account")
        self.assertIsNone(evaluate_user(self.db, "usr_missing", policy=POLICY))

    def test_admin_accounts_cannot_be_moderated_through_any_endpoint(self):
        colleague = self.people(1, is_admin=True)[0]
        refused = self.decide("banned", user=colleague, reason="Trying it on a colleague")
        self.assertEqual(refused, {"detail": "Admin accounts require owner review."})
        post = self.post(user_id=colleague.id)
        create_report(self.db, self.viewer.id, "post", post.id, "Moderator review requested")
        report = self.db.scalar(select(Report))
        with self.assertRaises(HTTPException) as stopped:
            handle_report_action(self.db, self.admin.id, report.id, "ban_user", "Trying it through a report")
        self.assertEqual(stopped.exception.status_code, 409); self.db.rollback()
        self.db.refresh(colleague)
        self.assertEqual((colleague.is_banned, colleague.moderation_status, self.count(ModerationAction)), (False, "active", 0))
        with self.assertRaises(ValueError):
            moderation_service.set_account_status(self.db, self.author, "shadow", admin_id=self.admin.id, reason="not a status")

    def test_a_ban_lifted_by_the_old_button_is_treated_as_active(self):
        self.author.moderation_status = "banned"; self.db.commit()             # flag says not banned, status says banned
        self.assertEqual(moderation_service.current_status(self.author), "active")
        self.round_of_reports(self.people(10))
        self.assertEqual(self.step(utcnow()), "warning")
        self.db.refresh(self.author)
        self.assertEqual((self.author.is_banned, self.author.moderation_status), (False, "warning"))

    def test_a_new_report_triggers_the_check_in_the_background(self):
        post = self.post(); crowd = self.people(4)
        quick = Policy(min_views=4, min_reporters=2)
        with patch.object(Policy, "from_settings", classmethod(lambda cls: quick)):
            for person in crowd:
                self.login(person)
                self.assertTrue(self.client.post(f"/api/posts/{post.id}/view").json()["recorded"])
            for index, person in enumerate(crowd[:2]):
                self.login(person)
                response = self.client.post("/api/reports", json={"target_type": "post", "target_id": post.id, "description": "This breaks the community rules"})
                self.assertEqual(response.json(), {"status": "submitted"})  # the reporter learns nothing about the outcome
                self.db.refresh(self.author)
                self.assertEqual(self.author.moderation_status, ("active", "warning")[index])
            # A repeat of the same report is not new evidence.
            self.assertEqual(self.client.post("/api/reports", json={"target_type": "post", "target_id": post.id, "description": "This breaks the community rules"}).json(), {"status": "already_submitted"})
        self.assertEqual(self.count(ModerationAutoAction), 1)

    def test_a_view_is_stored_once_per_person_and_never_for_the_author(self):
        post = self.post(); reader = self.people(1)[0]
        view = lambda: self.client.post(f"/api/posts/{post.id}/view").json()["recorded"]
        self.login(self.author)
        self.assertFalse(view())                                    # looking at one's own post is not an audience
        self.login(reader)
        self.assertEqual((view(), view()), (True, False))
        self.assertEqual(self.db.scalars(select(FeedExposure.viewer_id)).all(), [reader.id])
        # A post the reader cannot open cannot be "seen" either: its author is shadowbanned, or it was deleted.
        shadowbanned = self.people(1, moderation_status="ghost_mode")[0]
        for unseen in (self.post(user_id=shadowbanned.id), self.post(is_deleted=True)):
            self.assertEqual(self.client.post(f"/api/posts/{unseen.id}/view").status_code, 404)
        self.assertEqual(self.count(FeedExposure), 1)

    def test_sweep_applies_clock_driven_steps_and_isolates_a_failure(self):
        other = self.people(1)[0]; crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        for author in (self.author, other):
            self.round_of_reports(crowd, author=author, at=hours(-1))
        first = run_sweep(self.session, now=hours(0), policy=POLICY)
        self.assertEqual((first["checked"], first["failed"], [a["to_status"] for a in first["applied"]]), (2, 0, ["warning", "warning"]))
        for author in (self.author, other):
            self.round_of_reports(crowd, author=author, at=hours(1))
        self.assertEqual(run_sweep(self.session, now=hours(2), policy=POLICY)["applied"], [])   # cooldown
        original = moderation_service.evaluate_user
        def flaky(db, user_id, **kwargs):
            if user_id == other.id:
                raise RuntimeError("simulated failure")
            return original(db, user_id, **kwargs)
        with patch.object(moderation_service, "evaluate_user", flaky), self.assertLogs("sheheri.moderation", level="ERROR"):
            second = run_sweep(self.session, now=hours(25), policy=POLICY)
        self.assertEqual((second["failed"], [(a["user_id"], a["to_status"]) for a in second["applied"]]), (1, [(self.author.id, "ghost_mode")]))
        third = run_sweep(self.session, now=hours(26), policy=POLICY)          # the failed profile is simply retried
        self.assertEqual([(a["user_id"], a["to_status"]) for a in third["applied"]], [(other.id, "ghost_mode")])
        # Nobody reports a hidden author, so the sweep is what ends a shadowban on time.
        done = run_sweep(self.session, now=hours(26 + 7 * 24 + 1), policy=POLICY)
        self.assertEqual(sorted((a["from_status"], a["to_status"]) for a in done["applied"]), [("ghost_mode", "warning")] * 2)

    def test_the_moderation_worker_reports_failures_and_keeps_watching(self):
        import app.moderation_worker as sweeper
        cleanups = []

        def run(result, *argv):
            with patch.object(sweeper, "run_sweep", side_effect=result if isinstance(result, list) else [result]) as sweep, \
                    patch.object(sweeper, "run_housekeeping", return_value={}) as housekeeping, \
                    patch.object(sweeper.logging, "basicConfig"), patch.object(sweeper.time, "sleep", side_effect=[None, None, KeyboardInterrupt]), patch("sys.argv", ["moderation_worker", *argv]):
                try:
                    sweeper.main()
                except SystemExit as stopped:
                    return stopped.code, sweep.call_count
                except KeyboardInterrupt:
                    return "still watching", sweep.call_count
                finally:
                    cleanups.append(housekeeping.call_count)
        clean, failed = {"enabled": True, "checked": 2, "failed": 0, "applied": []}, {"enabled": True, "checked": 2, "failed": 1, "applied": []}
        with self.assertLogs("sheheri.moderation", level="INFO"):
            self.assertEqual((run(clean), run(failed)), ((0, 1), (1, 1)))      # one sweep: the exit code says whether anything failed
        with self.assertRaises(RuntimeError):                                  # one sweep that cannot run at all fails loudly
            run([RuntimeError("the database is not reachable")])
        with self.assertLogs("sheheri.moderation", level="ERROR") as logs:     # --watch: logged, and the next sweep still happens
            self.assertEqual(run([RuntimeError("the database is not reachable"), clean, clean], "--watch"), ("still watching", 3))
        self.assertIn("could not run", logs.output[0])
        # Round 4: every sweep also erases what has run out (receipts, deleted
        # accounts' records, retention), also after a sweep that failed.
        self.assertEqual(cleanups, [1, 1, 0, 3])

    def test_admin_sees_the_policy_the_plan_and_can_run_the_ladder_now(self):
        self.round_of_reports(self.people(10))
        self.assertEqual(self.client.get("/api/admin/moderation").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/moderation/run").status_code, 403)
        self.login(self.admin)
        with patch.object(Policy, "from_settings", classmethod(lambda cls: POLICY)):
            page = self.client.get("/api/admin/moderation").json()
            self.assertEqual((page["policy"]["policy_version"], page["policy"]["max_step"], page["policy"]["ghost_days"], page["minimum_views"]), ("auto-mod-v2", "banned", 7, 10))
            candidate = page["candidates"][0]
            self.assertEqual((candidate["status"], candidate["suggested_tier"], candidate["auto"]["reporters"], candidate["auto"]["audience"]), ("active", 3, 3, 10))
            self.assertEqual((candidate["auto"]["supported_status"], candidate["auto"]["next_step"], candidate["auto"]["blocked_by"]), ("banned", "warning", None))
            run = self.client.post("/api/admin/moderation/run")
            self.assertEqual(run.status_code, 200, run.text)
            self.assertEqual([(a["user_id"], a["to_status"]) for a in run.json()["applied"]], [(self.author.id, "warning")])
            page = self.client.get("/api/admin/moderation").json()
            self.assertEqual((page["candidates"][0]["status"], page["candidates"][0]["auto"]["next_step"]), ("warning", None))   # needs new posts now
            self.assertEqual(page["recent_auto_actions"][0]["penalty_id"], f"auto:{self.author.id}:warning:start")
            self.assertEqual([(row["user_id"], row["status"], row["set_by"], row["ends_at"]) for row in page["restricted"]], [(self.author.id, "warning", "automatic", None)])

    def test_startup_refuses_a_postgres_database_without_postgis_and_says_what_to_run(self):
        import app.database as database
        class Connection:
            def __enter__(self): return self
            def __exit__(self, *problem): return False
            def execute(self, statement, *parameters):
                return MagicMock(scalars=lambda: ["plpgsql", "pg_trgm"])   # what pg_extension lists on a database nobody prepared
        class WithoutPostgis:
            dialect = MagicMock()
            def connect(self): return Connection()
        WithoutPostgis.dialect.name = "postgresql"
        with patch.object(database, "engine", WithoutPostgis()), patch.object(database.Base.metadata, "create_all") as create_all:
            with self.assertRaises(RuntimeError) as refused:
                database.init_db()
        self.assertIn("does not have PostGIS installed", str(refused.exception))
        self.assertIn("python -m app.migrate --apply", str(refused.exception))
        create_all.assert_not_called()                                         # stopped before the first geography column would fail

    def test_the_api_process_runs_the_sweep_on_a_timer_also_with_enforcement_off(self):
        import asyncio
        import app.main as api
        started = []
        async def sweeper(seconds):
            started.append(seconds)
            await asyncio.Event().wait()                                        # like the real one, it runs until it is cancelled
        async def boot(minutes, enforce):
            with patch.object(api.settings, "moderation_sweep_minutes", minutes), patch.object(api.settings, "moderation_auto_enforce", enforce), \
                    patch.object(api.settings, "auto_seed_demo", False), patch.object(api, "init_db"), patch.object(api, "moderation_sweeper", sweeper):
                async with api.lifespan(api.app):
                    await asyncio.sleep(0)                                      # give the task its first turn
        for minutes, enforce in ((15, True), (15, False), (0, True)):
            asyncio.run(boot(minutes, enforce))
        # Every 15 minutes with enforcement on or off (the sweep is what ends a timed shadowban); never with the interval at 0.
        self.assertEqual(started, [900, 900])

    def test_every_route_of_the_api_releases_its_session_and_bad_input_is_a_422(self):
        # A router added later without the route class would bring the burst
        # deadlock back for its routes; input PostgreSQL cannot store (a NUL
        # character) must stay a 422 and not become a 500 again.
        import app.main as api
        from fastapi.routing import APIRoute
        from sqlalchemy.exc import DataError
        from app.database import ReleaseSessionRoute, refuse_unstorable_input
        def route_classes(routes):
            # FastAPI 0.13x and later keep each included router in app.routes
            # (resolved lazily) instead of copies of its routes; walk into them.
            for route in routes:
                candidates = getattr(route, "effective_candidates", None)
                if callable(candidates):
                    yield from route_classes(candidates())
                    continue
                original = getattr(route, "original_route", route)
                if isinstance(original, APIRoute):
                    yield getattr(route, "path_format", None) or route.path, type(original)
        found = list(route_classes(api.app.routes))
        self.assertGreater(len(found), 60)                                    # the walk sees the routes at all
        plain = [path for path, kind in found if not issubclass(kind, ReleaseSessionRoute)]
        self.assertEqual(plain, [])
        self.assertIs(api.app.exception_handlers[DataError], refuse_unstorable_input)

    def test_policy_settings_are_checked_at_startup(self):
        from app.config import Settings, _check_moderation_policy
        good = dict(session_secret="isolated-sheheri-regression-session-key", _env_file=None)   # the defaults, not a local .env
        _check_moderation_policy(Settings(**good))
        for bad in (dict(moderation_warn_ratio=5, moderation_ghost_ratio=10, moderation_ban_ratio=20), dict(moderation_ghost_ratio=0.01),
                    dict(moderation_auto_max_step="ban"), dict(moderation_ghost_days=0), dict(moderation_min_reporters=0), dict(moderation_cooldown_hours=-1),
                    dict(moderation_warn_ratio=0), dict(moderation_ban_ratio=1.5), dict(moderation_window_days=0), dict(moderation_min_views=0),
                    dict(moderation_min_account_age_hours=-1), dict(moderation_sweep_minutes=-1)):
            with self.assertRaises(RuntimeError, msg=str(bad)):
                _check_moderation_policy(Settings(**good, **bad))

    # ── account status: one audited path, silent shadowban ──────────────────

    def test_ghost_mode_tells_its_owner_nothing(self):
        self.login(self.author)
        def me():
            # server_time (round 4) is the server's clock, the same for everyone: everything else must not change.
            body = self.client.get("/api/users/me").json()
            return set(body), body["viewer"]
        before = me()
        def decide(action, reason):
            self.login(self.admin)
            self.assertEqual(self.client.post(f"/api/admin/users/{self.author.id}/moderation", json={"action": action, "reason": reason}).status_code, 200)
            self.login(self.author)
            return me() == before, self.count(Notification, Notification.user_id == self.author.id)
        self.assertEqual(decide("warning", "Repeated rude replies"), (True, 1))                    # a warning is announced
        self.assertEqual(decide("ghost_mode", "Kept going after the warning"), (True, 1))          # a shadowban is not
        post = self.post()
        self.assertEqual([p["id"] for p in self.client.get("/api/feed").json()["posts"]], [post.id])  # still sees their own post
        self.login(self.viewer); self.assertEqual(self.client.get("/api/feed").json()["posts"], [])  # nobody else does
        self.assertEqual(decide("active", "Appeal accepted after review"), (True, 1))              # nor is being let out
        self.assertEqual(self.count(ModerationAction), 3)                                            # every decision is still audited

    def test_a_shadowbanned_account_sees_itself_as_before_and_nobody_else_sees_it(self):
        for _ in range(3):
            self.post()
        self.author.aura = 500; self.author.moderation_status = "ghost_mode"; self.db.commit()
        def seen():
            feed = len(self.client.get("/api/feed").json()["posts"])
            profile_count = self.client.get(f"/api/users/{self.author.id}").json()["post_count"]
            ranking = {row["id"]: row["post_count"] for row in self.client.get("/api/users/rankings").json()["rankings"]}.get(self.author.id)
            leaderboard = self.author.id in [row["id"] for row in self.client.get("/api/trending").json()["aura_leaderboard"]]
            return feed, profile_count, ranking, leaderboard
        self.login(self.author); self.assertEqual(seen(), (3, 3, 3, True))     # its own posts, its own count, its own place in the rankings
        self.login(self.viewer); self.assertEqual(seen(), (0, 0, None, False))
        self.client.cookies.clear(); self.assertEqual(seen(), (0, 0, None, False))   # logged out as well

    def test_nothing_a_shadowbanned_account_does_notifies_anybody(self):
        post = self.post(); ghost, regular = self.people(1, moderation_status="ghost_mode")[0], self.people(1)[0]
        def react_as(person):
            self.login(person)
            statuses = [self.client.post("/api/votes", json={"target_type": "post", "target_id": post.id, "value": 1}).status_code,
                        self.client.post("/api/bookmarks", json={"post_id": post.id}).status_code,
                        self.client.post(f"/api/posts/{post.id}/comments", json={"content": "A reply to this local question"}).status_code]
            return statuses, self.count(Notification, Notification.user_id == self.author.id)
        self.assertEqual(react_as(ghost), ([200, 200, 200], 0))                # it all works for the account; the author hears nothing
        self.assertEqual(react_as(regular), ([200, 200, 200], 3))              # the same three things from anyone else do notify
        self.assertEqual(self.count(Notification, Notification.user_id == ghost.id), 0)   # and nothing was sent to the account about it

    def test_admin_panel_ban_and_unban_use_the_audited_path(self):
        self.author.aura = 30; self.db.commit(); self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/users/{self.author.id}/ban").json()["banned"], True)
        self.db.refresh(self.author)
        self.assertEqual((self.author.is_banned, self.author.moderation_status, self.author.aura), (True, "banned", 0))
        self.assertEqual(self.client.post(f"/api/admin/users/{self.author.id}/unban").json()["banned"], False)
        self.db.refresh(self.author)
        self.assertEqual((self.author.is_banned, self.author.moderation_status), (False, "active"))
        self.assertEqual(list(self.db.scalars(select(ModerationAction.action).order_by(text("rowid")))), ["banned", "active"])
        self.assertEqual(self.client.post(f"/api/admin/users/{self.admin.id}/ban").status_code, 409)
        self.author.moderation_status = "ghost_mode"; self.db.commit()
        self.client.post(f"/api/admin/users/{self.author.id}/unban")                               # lifts bans only
        self.db.refresh(self.author); self.assertEqual(self.author.moderation_status, "ghost_mode")

    def test_report_actions_use_the_same_audited_path(self):
        post = self.post(); other = self.post()
        for target in (post, other):
            create_report(self.db, self.viewer.id, "post", target.id, "Moderator review requested")
        first, second = self.db.scalars(select(Report).order_by(text("rowid"))).all()
        handle_report_action(self.db, self.admin.id, first.id, "warn", "Please keep it civil")
        self.db.refresh(self.author); self.assertEqual(self.author.moderation_status, "warning")
        self.assertEqual(list(self.db.scalars(select(Notification.summary).where(Notification.user_id == self.author.id))), ["Moderator warning: Please keep it civil"])
        self.author.moderation_status = "ghost_mode"; self.db.commit()
        third = Report(target_type="user", target_id=self.author.id, reporter_id=self.viewer.id, description="Keeps doing it"); self.db.add(third); self.db.commit()
        handle_report_action(self.db, self.admin.id, third.id, "warn", "Please keep it civil")     # must not lift ghost mode
        self.db.refresh(self.author); self.assertEqual(self.author.moderation_status, "ghost_mode")
        self.author.aura = 25; self.db.commit()
        handle_report_action(self.db, self.admin.id, second.id, "ban_user", "Confirmed repeated abuse")
        self.db.refresh(self.author)
        self.assertEqual((self.author.is_banned, self.author.moderation_status, self.author.aura), (True, "banned", 0))
        self.assertEqual(list(self.db.scalars(select(ModerationAction.action).order_by(text("rowid")))), ["warning", "banned"])

    def test_account_status_only_accepts_the_four_states(self):
        self.assertEqual((self.author.alias, self.author.aura_score, self.author.account_status), ("amber_lane", 0, "active"))
        self.assertEqual(self.db.scalar(select(User.id).where(User.account_status == "active", User.alias == "amber_lane")), self.author.id)
        self.author.account_status = "shadow"
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_a_long_reason_still_fits_the_notification(self):
        self.login(self.admin)
        response = self.client.post(f"/api/admin/users/{self.author.id}/moderation", json={"action": "warning", "reason": "x" * 500})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.db.scalar(select(Notification.summary).where(Notification.user_id == self.author.id))), 200)
        self.assertEqual(len(self.db.scalar(select(ModerationAction.reason))), 500)

    # ── /api/places/submit: duplicate prevention + pending "ghost" state ────

    def test_submit_saves_a_pending_place_only_its_contributor_and_admins_see(self):
        payload = dict(name="Shamiyana Chai", category="cafe", latitude=0, longitude=0, aliases=["Shami"])
        response = self.client.post("/api/places/submit", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json(); place_id = body["place"]["id"]
        self.assertEqual((body["created"], body["place"]["status"], body["place"]["aliases"], body["candidates"]), (True, "pending", ["shami"], []))
        self.assertEqual([p["id"] for p in self.client.get("/api/places?lat=0&lng=0").json()["places"]], [place_id])
        self.login(self.author)
        self.assertEqual(self.client.get("/api/places?lat=0&lng=0").json()["places"], [])
        self.assertEqual(self.client.get("/api/places/" + place_id).status_code, 404)
        self.login(self.admin)
        self.assertEqual([p["id"] for p in self.client.get("/api/admin/places").json()["places"]], [place_id])
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/places/submit", json=payload).status_code, 401)
        self.assertEqual(self.client.get("/api/places?lat=0&lng=0").json()["places"], [])

    def test_submit_refuses_a_likely_duplicate_until_it_is_confirmed_distinct(self):
        self.place(status="approved")                                           # Campus Food Court, alias "fc"
        payload = dict(name="FC", category="restaurant", latitude=0, longitude=.0002)
        refused = self.client.post("/api/places/submit", json=payload)
        self.assertEqual(refused.status_code, 409, refused.text)
        candidate = refused.json()["detail"]["candidates"][0]
        self.assertEqual((candidate["name"], candidate["match"]["alias"]), ("Campus Food Court", True))
        self.assertAlmostEqual(candidate["distance_m"], 22.2, delta=.5)
        self.assertEqual(self.count(Place), 1)
        confirmed = self.client.post("/api/places/submit", json={**payload, "confirmed_distinct": True})
        self.assertEqual(confirmed.status_code, 201, confirmed.text)
        self.assertEqual(len(confirmed.json()["candidates"]), 1)
        elsewhere = self.client.post("/api/places/submit", json={**payload, "longitude": .01})   # 1.1 km away: not a duplicate
        self.assertEqual((elsewhere.status_code, elsewhere.json()["candidates"]), (201, []))

    def test_a_double_tap_returns_the_first_submission(self):
        payload = dict(name="Shamiyana Chai", category="cafe", latitude=0, longitude=0)
        first = self.client.post("/api/places/submit", json=payload)
        second = self.client.post("/api/places/submit", json={**payload, "name": "shamiyana chai"})
        legacy = self.client.post("/api/places", json=payload)
        self.assertEqual((first.status_code, second.status_code, legacy.status_code), (201, 200, 200))
        self.assertEqual((first.json()["created"], second.json()["created"]), (True, False))
        self.assertEqual({first.json()["place"]["id"], second.json()["place"]["id"], legacy.json()["place"]["id"]}, {first.json()["place"]["id"]})
        self.assertEqual(self.count(Place), 1)
        # The same name with the pin moved 33 m is a different submission: it goes
        # through the duplicate check, and the contributor's word is respected.
        moved = {**payload, "longitude": .0003, "description": "The second counter, by the gate"}
        refused = self.client.post("/api/places/submit", json=moved)
        self.assertEqual((refused.status_code, refused.json()["detail"]["candidates"][0]["id"]), (409, first.json()["place"]["id"]))
        confirmed = self.client.post("/api/places/submit", json={**moved, "confirmed_distinct": True})
        self.assertEqual((confirmed.status_code, confirmed.json()["created"]), (201, True))
        self.assertEqual(self.client.post("/api/places", json={**payload, "longitude": .0006}).status_code, 201)   # the older route still just suggests
        self.assertEqual(self.client.post("/api/places/submit", json={**payload, "category": "restaurant", "confirmed_distinct": True}).status_code, 201)
        self.assertEqual(self.count(Place), 4)

    def test_only_ones_own_pending_submission_counts_as_a_repeat(self):
        payload = dict(name="Shamiyana Chai", category="cafe", latitude=0, longitude=0)
        mine = self.client.post("/api/places/submit", json=payload).json()["place"]["id"]
        # Somebody else submitting the same thing gets their own submission, and is not shown mine.
        self.login(self.author)
        theirs = self.client.post("/api/places/submit", json=payload)
        self.assertEqual((theirs.status_code, theirs.json()["created"], theirs.json()["candidates"]), (201, True, []))
        self.assertNotEqual(theirs.json()["place"]["id"], mine)
        self.assertEqual(self.client.post("/api/places/check", json=payload).json()["candidates"][0]["id"], theirs.json()["place"]["id"])   # only their own
        # Another name on the same pin is another submission, not a repeat of the first.
        self.login(self.viewer)
        renamed = self.client.post("/api/places/submit", json={**payload, "name": "Gupta Stationery"})
        self.assertEqual((renamed.status_code, renamed.json()["created"]), (201, True))
        self.assertEqual(self.count(Place), 3)
        # Once mine has been reviewed, sending it again is checked like any new submission.
        self.login(self.admin)
        self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": mine}).status_code, 200)
        self.login(self.viewer)
        again = self.client.post("/api/places/submit", json=payload)
        self.assertEqual((again.status_code, again.json()["detail"]["candidates"][0]["id"]), (409, mine))
        # And an approved place is changed through a suggested edit, never directly.
        self.assertEqual(self.client.patch(f"/api/places/{mine}", json={**payload, "name": "Renamed After Approval"}).status_code, 409)
        self.assertEqual(self.db.get(Place, mine).name, "Shamiyana Chai")

    def test_a_review_records_who_decided_and_why(self):
        approved, rejected = self.place(), self.place(name="Second Gate Tea Stall", aliases=[], longitude=.01)
        orphan = self.place(name="Old Banyan Tree", aliases=[], longitude=.02, creator_id=self.people(1, is_deleted=True)[0].id)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/places/{rejected.id}/review", json={"action": "reject"}).status_code, 422)   # no reason given
        self.assertEqual(self.client.post(f"/api/admin/places/{rejected.id}/review", json={"action": "reject", "reason": "Not a public place"}).status_code, 200)
        self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": approved.id, "reason": "Checked on the map"}).json()["rewarded"], True)
        self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": orphan.id}).json()["rewarded"], False)   # its contributor deleted the account
        self.db.expire_all()
        record = lambda place: (self.db.get(Place, place.id).status, self.db.get(Place, place.id).reviewed_by, self.db.get(Place, place.id).review_note)
        self.assertEqual([record(approved), record(rejected), record(orphan)],
                         [("approved", self.admin.id, "Checked on the map"), ("rejected", self.admin.id, "Not a public place"), ("approved", self.admin.id, "")])
        self.assertEqual(self.count(AuraReward), 1)

    def test_approval_shows_an_approved_place_on_the_same_spot_whatever_it_is_called(self):
        self.place(name="Sharma Tea Stall", aliases=[], status="approved", creator_id=self.people(1)[0].id)
        same_spot = self.place(name="शर्मा चाय की दुकान", aliases=[], longitude=.00005)      # 5.6 m away; nothing in the text matches
        next_door = self.place(name="Gupta Stationery", aliases=[], longitude=.0003, creator_id=self.viewer.id)   # 33 m away
        self.login(self.admin)
        blocked = self.client.post("/api/admin/approve_place", json={"place_id": same_spot.id})
        self.assertEqual(blocked.status_code, 409, blocked.text)
        candidates = blocked.json()["detail"]["candidates"]
        self.assertEqual([(c["name"], c["match"]["same_spot"], c["match"]["same_contributor"], c["match"]["alias"]) for c in candidates], [("Sharma Tea Stall", True, False, False)])
        self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": next_door.id}).json()["rewarded"], True)   # 33 m is not the same spot
        confirmed = self.client.post("/api/admin/approve_place", json={"place_id": same_spot.id, "confirmed_distinct": True, "reason": "A second stall on the same corner"})
        self.assertEqual((confirmed.status_code, confirmed.json()["rewarded"]), (200, True))
        # A contributor checking a name is not told about places merely because they are close.
        self.login(self.viewer)
        self.assertEqual(self.client.post("/api/places/check", json=dict(name="Momo Point", category="restaurant", latitude=0, longitude=0)).json()["candidates"], [])

    def test_approval_shows_what_the_same_contributor_already_has_nearby(self):
        first = self.place(name="Sharma Tea Stall", aliases=[], status="approved")
        second = self.place(name="Chai Adda Corner", aliases=[], longitude=.0003)                  # same contributor, 33 m away, unrelated name
        elsewhere = self.place(name="Chai Adda Corner", aliases=[], longitude=.001)                # same contributor, 111 m away
        neighbour = self.place(name="Momo Point", aliases=[], latitude=.0001, longitude=.0003, creator_id=self.viewer.id)   # someone else, 35 m from the first
        self.login(self.admin)
        blocked = self.client.post("/api/admin/approve_place", json={"place_id": second.id})
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertEqual([(c["id"], c["match"]["same_contributor"], c["match"]["same_spot"]) for c in blocked.json()["detail"]["candidates"]], [(first.id, True, False)])
        for place in (elsewhere, neighbour):
            self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": place.id}).status_code, 200, place.name)
        self.assertEqual(self.count(AuraReward), 2)

    def test_a_stored_place_that_no_longer_validates_is_refused_in_words(self):
        stale = self.place(aliases=["x" * 240])                                # stored when aliases were not length-checked after folding
        self.login(self.admin)
        refused = self.client.post("/api/admin/approve_place", json={"place_id": stale.id})
        self.assertEqual(refused.status_code, 422, refused.text)
        self.assertIn("does not pass today's validation", refused.json()["detail"])
        self.assertEqual(self.client.post(f"/api/admin/places/{stale.id}/review", json={"action": "reject", "reason": "Alias is not usable"}).status_code, 200)

    def test_an_alias_that_grows_when_folded_is_refused_up_front(self):
        payload = dict(name="Strasse Cafe", category="cafe", latitude=0, longitude=0)
        too_long = self.client.post("/api/places/submit", json={**payload, "aliases": ["ß" * 120]})   # folds to 240 characters
        self.assertEqual(too_long.status_code, 422, too_long.text)
        fits = self.client.post("/api/places/submit", json={**payload, "aliases": ["ß" * 60]})
        self.assertEqual((fits.status_code, fits.json()["place"]["aliases"]), (201, ["s" * 120]))
        self.login(self.admin)   # what was stored must still pass the check an approval runs
        self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": fits.json()["place"]["id"]}).status_code, 200)

    def test_duplicate_check_and_map_list_do_not_query_per_place(self):
        def measure(path, **kwargs):
            with self.statements() as seen:
                response = self.client.request(**kwargs, url=path)
            self.assertEqual(response.status_code, 200, response.text)
            return len(seen), response.json()
        payload = dict(name="Campus Food Court", category="restaurant", latitude=0, longitude=0)
        counts = {}
        for total in (2, 7):
            creators = self.people(total - self.count(Place))
            for creator in creators:
                self.place(name=f"Campus Food Court {next(self.names)}", status="approved", creator_id=creator.id, longitude=.00001 * next(self.names))
            check, body = measure("/api/places/check", method="POST", json=payload)
            self.assertEqual(len(body["candidates"]), total)
            listing, body = measure("/api/places?lat=0&lng=0", method="GET")
            self.assertEqual(len(body["places"]), total)
            self.assertEqual([p["distance_m"] for p in body["places"]], sorted(p["distance_m"] for p in body["places"]))
            counts[total] = (check, listing)
        self.assertEqual(counts[2], counts[7])
        self.assertEqual(counts[7], (3, 5))   # session user + candidates + contributors | + post counts + blocks

    def test_an_approved_duplicate_blocks_approval_even_behind_many_pending_lookalikes(self):
        for index in range(10):                                                # ten pending near-copies with very similar names
            self.place(name=f"Campus Food Court {index}", creator_id=self.people(1)[0].id)
        self.place(name="Food Ct", aliases=["campus food court"], status="approved")   # weakest name match, but it is the public one
        mine = self.place(name="Campus Food Court")
        self.login(self.admin)
        blocked = self.client.post("/api/admin/approve_place", json={"place_id": mine.id})
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertEqual([c["name"] for c in blocked.json()["detail"]["candidates"]], ["Food Ct"])
        self.login(self.viewer)
        listed = self.client.post("/api/places/check", json=dict(name="Campus Food Court", category="restaurant", latitude=0, longitude=0)).json()["candidates"]
        self.assertEqual(listed[0]["name"], "Food Ct")                         # public places come first for contributors too

    # ── /api/admin/approve_place: ACID reward, exactly once ─────────────────

    def test_approve_place_grants_the_discovery_reward_exactly_once(self):
        place = self.place(); body = {"place_id": place.id}
        self.assertEqual(self.client.post("/api/admin/approve_place", json=body).status_code, 403)
        self.login(self.admin)
        first = self.client.post("/api/admin/approve_place", json=body)
        second = self.client.post("/api/admin/approve_place", json=body)              # the double click
        self.assertEqual((first.status_code, second.status_code), (200, 200), first.text)
        reward = {"reward_id": place.id + "_discover", "amount": 100}
        self.assertEqual((first.json()["rewarded"], first.json()["reward"], first.json()["place"]["status"]), (True, reward, "approved"))
        self.assertEqual((second.json()["rewarded"], second.json()["reward"]), (False, reward))
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 100)
        self.assertEqual(self.count(AuraReward), 1)
        self.assertEqual(self.count(Notification, Notification.kind == "place_approved"), 1)
        self.assertEqual(self.db.scalar(select(func.sum(AuraHistory.change)).where(AuraHistory.user_id == self.author.id)), 100)
        self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": "plc_missing"}).status_code, 404)
        self.assertEqual(self.client.post("/api/admin/approve_place", json={}).status_code, 422)

    def test_the_ledger_key_refuses_a_second_reward_without_any_lock(self):
        place = self.place()
        values = dict(reward_id=place.id + "_discover", place_id=place.id, user_id=self.author.id, amount=100)
        self.assertTrue(claim(self.db, AuraReward, **values)); self.assertFalse(claim(self.db, AuraReward, **values)); self.db.commit()
        self.db.add(AuraReward(**values))
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback(); self.login(self.admin)
        response = self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        self.assertEqual((response.status_code, response.json()["rewarded"]), (200, False))
        self.assertEqual(self.count(AuraReward), 1)

    def test_approval_commits_everything_or_nothing(self):
        place = self.place(); self.login(self.admin)
        with patch("app.services.aura.publish_aura", side_effect=RuntimeError("simulated crash after the ledger insert")):
            with self.assertRaises(RuntimeError):
                self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        self.db.expire_all()
        self.assertEqual(self.db.get(Place, place.id).status, "pending")
        self.assertEqual((self.count(AuraReward), self.count(Notification), self.db.get(User, self.author.id).aura), (0, 0, 0))
        retry = self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        self.assertTrue(retry.json()["rewarded"]); self.assertEqual(self.count(AuraReward), 1)

    # ── /api/sos/sms-fallback ───────────────────────────────────────────────

    def signed(self, path, body, secret, age=0, raw=None):
        """A request the gateway signed `age` seconds ago."""
        raw = json.dumps(body).encode() if raw is None else raw; stamp = str(int(time.time()) - age)
        signature = hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        return self.client.post(path, content=raw, headers={"X-Sheheri-Timestamp": stamp, "X-Sheheri-Signature": signature, "Content-Type": "application/json"})

    @contextmanager
    def gateway(self, secret):
        settings = get_settings()
        with patch.object(settings, "sos_sms_enabled", True), patch.object(settings, "sos_gateway_secret", secret), \
                patch.object(settings, "sos_vapid_private_key", "test-key"), patch.object(settings, "sos_vapid_subject", "mailto:test@example.com"), \
                patch("app.sos_worker.deliver_event") as deliver:
            yield deliver

    def bound(self, user, phone):
        self.db.add(SmsBinding(sender_digest=sos.sender_digest(phone), user_id=user.id)); self.db.commit()
        return phone

    def standing_nearby(self, person, **values):
        """Opted in to nearby alerts and about 111 m from the origin, with a device to notify."""
        self.db.add(EmergencyPresence(user_id=person.id, latitude=0, longitude=.001, location=point_text(0, .001), opt_in=True, **values))
        self.db.add(PushSubscription(endpoint_hash=hashlib.sha256(person.id.encode()).hexdigest(), user_id=person.id, subscription={}))
        self.db.commit()

    def alerted(self):
        return set(self.db.scalars(select(PushSubscription.user_id).join(PushOutbox, PushOutbox.endpoint_hash == PushSubscription.endpoint_hash)))

    def test_the_sms_webhook_does_its_database_work_off_the_event_loop(self):
        # On the event loop, a webhook waiting for the database (or for a pooled
        # connection, up to 30 s under a burst) stopped every request of the process.
        import asyncio
        from app.routers import sos as sos_router
        real, on_loop = sos_router.ingest_sms, []
        def spy(db, payload):
            try:
                asyncio.get_running_loop(); on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
            return real(db, payload)
        self.bound(self.author, "+919000000009")
        with self.gateway("s" * 40), patch.object(sos_router, "ingest_sms", spy):
            response = self.signed("/api/sos/sms-fallback", {"provider_message_id": "gw-thread", "sender": "+919000000009", "text": f"SOS {self.author.id} 0 0"}, "s" * 40)
        self.assertEqual((response.status_code, on_loop), (202, [False]))

    def test_sms_fallback_is_off_until_a_gateway_is_configured(self):
        for path in ("/api/sos/sms-fallback", "/api/sos/sms"):
            self.assertEqual(self.client.post(path, json={"text": "SOS"}).status_code, 503)

    def test_sms_fallback_alerts_only_opted_in_people_within_500_m(self):
        secret = "s" * 40; settings = get_settings()
        near, edge, far, silent = self.people(4)
        # On the equator 0.001 degrees of longitude is 111.2 m.
        for person, lng, opt_in in ((near, .002, True), (edge, .0044, True), (far, .0046, True), (silent, .001, False)):
            self.db.add(EmergencyPresence(user_id=person.id, latitude=0, longitude=lng, location=point_text(0, lng), opt_in=opt_in))
            self.db.add(PushSubscription(endpoint_hash=hashlib.sha256(person.id.encode()).hexdigest(), user_id=person.id, subscription={}))
        self.db.add(SmsBinding(sender_digest=sos.sender_digest("+919999999999"), user_id=self.author.id)); self.db.commit()
        body = {"provider_message_id": "gw-1", "sender": "+919999999999", "text": f"SOS {self.author.id} 0 0"}
        with patch.object(settings, "sos_sms_enabled", True), patch.object(settings, "sos_gateway_secret", secret), \
                patch.object(settings, "sos_vapid_private_key", "test-key"), patch.object(settings, "sos_vapid_subject", "mailto:test@example.com"), \
                patch("app.sos_worker.deliver_event") as deliver:
            first = self.signed("/api/sos/sms-fallback", body, secret)
            replay = self.signed("/api/sos/sms-fallback", body, secret)
            flood = self.signed("/api/sos/sms", {**body, "provider_message_id": "gw-2"}, secret)
            forged = self.client.post("/api/sos/sms-fallback", json=body, headers={"X-Sheheri-Timestamp": str(int(time.time())), "X-Sheheri-Signature": "0" * 64})
            junk = self.client.post("/api/sos/sms-fallback", json=body, headers={"X-Sheheri-Timestamp": str(int(time.time())), "X-Sheheri-Signature": ("é" * 32).encode("latin-1")})
            spoofed = self.signed("/api/sos/sms-fallback", {**body, "provider_message_id": "gw-3", "text": f"SOS {near.id} 0 0"}, secret)
            odd_stamps = [self.client.post("/api/sos/sms-fallback", json=body, headers={"X-Sheheri-Timestamp": stamp, "X-Sheheri-Signature": "0" * 64}).status_code
                          for stamp in ("9" * 400, "", "soon", "1e9", str(int(time.time()) - 3600))]
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(first.json(), {"status": "queued", "event_id": first.json()["event_id"], "delivery_guaranteed": False})
        self.assertEqual((replay.status_code, replay.json()["status"], replay.json()["event_id"]), (202, "already_accepted", first.json()["event_id"]))
        self.assertEqual((flood.status_code, forged.status_code, junk.status_code, spoofed.status_code), (429, 401, 401, 403))
        self.assertEqual(odd_stamps, [401] * 5)                                 # a 400-digit number, nothing, a word, a float, an hour ago
        deliver.assert_called_once_with(first.json()["event_id"])               # the push broadcast is a background task
        recipients = set(self.db.scalars(select(PushSubscription.user_id).join(PushOutbox, PushOutbox.endpoint_hash == PushSubscription.endpoint_hash)))
        self.assertEqual(recipients, {near.id, edge.id})

    def test_sms_fallback_alerts_nobody_who_is_stale_banned_deleted_or_the_sender(self):
        secret = "s" * 40
        fresh, stale, banned, gone = self.people(4)
        self.standing_nearby(fresh, last_seen=utcnow() - timedelta(minutes=4))
        self.standing_nearby(stale, last_seen=utcnow() - timedelta(minutes=6))  # the app last heard from this phone six minutes ago
        for person in (banned, gone, self.author):                              # the sender is standing there too
            self.standing_nearby(person)
        banned.is_banned = True; gone.is_deleted = True; self.db.commit()
        phone = self.bound(self.author, "+919999999999")
        with self.gateway(secret):
            accepted = self.signed("/api/sos/sms-fallback", {"provider_message_id": "gw-1", "sender": phone, "text": f"SOS {self.author.id} 0 0"}, secret)
        self.assertEqual((accepted.status_code, accepted.json()["status"]), (202, "queued"))
        self.assertEqual(self.alerted(), {fresh.id})

    def test_sms_fallback_refuses_what_it_cannot_trust(self):
        secret = "s" * 40; path = "/api/sos/sms-fallback"
        other = self.people(1)[0]
        phone = self.bound(self.author, "+919999999999"); other_phone = self.bound(other, "+918888888888")
        def alert(message_id, text=None, sender=phone, **how):
            return self.signed(path, {"provider_message_id": message_id, "sender": sender, "text": text or f"SOS {self.author.id} 0 0"}, secret, **how)
        with self.gateway(secret):
            # Signed correctly, but not now: a captured request cannot be replayed later, and nothing arrives from the future.
            self.assertEqual([alert("gw-old", age=age).status_code for age in (3600, 400, -400, -3600)], [401] * 4)
            # Coordinates that are not a point on Earth.
            spots = (("91", "0"), ("0", "181"), ("nan", "0"), ("0", "nan"), ("0", "inf"), ("north", "0"))
            self.assertEqual([alert("gw-bad", text=f"SOS {self.author.id} {lat} {lng}").status_code for lat, lng in spots], [422] * 6)
            # Far larger than a text message: refused before anything is parsed.
            self.assertEqual(self.signed(path, None, secret, raw=b'{"text": "' + b"x" * 4096 + b'"}').status_code, 413)
            self.assertEqual(self.count(EmergencyEvent), 0)
            first = alert("gw-1", age=200)                                      # a few minutes of gateway delay is fine
            self.assertEqual((first.status_code, first.json()["status"]), (202, "queued"))
            # The same gateway message id arriving for another verified account is not a repeat of this alert.
            self.assertEqual(alert("gw-1", text=f"SOS {other.id} 0 0", sender=other_phone).status_code, 409)
            # One alert per person every two minutes, whatever the message ids.
            event = self.db.scalar(select(EmergencyEvent))
            event.created_at = utcnow() - timedelta(seconds=90); self.db.commit()
            self.assertEqual(alert("gw-2").status_code, 429)
            event.created_at = utcnow() - timedelta(seconds=150); self.db.commit()
            self.assertEqual(alert("gw-3").json()["status"], "queued")
            # A banned or deleted account cannot raise one, verified phone or not.
            for flag in ("is_banned", "is_deleted"):
                setattr(other, flag, True); self.db.commit()
                refused = alert("gw-9", text=f"SOS {other.id} 0 0", sender=other_phone)
                self.assertEqual((refused.status_code, refused.json()["detail"]), (403, "Account unavailable."))
                setattr(other, flag, False); self.db.commit()
            self.assertEqual(self.count(EmergencyEvent), 2)
        # A secret too short to be one leaves the transport switched off.
        with self.gateway("s" * 31):
            self.assertEqual(self.signed(path, {"provider_message_id": "gw-4", "sender": phone, "text": f"SOS {self.author.id} 0 0"}, "s" * 31).status_code, 503)

    # ── /api/feed: keyset pagination that counts once ───────────────────────

    def test_feed_counts_once_and_later_pages_reuse_the_total(self):
        for minutes in range(7):
            self.post(created_at=utcnow() - timedelta(minutes=minutes + 1))
        with self.statements() as first_sql:
            first = self.feed()
        with self.statements() as second_sql:
            second = self.feed(cursor=first["next_cursor"])
        counted = lambda sql: sum("count(*)" in statement.lower() for statement in sql)
        self.assertEqual((counted(first_sql), counted(second_sql)), (1, 0))
        self.assertEqual((first["stats"]["total_posts"], second["stats"]["total_posts"]), (7, 7))
        page = next(statement for statement in second_sql if "feed_rank" in statement)
        self.assertIn("(posts.created_at, posts.id) < (?, ?)", page)
        self.assertIn("ORDER BY posts.created_at DESC, posts.id DESC", page)
        # A cursor issued before this change carries no total: count again, do not fail.
        old = decode_cursor(first["next_cursor"]); old.pop("total")
        self.assertEqual(self.feed(cursor=encode_cursor(old))["stats"]["total_posts"], 7)

    def test_a_sync_endpoint_hands_back_its_connection_before_its_answer_is_checked(self):
        # FastAPI checks a sync endpoint's answer on the thread pool before it
        # closes the request's session. Kept open through that wait, the session
        # held its connection while the threads were taken by requests waiting
        # for a connection, and a burst waited on itself until the pool timeout.
        from fastapi import APIRouter, Depends
        from fastapi.routing import APIRoute
        from pydantic import BaseModel, field_validator
        from app.database import ReleaseSessionRoute
        sessions, open_while_checked = [], []
        class Answer(BaseModel):
            people: int
            @field_validator("people")
            @classmethod
            def checked(cls, value):
                open_while_checked.append(sessions[-1].in_transaction())
                return value
        def dependency():
            with self.session() as session:
                yield session
        for route_class in (APIRoute, ReleaseSessionRoute):
            router = APIRouter(route_class=route_class)
            @router.get("/probe", response_model=Answer)
            def probe(db: Session = Depends(get_db)):
                sessions.append(db)
                return {"people": db.scalar(select(func.count()).select_from(User))}
            api = FastAPI(); api.include_router(router); api.dependency_overrides[get_db] = dependency
            with TestClient(api) as client:
                self.assertEqual(client.get("/probe").json(), {"people": 3})
        self.assertEqual(open_while_checked, [True, False])     # FastAPI's own route class, then ours

    def test_trending_is_computed_once_a_minute_except_for_an_account_in_ghost_mode(self):
        # It reads a whole day of posts (40,000 at 100,000 people, a week with
        # ?hours=168), and it is the same for everybody but a shadowbanned
        # account, which must still find its own posts counted.
        self.post(place="Clock Tower", tags="chai")
        reads_posts = lambda sql: any("FROM posts" in statement for statement in sql)
        with self.statements() as first_sql:
            first = self.client.get("/api/trending").json()
        self.post(place="Stepwell", tags="water")
        with self.statements() as second_sql:
            second = self.client.get("/api/trending").json()
        self.assertEqual((reads_posts(first_sql), reads_posts(second_sql), second), (True, False, first))
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/trending").json(), first)                     # anonymous: the same answer
        later = __import__("time").monotonic() + 61
        with patch("app.routers.trending.time.monotonic", return_value=later):
            places = {row["name"] for row in self.client.get("/api/trending").json()["top_places"]}
        self.assertEqual(places, {"Clock Tower", "Stepwell"})                                 # a minute later, recomputed
        self.author.moderation_status = "ghost_mode"; self.db.commit()
        self.login(self.author)
        with self.statements() as ghost_sql, patch("app.routers.trending.time.monotonic", return_value=later):
            mine = self.client.get("/api/trending").json()
        self.assertTrue(reads_posts(ghost_sql))                                                # live, never the shared answer
        self.assertEqual({row["name"] for row in mine["top_places"]}, {"Clock Tower", "Stepwell"})

    def test_a_post_with_many_comments_opens_in_the_same_few_queries(self):
        # Authors, replied-to comments and the viewer's votes were read one
        # comment at a time: a post with 200 comments took 600 queries.
        from app.models import Comment, Vote
        def opened(post):
            with self.statements() as seen:
                body = self.client.get(f"/api/posts/{post.id}").json()
            return len(seen), body
        few, many = self.post(), self.post()
        crowd = self.people(12)
        for post, writers in ((few, crowd[:2]), (many, crowd)):
            first = None
            for index, person in enumerate(writers):
                comment = Comment(post_id=post.id, user_id=person.id, content=f"Comment {index}", reply_to_id=first.id if first else None)
                self.db.add(comment); self.db.commit(); first = first or comment
                self.db.add(Vote(user_id=self.viewer.id, target_type="comment", target_id=comment.id, net_addition=1 if index % 2 else -1)); self.db.commit()
        (few_queries, few_body), (many_queries, many_body) = opened(few), opened(many)
        self.assertEqual(few_queries, many_queries)
        self.assertEqual((len(few_body["comments"]), len(many_body["comments"])), (2, 12))
        self.assertEqual([c["viewer_vote"] for c in many_body["comments"]], [-1, 1] * 6)
        self.assertEqual({c["reply_to_author"] for c in many_body["comments"][1:]}, {crowd[0].anonymous_name})
        self.assertEqual({c["author"]["id"] for c in many_body["comments"]}, {person.id for person in crowd})

    def test_the_feed_stops_counting_at_the_cap_and_says_so(self):
        # Counting read every post of the feed (50,000 within 10 km of Delhi in the
        # stress test), on every first page. It now stops after COUNT_CAP.
        for minutes in range(5):
            self.post(created_at=utcnow() - timedelta(minutes=minutes + 1), category="Food" if minutes < 2 else "Campus")
        with patch("app.services.feed.COUNT_CAP", 3):
            first = self.feed(); second = self.feed(cursor=first["next_cursor"]); few = self.feed(category="Food")
        stats = [(page["stats"]["total_posts"], page["stats"]["total_posts_capped"]) for page in (first, second, few)]
        self.assertEqual(stats, [(3, True), (3, True), (2, False)])
        self.assertEqual(len(first["posts"]) + len(second["posts"]), 5)        # only the number stops, never the pages
        old = decode_cursor(first["next_cursor"]); old.pop("capped")             # a cursor from before this change
        self.assertEqual(self.feed(cursor=encode_cursor(old))["stats"]["total_posts_capped"], False)

    def test_newest_first_in_a_circle_reads_recent_windows_and_returns_the_same_pages(self):
        # The day, then the week, before the newest post are read first; the pages
        # must be exactly those of the unbounded query, ties and old posts included.
        hours = (1, 2, 2, 2, 2, 30, 50, 70, 100, 130, 200, 400, 700, 1000)
        expected = {self.post(created_at=utcnow() - timedelta(hours=h)).id for h in hours}
        self.post(latitude=1, longitude=1, location=point_text(1, 1))            # about 157 km away
        def pages():
            found, cursor = [], None
            for _ in hours:
                body = self.feed(user_lat=0, user_lng=0, radius_m=5000, limit=2, cursor=cursor)
                found.append([p["id"] for p in body["posts"]]); cursor = body["next_cursor"]
                if not cursor:
                    break
            return found
        with self.statements() as seen:
            windowed = pages()
        with patch("app.services.feed.FRESH_WINDOWS", ()):
            unbounded = pages()
        self.assertEqual(windowed, unbounded)
        self.assertEqual(({i for page in windowed for i in page}, sum(map(len, windowed))), (expected, len(hours)))
        self.assertTrue(any("posts.created_at > ?" in statement for statement in seen))   # the windows were used

    def test_a_new_alias_takes_a_few_lookups_however_crowded_the_names_are(self):
        # Numbers ran from 11 to 999 (98,900 aliases), so sign-up looped forever
        # once they were all taken. Now a handful of lookups, then a random suffix.
        from app.services import social
        crowded = f"{social.ADJECTIVES[0]}_{social.NOUNS[0]}_42"
        self.db.add(User(anonymous_name=crowded)); self.db.commit()
        with patch.object(social, "choice", side_effect=lambda options: options[0]), patch.object(social, "randint", return_value=42):
            with self.session() as db, self.statements() as seen:
                alias = social.generate_alias(db)
        self.assertEqual(len(seen), social.ALIAS_ATTEMPTS)
        self.assertRegex(alias, rf"^{social.ADJECTIVES[0]}_{social.NOUNS[0]}_[0-9a-f]{{8}}$")
        with self.session() as db:
            self.assertRegex(social.generate_alias(db), r"^[a-z]+_[a-z]+_\d{2,5}$")

    def test_two_sign_ups_drawing_the_same_alias_both_get_an_account(self):
        from app.services import social
        self.db.add(User(anonymous_name="calm_lake_42")); self.db.commit()
        with patch.object(social, "generate_alias", side_effect=["calm_lake_42", "calm_lake_43"]):
            with self.session() as db:
                viewer = social.ensure_viewer(db, None)
        self.assertEqual(viewer.anonymous_name, "calm_lake_43")

    def test_the_signed_in_viewer_is_loaded_without_keeping_a_transaction_open(self):
        # A transaction left open by the sign-in check held a pooled connection
        # while the request waited for a thread: under a burst all connections
        # were held by requests waiting for threads, and the reverse.
        from app.dependencies import get_current_user, get_optional_user
        with self.session() as db:
            self.assertEqual(get_current_user(issue_token(self.viewer.id), db).anonymous_name, "paper_plane")
            self.assertFalse(db.in_transaction())
            self.assertEqual(get_optional_user(issue_token(self.viewer.id), db).id, self.viewer.id)
            self.assertFalse(db.in_transaction())

    def test_a_feed_page_costs_the_same_however_many_people_wrote_it(self):
        def page():
            # A session of its own, like a request: nothing is already in memory.
            with self.session() as fresh, self.statements() as seen:
                body = self.feed(session=fresh)
            return len(seen), {post["author"]["id"] for post in body["posts"]}
        for minutes in (30, 31, 32):
            self.post(created_at=utcnow() - timedelta(minutes=minutes))
        one_author = page()
        writers = self.people(3)
        for minutes, writer in enumerate(writers, start=1):
            self.post(user_id=writer.id, created_at=utcnow() - timedelta(minutes=minutes))
        three_authors = page()
        self.assertEqual((one_author[1], three_authors[1]), ({self.author.id}, {writer.id for writer in writers}))
        self.assertEqual(three_authors[0], one_author[0])                      # authors arrive with the page, not one query each

    def test_a_cursor_whose_content_was_changed_is_refused(self):
        import base64
        for minutes in range(5):
            self.post(created_at=utcnow() - timedelta(minutes=minutes + 1))
        cursor = self.feed()["next_cursor"]
        data = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        payload = json.loads(data[32:]); payload["total"] = 999               # the content changed, the signature did not
        forged = base64.urlsafe_b64encode(data[:32] + json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()).decode().rstrip("=")
        with self.assertRaises(HTTPException) as refused:
            self.feed(cursor=forged)
        self.assertEqual(refused.exception.status_code, 400)
        self.assertEqual(len(self.feed(cursor=cursor)["posts"]), 2)            # the untouched cursor still works

    def test_a_cursor_is_good_for_a_day_and_is_never_from_the_future(self):
        for minutes in range(5):
            self.post(created_at=utcnow() - timedelta(days=2, minutes=minutes))
        issued = decode_cursor(self.feed()["next_cursor"])
        aged = lambda **ago: encode_cursor(dict(issued, asof=(utcnow() - timedelta(**ago)).isoformat()))
        self.assertEqual(len(self.feed(cursor=aged(hours=23, minutes=59))["posts"]), 2)
        for cursor in (aged(hours=24, minutes=1), aged(minutes=-1)):           # a day old; stamped a minute ahead
            with self.assertRaises(HTTPException) as refused:
                self.feed(cursor=cursor)
            self.assertEqual((refused.exception.status_code, refused.exception.detail), (400, "Feed cursor expired. Refresh the feed."))

    def test_blocked_authors_and_posts_at_places_that_are_not_public_stay_out_of_the_feed(self):
        friend, blocked = self.people(2)
        keep = self.post(user_id=friend.id); self.post(user_id=blocked.id)
        self.post(place_id=self.place().id)                                    # linked to a place still waiting for review
        self.assertEqual(self.feed()["stats"]["total_posts"], 2)
        self.assertEqual(self.client.post("/api/blocks", json={"blocked_id": blocked.id}).json()["blocked"], True)
        page = self.feed()
        self.assertEqual(([post["id"] for post in page["posts"]], page["stats"]["total_posts"]), ([keep.id], 1))

    def test_ranked_feed_pages_keep_their_order_without_repeats(self):
        scores = [5, 5, 3, 3, 3, 1, 0, 0]
        expected = [self.post(vote_score=score, created_at=utcnow() - timedelta(minutes=index)).id for index, score in enumerate(scores)]
        found = []; cursor = None
        for _ in scores:                                                       # never more pages than posts
            page = self.feed(sort="trending", cursor=cursor); found.extend(p["id"] for p in page["posts"]); cursor = page["next_cursor"]
            if not cursor:
                break
        self.assertEqual(found, expected)

    def test_ranked_feed_pages_do_not_repeat_a_better_post_that_is_older(self):
        # Written oldest first, and the best post is the oldest: being older than
        # the last post shown is not enough to belong on the next page.
        scores = [9, 1, 7, 3, 5, 2, 8, 4]
        written = [(score, self.post(vote_score=score, created_at=utcnow() - timedelta(hours=2) + timedelta(minutes=index)).id) for index, score in enumerate(scores)]
        found = []; cursor = None
        for _ in scores:                                                       # never more pages than posts
            page = self.feed(sort="trending", cursor=cursor); found.extend(p["id"] for p in page["posts"]); cursor = page["next_cursor"]
            if not cursor:
                break
        self.assertEqual(found, [post_id for _, post_id in sorted(written, reverse=True)])

    def test_posts_written_after_the_first_page_do_not_appear_while_scrolling(self):
        scores = [9, 8, 7, 6, 5]
        expected = [self.post(vote_score=score, created_at=utcnow() - timedelta(hours=1, minutes=index)).id for index, score in enumerate(scores)]
        first = self.feed(sort="trending")
        # The reader opened the feed a minute ago; this post arrived since, and it would rank last.
        opened_earlier = encode_cursor(dict(decode_cursor(first["next_cursor"]), asof=(utcnow() - timedelta(minutes=1)).isoformat()))
        late = self.post(vote_score=0)
        second = self.feed(sort="trending", cursor=opened_earlier)
        self.assertEqual([p["id"] for p in first["posts"] + second["posts"]], expected)
        self.assertIsNone(second["next_cursor"])
        self.assertEqual([p["id"] for p in self.feed(sort="trending", limit=10)["posts"]], expected + [late.id])   # a refresh shows it

    # ── the SQL PostgreSQL will receive ─────────────────────────────────────

    def test_postgres_duplicate_statement_uses_postgis_and_trigram(self):
        class PostgresSession:
            def get_bind(self):
                class Bind:
                    dialect = postgresql.dialect()
                return Bind()
        render = lambda statement: str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        payload = PlaceInput(name="FC", category="restaurant", aliases=["Food Court"], latitude=26.47, longitude=73.11)
        duplicates = render(places.duplicate_query(PostgresSession(), payload, None))
        for fragment in ("ST_DWithin(places.location, CAST(ST_SetSRID(ST_Point(73.11, 26.47), 4326) AS geography(POINT,4326)), 50)",
                         "greatest(similarity(lower(places.name), 'fc'), similarity(lower(places.name), 'food court'))",
                         "lower(places.name) %% 'fc'", "lower(places.name) %% 'food court'", "lower(places.name) = 'fc'",
                         "places.aliases && ", "lower(places.name) IN ('food court')", "unnest(places.aliases) AS stored_alias", "stored_alias %% 'fc'"):
            self.assertIn(fragment, duplicates)


if __name__ == "__main__":
    unittest.main()
