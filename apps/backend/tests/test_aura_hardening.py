"""Aura (karma-v2.1) through the real handlers, loader, publisher and worker.

tests/test_karma_policy.py checks the scoring function on hand-built inputs.
These tests go the long way round instead: votes and saves are cast through
the same code the API runs, the score is loaded from the rows that produced,
and it is published the way the worker publishes it. Expected numbers come
from the written rules (see `points` below), not from the implementation.

Isolated like the other regressions: an in-memory SQLite database per test,
never the database named in .env. What SQLite cannot show (row locks,
deadlocks, concurrent publishers) is in tests/test_postgis_integration.py.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import itertools
import math
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.aura_worker as worker
from app.database import Base, get_db
from app.dependencies import issue_token
from app.migrate_lifetime_aura import migrate as backfill
from app.models import AuraHistory, AuraPenalty, AuraReward, AuraSnapshot, Bookmark, Comment, LifetimeInteraction, ModerationAutoAction, Notification, Place, Post, Report, User, Vote, utcnow
from app.rate_limit import limiter
from app.routers import admin, moderation, places, posts, sos, users
from app.services.aura import lifetime_summary, publication_status, publish_aura, reputation_inputs
from app.services.karma import Account, PUBLISH_SECONDS, account_weight
from app.services.moderation import evaluate_user, run_sweep
from app.services.social import create_report, handle_report_action, toggle_bookmark, toggle_vote
from app.spatial import distance_m, point_text

INTERVAL = timedelta(seconds=PUBLISH_SECONDS)


def points(upvotes, downvotes=0.0, saves=0.0, voters=None):
    """One item's contribution, written out from the rules:
    at least 3 distinct eligible voters and 2 weighted votes, else nothing;
    vote points = sign(net) * 8 * log2(1 + |net| / 4);
    save bonus (positive net only) = min(3 * log2(1 + min(saves, upvotes)), a quarter of the vote points);
    the total is kept within [-30, 100]."""
    voters = round(upvotes + downvotes) if voters is None else voters
    if voters < 3 or upvotes + downvotes < 2:
        return 0.0
    net = upvotes - downvotes
    vote_points = math.copysign(8 * math.log2(1 + abs(net) / 4), net) if net else 0.0
    bonus = min(3 * math.log2(1 + min(saves, upvotes)), 0.25 * vote_points) if net > 0 else 0.0
    return max(-30.0, min(100.0, vote_points + bonus))


class AuraHardeningTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        self.names = itertools.count(1)
        # One "today" for the whole test. If UTC midnight passes while it runs,
        # the days it has already laid out must not shift under it.
        self.midnight = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        self.author = User(anonymous_name="amber_lane", aura=0, created_at=utcnow() - timedelta(days=90))
        self.viewer = User(anonymous_name="paper_plane", created_at=utcnow() - timedelta(days=90))
        self.admin = User(anonymous_name="reviewer", is_admin=True, created_at=utcnow() - timedelta(days=90))
        self.db.add_all([self.author, self.viewer, self.admin]); self.db.commit()
        app = FastAPI(); app.state.limiter = limiter
        limiter.enabled = False
        for router in (posts.router, places.router, moderation.router, sos.router, users.router, admin.router):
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

    def factory(self):
        return Session(self.engine, expire_on_commit=False, autoflush=False)

    def post(self, **values):
        defaults = dict(user_id=self.author.id, title="A local question", content="Anyone know what is happening around here?", place="Campus", category="Campus", latitude=0, longitude=0, location=point_text(0, 0))
        defaults.update(values)
        row = Post(**defaults); self.db.add(row); self.db.commit(); return row

    def comment(self, post, **values):
        defaults = dict(post_id=post.id, user_id=self.author.id, content="A useful reply")
        defaults.update(values)
        row = Comment(**defaults); self.db.add(row); self.db.commit(); return row

    def place(self, **values):
        defaults = dict(name="Campus Food Court", category="restaurant", aliases=["fc", "foodcourt"], latitude=0, longitude=0, location=point_text(0, 0), creator_id=self.author.id, status="pending")
        defaults.update(values); row = Place(**defaults); self.db.add(row); self.db.commit(); return row

    def people(self, count, age_days=60, **values):
        """Accounts old enough to vote at full weight unless told otherwise."""
        rows = [User(anonymous_name=f"person_{next(self.names)}", created_at=utcnow() - timedelta(days=age_days), **values) for _ in range(count)]
        self.db.add_all(rows); self.db.commit(); return rows

    def day(self, days_ago, hour=12, minute=0, second=0):
        """A fixed moment on the UTC calendar day `days_ago` days before the day
        the test started on. With days_ago >= 1 it is in the past whatever time
        the test runs at."""
        return self.midnight - timedelta(days=days_ago) + timedelta(hours=hour, minutes=minute, seconds=second)

    def history(self, user=None):
        """Aura changes in the order they were written. Not ordered by time:
        on a clock with coarse ticks (Windows) two lines can share a timestamp."""
        return [row.change for row in self.db.scalars(select(AuraHistory).where(AuraHistory.user_id == (user or self.author).id).order_by(text("rowid"))).all()]

    def first_seen(self, actor, target, when, kind="post"):
        """Move this actor's first interaction with the item to `when`, the way
        it would be stored had it really happened then."""
        self.db.execute(update(LifetimeInteraction).where(LifetimeInteraction.actor_id == actor.id, LifetimeInteraction.target_type == kind, LifetimeInteraction.target_id == target.id).values(created_at=when))
        self.db.execute(update(Vote).where(Vote.user_id == actor.id, Vote.target_type == kind, Vote.target_id == target.id).values(created_at=when))
        if kind == "post":
            self.db.execute(update(Bookmark).where(Bookmark.user_id == actor.id, Bookmark.post_id == target.id).values(saved_at=when))
        self.db.commit()

    def react(self, actor, target, vote=1, save=False, at=None, kind="post"):
        """Vote and/or save through the real handlers."""
        if vote is not None:
            toggle_vote(self.db, actor.id, kind, target.id, vote)
        if save:
            toggle_bookmark(self.db, actor.id, target.id, True)
        if at is not None:
            self.first_seen(actor, target, at, kind)

    def score(self, owner=None, now=None):
        self.db.expire_all()
        return reputation_inputs(self.db, self.db.get(User, (owner or self.author).id), now or utcnow())

    def item(self, result, target, kind="post"):
        return next((row for row in result["breakdown"] if row["content_id"] == f"{kind}:{target.id}"), None)

    def count(self, model, *where):
        with self.factory() as db:
            return db.scalar(select(func.count()).select_from(model).where(*where))

    def aura(self, user=None):
        with self.factory() as db:
            return db.get(User, (user or self.author).id).aura

    def publish(self, now=None, user=None):
        with self.factory() as db:
            snapshot = publish_aura(db, (user or self.author).id, now=now); db.commit()
            return snapshot

    def inside_this_interval(self):
        """A timestamp one minute into the current publishing interval, so that
        adding a few minutes to it never crosses into the next one."""
        return int(datetime.now(timezone.utc).timestamp()) // PUBLISH_SECONDS * PUBLISH_SECONDS + 60.0

    def rows_written(self):
        return {model.__name__: self.count(model) for model in (Vote, Bookmark, LifetimeInteraction, Notification, AuraHistory, AuraSnapshot)}

    def unchecked(self, statement, **values):
        """Store a row the constraints would refuse, the way an old table that
        never had those constraints could already contain it."""
        with self.engine.begin() as conn:
            conn.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
            try:
                conn.execute(text(statement), values)
            finally:
                conn.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")

    # ── 1. vote toggling ────────────────────────────────────────────────────

    def test_repeating_the_same_vote_writes_nothing(self):
        post = self.post(); voter = self.people(1)[0]
        toggle_vote(self.db, voter.id, "post", post.id, 1)
        before = self.rows_written()
        for _ in range(3):
            toggle_vote(self.db, voter.id, "post", post.id, 1)
        self.login(voter)
        for _ in range(3):
            response = self.client.post("/api/votes", json={"target_type": "post", "target_id": post.id, "value": 1})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["viewer_vote"], 1)
            self.assertEqual(response.json()["target"]["vote_score"], 1)
        self.assertEqual(self.rows_written(), before)
        self.assertEqual(before["Vote"], 1); self.assertEqual(before["LifetimeInteraction"], 1)

    def test_switching_or_clearing_a_vote_replaces_what_it_gave(self):
        post = self.post(); voters = self.people(5)
        for voter in voters: self.react(voter, post, 1)
        liked = self.score()
        self.assertAlmostEqual(liked["discussion_aura"], points(5))
        self.assertAlmostEqual(points(5), 9.359400011538497)
        for voter in voters[:2]: self.react(voter, post, -1)
        self.assertAlmostEqual(self.score()["discussion_aura"], points(3, 2))
        for voter in voters: self.react(voter, post, -1)
        disliked = self.score()
        self.assertAlmostEqual(disliked["discussion_aura"], -points(5)); self.assertEqual(disliked["raw_aura"], 0)
        for voter in voters: self.react(voter, post, 0)
        cleared = self.score()
        self.assertEqual(cleared["discussion_aura"], 0); self.assertEqual(self.item(cleared, post)["voters"], 0)
        for voter in voters: self.react(voter, post, 1)
        # Back where it started: nothing was banked along the way.
        self.assertEqual(self.score()["discussion_aura"], liked["discussion_aura"])
        self.db.refresh(post); self.assertEqual(post.vote_score, 5)
        self.assertEqual(self.count(Vote), 5)
        # One receipt per person, recording the first reaction only.
        self.assertEqual(lifetime_summary(self.db, self.author.id)["totals"], dict(likes=5, dislikes=0, bookmarks=0))

    def test_cached_counters_and_extra_client_fields_never_reach_the_score(self):
        loud = self.post(vote_score=900, bookmark_count=400)
        self.publish()
        self.assertEqual(self.aura(), 0); self.assertEqual(self.score()["breakdown"], [])
        voters = self.people(5)
        for voter in voters: self.react(voter, loud, 1)
        self.db.execute(update(Post).where(Post.id == loud.id).values(vote_score=12345, bookmark_count=6789)); self.db.commit()
        self.assertAlmostEqual(self.score()["discussion_aura"], points(5))
        quiet = self.post(); self.login(self.viewer)
        accepted = self.client.post("/api/votes", json={"target_type": "post", "target_id": quiet.id, "value": 1, "score": 500, "weight": 50, "aura": 999, "user_id": voters[0].id})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        stored = self.db.scalars(select(Vote).where(Vote.target_id == quiet.id)).all()
        self.assertEqual([(vote.user_id, vote.net_addition) for vote in stored], [(self.viewer.id, 1)])
        for value in (2, -2, 5, 0.5, "up", None):
            refused = self.client.post("/api/votes", json={"target_type": "post", "target_id": quiet.id, "value": value})
            self.assertEqual(refused.status_code, 422, f"value={value!r}: {refused.text}")
        self.assertEqual(self.client.post("/api/votes", json={"target_type": "user", "target_id": self.author.id, "value": 1}).status_code, 422)

    def test_voting_and_saving_never_reward_the_person_who_does_it(self):
        post = self.post(); voters = self.people(6)
        for voter in voters: self.react(voter, post, 1, save=True)
        for voter in voters[:2]: self.react(voter, post, -1)
        self.assertEqual(worker.run_batch(self.factory)["failed"], 0)
        self.assertGreater(self.aura(), 0)
        for voter in voters:
            self.assertEqual(self.aura(voter), 0)
            self.assertEqual(self.score(voter)["raw_aura"], 0)
        self.assertEqual(self.count(AuraHistory, AuraHistory.user_id != self.author.id), 0)

    def test_toggling_cannot_reopen_a_daily_slot(self):
        items = [self.post(created_at=self.day(3, 8)) for _ in range(6)]
        trio = self.people(3)
        for index, post in enumerate(items):
            for person in trio:
                self.react(person, post, 1, at=self.day(2, 9, index))
        counted = lambda: {row["content_id"] for row in self.score()["breakdown"]}
        first_five = {f"post:{post.id}" for post in items[:5]}
        self.assertEqual(counted(), first_five)
        # Clear and vote again: the vote row is new, the first interaction is not.
        for person in trio:
            self.react(person, items[0], 0); self.react(person, items[0], 1)
        self.assertEqual(counted(), first_five)
        # Clearing for good does not hand the slot to the sixth item either.
        for person in trio:
            self.react(person, items[0], 0); self.react(person, items[1], -1); self.react(person, items[1], 0)
        result = self.score()
        self.assertEqual({row["content_id"] for row in result["breakdown"]}, first_five)
        self.assertEqual(self.item(result, items[0])["voters"], 0)
        self.assertIsNone(self.item(result, items[5]))
        self.assertEqual(self.count(LifetimeInteraction), 18)

    def test_a_vote_from_before_the_ledger_keeps_its_first_seen_time_when_changed(self):
        cleared, switched, unsaved = self.post(), self.post(), self.post()
        old = self.day(4, 10)
        self.db.add_all([
            Vote(user_id=self.viewer.id, target_type="post", target_id=cleared.id, net_addition=1, created_at=old),
            Vote(user_id=self.viewer.id, target_type="post", target_id=switched.id, net_addition=-1, created_at=old),
            Bookmark(user_id=self.viewer.id, post_id=unsaved.id, saved_at=old),
        ]); self.db.commit()
        self.assertEqual(self.count(LifetimeInteraction), 0)
        toggle_vote(self.db, self.viewer.id, "post", cleared.id, 0)
        toggle_vote(self.db, self.viewer.id, "post", switched.id, 1)
        toggle_bookmark(self.db, self.viewer.id, unsaved.id)
        receipts = {(r.target_id, r.channel): r for r in self.db.scalars(select(LifetimeInteraction)).all()}
        self.assertEqual({key: (r.kind, r.created_at) for key, r in receipts.items()}, {
            (cleared.id, "vote"): ("likes", old), (switched.id, "vote"): ("dislikes", old), (unsaved.id, "save"): ("bookmarks", old)})
        self.assertEqual(self.count(Vote), 1); self.assertEqual(self.count(Bookmark), 0)

    # ── 2. self-votes ───────────────────────────────────────────────────────

    def test_own_content_cannot_be_voted_on_and_own_saves_count_for_nothing(self):
        post = self.post(); reply = self.comment(post); self.login(self.author)
        for kind, target in (("post", post), ("comment", reply)):
            for value in (1, -1):
                refused = self.client.post("/api/votes", json={"target_type": kind, "target_id": target.id, "value": value})
                self.assertEqual(refused.status_code, 400, refused.text)
        self.assertEqual(self.count(Vote), 0)
        saved = self.client.post("/api/bookmarks", json={"post_id": post.id})
        self.assertEqual(saved.status_code, 200); self.assertTrue(saved.json()["saved"])
        self.assertEqual(self.count(LifetimeInteraction), 0); self.assertEqual(self.count(Notification), 0)
        self.assertEqual(self.score()["breakdown"], [])

    def test_a_self_vote_already_in_the_table_is_ignored(self):
        post = self.post(); voters = self.people(3)
        self.db.add(Vote(user_id=self.author.id, target_type="post", target_id=post.id, net_addition=1)); self.db.commit()
        for voter in voters[:2]: self.react(voter, post, 1)
        self.assertEqual(self.score()["raw_aura"], 0)  # two real voters: no quorum, the author does not make three
        self.react(voters[2], post, 1)
        row = self.item(self.score(), post)
        self.assertEqual((row["voters"], row["upvotes"]), (3, 3.0))
        backfill(self.db, apply=True)
        self.assertEqual(self.count(LifetimeInteraction, LifetimeInteraction.actor_id == self.author.id), 0)
        with self.assertRaises(IntegrityError):
            self.db.add(LifetimeInteraction(actor_id=self.author.id, recipient_id=self.author.id, target_type="post", target_id=post.id, channel="vote", kind="likes")); self.db.commit()
        self.db.rollback()

    # ── 3. eligibility ──────────────────────────────────────────────────────

    def test_weight_changes_exactly_at_24_hours_and_at_7_days(self):
        now = datetime(2026, 10, 6, 12, tzinfo=timezone.utc)
        aged = lambda **age: account_weight(Account("a", now - timedelta(**age)), now)
        self.assertEqual(aged(hours=24, seconds=-1), 0)
        self.assertEqual(aged(hours=24), 0.25)
        self.assertEqual(aged(days=7, seconds=-1), 0.25)
        self.assertEqual(aged(days=7), 1)
        self.assertEqual(aged(seconds=0), 0)
        long_ago = now - timedelta(days=400)
        for blocked in (dict(banned=True), dict(deleted=True), dict(vote_eligible=False)):
            self.assertEqual(account_weight(Account("a", long_ago, **blocked), now), 0, blocked)

    def test_the_boundaries_hold_for_stored_accounts(self):
        post = self.post(); now = utcnow()
        ages = [timedelta(hours=24, seconds=-1), timedelta(hours=24), timedelta(days=7, seconds=-1), timedelta(days=7)]
        people = [User(anonymous_name=f"edge_{index}", created_at=now - age) for index, age in enumerate(ages)]
        self.db.add_all(people); self.db.commit()
        for person in people:
            self.react(person, post, 1); self.first_seen(person, post, now)
        row = self.item(self.score(now=now), post)
        # 0 + 0.25 + 0.25 + 1.0, and the account one second short of 24 hours is not a voter at all.
        self.assertEqual((row["voters"], row["upvotes"]), (3, 1.5))

    def test_eligibility_is_read_again_at_every_publication(self):
        post = self.post(); start = utcnow()
        young = self.people(8, age_days=0)
        self.db.execute(update(User).where(User.id.in_([p.id for p in young])).values(created_at=start - timedelta(hours=23))); self.db.commit()
        for person in young: self.react(person, post, 1)
        self.assertIsNone(self.item(self.score(now=start + timedelta(minutes=1)), post))
        at_25_hours = self.score(now=start + timedelta(hours=2))
        self.assertEqual(self.item(at_25_hours, post)["upvotes"], 2.0)
        self.assertAlmostEqual(at_25_hours["discussion_aura"], points(2.0, voters=8))
        after_a_week = start + timedelta(days=7)
        self.assertAlmostEqual(self.score(now=after_a_week)["discussion_aura"], points(8))
        self.publish(now=after_a_week); self.assertEqual(self.aura(), 10)
        # Six of them are banned later: the next publication counts two voters, which is no quorum.
        self.db.execute(update(User).where(User.id.in_([p.id for p in young[:6]])).values(is_banned=True, moderation_status="banned")); self.db.commit()
        self.publish(now=after_a_week + INTERVAL); self.assertEqual(self.aura(), 0)
        self.assertEqual(self.history(), [10, -10])
        # Deleted accounts and accounts an admin put on hold weigh nothing either.
        self.db.execute(update(User).where(User.id.in_([p.id for p in young[:6]])).values(is_banned=False, moderation_status="active", is_deleted=True)); self.db.commit()
        self.assertEqual(self.score(now=after_a_week)["raw_aura"], 0)
        self.db.execute(update(User).where(User.id.in_([p.id for p in young[:6]])).values(is_deleted=False, aura_vote_eligible=False)); self.db.commit()
        self.assertEqual(self.score(now=after_a_week)["raw_aura"], 0)
        self.db.execute(update(User).where(User.id.in_([p.id for p in young[:6]])).values(aura_vote_eligible=True)); self.db.commit()
        self.assertAlmostEqual(self.score(now=after_a_week)["discussion_aura"], points(8))

    def test_quorum_needs_three_voters_and_two_weighted_votes(self):
        old = self.people(3); now = utcnow()
        fresh = self.people(8, age_days=3)   # 0.25 each
        def result_for(voters):
            post = self.post()
            for person in voters: self.react(person, post, 1)
            return self.item(self.score(now=now + timedelta(minutes=1)), post)
        self.assertEqual(result_for(old[:2])["points"], 0)                      # 2 voters, weight 2.0
        self.assertEqual(result_for([old[0], *fresh[:2]])["points"], 0)         # 3 voters, weight 1.5
        self.assertAlmostEqual(result_for([*old[:2], fresh[0]])["points"], points(2.25, voters=3))
        self.assertEqual(result_for(fresh[:7])["points"], 0)                    # 7 voters, weight 1.75
        self.assertAlmostEqual(result_for(fresh)["points"], points(2.0, voters=8))
        self.assertAlmostEqual(result_for(old)["points"], points(3))

    # ── 4. caps ─────────────────────────────────────────────────────────────

    def test_five_items_per_actor_per_author_per_utc_day(self):
        trio = self.people(3)
        mine = [self.post(created_at=self.day(5, 8)) for _ in range(7)]
        for index, post in enumerate(mine[:6]):
            for person in trio: self.react(person, post, 1, at=self.day(2, 10, index))
        self.assertEqual({r["content_id"] for r in self.score()["breakdown"]}, {f"post:{p.id}" for p in mine[:5]})
        # The next UTC day starts a fresh five for the same author.
        for person in trio: self.react(person, mine[6], 1, at=self.day(1, 0, 0, 0))
        self.assertIsNotNone(self.item(self.score(), mine[6]))
        # One second earlier it is still the full day before, and there is no room left in it.
        for person in trio: self.first_seen(person, mine[6], self.day(2, 23, 59, 59))
        self.assertIsNone(self.item(self.score(), mine[6]))
        # The cap is per author: the same three people still count for someone else that day.
        theirs = self.post(user_id=self.viewer.id, created_at=self.day(5, 8))
        for person in trio: self.react(person, theirs, 1, at=self.day(2, 11))
        self.assertAlmostEqual(self.score(self.viewer)["discussion_aura"], points(3))
        # A reply counts as an item like a post does.
        reply = self.comment(mine[0], created_at=self.day(5, 9))
        for person in trio: self.react(person, reply, 1, at=self.day(2, 12), kind="comment")
        self.assertIsNone(self.item(self.score(), reply, "comment"))

    def test_positive_points_from_one_creation_day_are_capped_at_50_for_good(self):
        crowd = iter(self.people(70))
        def item_with(vote, created, voted=None, voters=6):
            post = self.post(created_at=created)
            for _ in range(voters): self.react(next(crowd), post, vote, at=voted or created + timedelta(hours=1))
            return post
        busy_day = self.day(10, 9)
        hits = [item_with(1, busy_day) for _ in range(8)]
        each = points(6)
        self.assertGreater(8 * each, 50)
        self.assertAlmostEqual(self.score()["discussion_aura"], 50)
        # Content from another day has its own allowance.
        item_with(1, self.day(6, 9))
        self.assertAlmostEqual(self.score()["discussion_aura"], 50 + each)
        # A disliked item from the capped day is taken off after the cap, not hidden inside it.
        item_with(-1, busy_day)
        self.assertAlmostEqual(self.score()["discussion_aura"], 50 + each - each)
        # Not a wallet that refills: fresh votes today on that old day's content add nothing,
        # and neither does the calendar moving on.
        for _ in range(4): self.react(next(crowd), hits[0], 1)
        self.assertAlmostEqual(self.score()["discussion_aura"], 50.0)
        self.assertAlmostEqual(self.score(now=utcnow() + timedelta(days=3))["discussion_aura"], 50.0)

    def test_one_item_stays_within_minus_30_and_100(self):
        hated = self.post(created_at=self.day(3))
        for person in self.people(60): self.react(person, hated, -1, at=self.day(2))
        self.assertLess(-8 * math.log2(1 + 60 / 4), -30)                 # -32 before the limit
        self.assertEqual(self.item(self.score(), hated)["points"], -30)
        # +100 takes thousands of voters, so these are stored as rows instead of cast one by one.
        loved = self.post(created_at=self.day(3))
        crowd = [User(anonymous_name=f"fan_{number}", created_at=utcnow() - timedelta(days=60)) for number in range(4200)]
        self.db.add_all(crowd); self.db.flush()
        self.db.add_all([Vote(user_id=fan.id, target_type="post", target_id=loved.id, net_addition=1, created_at=self.day(2)) for fan in crowd])
        self.db.add_all([Bookmark(user_id=fan.id, post_id=loved.id, saved_at=self.day(2)) for fan in crowd[:150]])
        self.db.commit()
        row = self.item(self.score(), loved)
        self.assertEqual((row["voters"], row["upvotes"], row["bookmarks"]), (4200, 4200.0, 150.0))   # every voter is read, not the first few hundred
        self.assertGreater(8 * math.log2(1 + 4200 / 4) * 1.25, 100)      # about 100.4 before the limit
        self.assertEqual(row["points"], 100)

    def test_a_saver_who_has_not_voted_is_not_one_of_the_three_voters(self):
        post = self.post(); first, second, third = self.people(3)
        self.react(first, post, 1); self.react(second, post, 1); self.react(third, post, None, save=True)
        row = self.item(self.score(), post)
        self.assertEqual((row["voters"], row["points"]), (2, 0))
        self.react(third, post, 1)
        self.assertAlmostEqual(self.item(self.score(), post)["points"], points(3, saves=1))

    # ── 5. save bonus ───────────────────────────────────────────────────────

    def test_saves_count_only_from_people_currently_upvoting_and_only_up_to_a_quarter(self):
        post = self.post(created_at=self.day(3)); fans = self.people(40)
        for fan in fans[:5]: self.react(fan, post, None, save=True, at=self.day(2))
        self.assertEqual(self.score()["raw_aura"], 0)                      # saves on their own are worth nothing
        for fan in fans: self.react(fan, post, 1)
        for fan in fans: self.first_seen(fan, post, self.day(2))
        self.assertAlmostEqual(self.item(self.score(), post)["points"], points(40, saves=5))
        for fan in fans[1:5]: toggle_bookmark(self.db, fan.id, post.id, False)
        one_save = self.item(self.score(), post)
        self.assertEqual(one_save["bookmarks"], 1.0)
        self.assertAlmostEqual(one_save["points"], points(40) + 3.0)       # below the quarter: the full 3 * log2(2)
        for fan in fans[1:6]: toggle_bookmark(self.db, fan.id, post.id, True)
        capped = self.item(self.score(), post)
        self.assertEqual(capped["bookmarks"], 6.0)
        self.assertAlmostEqual(capped["points"], points(40) * 1.25)        # 3 * log2(7) is more than a quarter
        self.assertLess(points(40) * 0.25, 3 * math.log2(7))
        # A saver who takes the upvote back, or downvotes, stops counting as a saver.
        self.react(fans[0], post, 0); self.react(fans[1], post, -1)
        after = self.item(self.score(), post)
        self.assertEqual((after["upvotes"], after["downvotes"], after["bookmarks"]), (38.0, 1.0, 4.0))
        self.assertAlmostEqual(after["points"], points(38, 1, saves=4, voters=39))

    def test_save_weight_follows_account_weight_and_net_dislike_gets_no_bonus(self):
        post = self.post(); old = self.people(40); young = self.people(1, age_days=3)[0]
        for person in old: self.react(person, post, 1)
        self.react(young, post, 1, save=True)
        row = self.item(self.score(), post)
        self.assertEqual((row["upvotes"], row["bookmarks"]), (40.25, 0.25))
        self.assertAlmostEqual(row["points"], points(40.25, saves=0.25, voters=41))
        self.assertAlmostEqual(row["points"] - points(40.25, voters=41), 3 * math.log2(1.25))
        disliked = self.post()
        for person in old[:3]: self.react(person, disliked, 1, save=True)
        for person in old[3:9]: self.react(person, disliked, -1, save=True)
        row = self.item(self.score(), disliked)
        self.assertEqual(row["bookmarks"], 3.0)
        self.assertAlmostEqual(row["points"], points(3, 6))                # -8 * log2(1.75), nothing added back
        self.assertLess(row["points"], 0)

    def test_replies_get_no_save_bonus(self):
        post = self.post(); reply = self.comment(post); fans = self.people(5)
        for fan in fans:
            self.react(fan, post, 1, save=True); self.react(fan, reply, 1, kind="comment")
        result = self.score()
        self.assertEqual(self.item(result, reply, "comment")["bookmarks"], 0)
        self.assertAlmostEqual(self.item(result, reply, "comment")["points"], points(5))
        self.assertAlmostEqual(self.item(result, post)["points"], points(5, saves=5))
        self.login(fans[0])
        self.assertEqual(self.client.post("/api/bookmarks", json={"post_id": reply.id}).status_code, 404)

    def test_asking_for_the_save_state_it_already_has_changes_nothing(self):
        post = self.post(); self.login(self.viewer)
        save = lambda **body: self.client.post("/api/bookmarks", json={"post_id": post.id, **body}).json()["saved"]
        self.assertEqual([save(saved=True) for _ in range(3)], [True, True, True])
        self.assertEqual((self.count(Bookmark), self.count(Notification), self.count(LifetimeInteraction)), (1, 1, 1))
        self.db.refresh(post); self.assertEqual(post.bookmark_count, 1)
        self.assertEqual([save(saved=False) for _ in range(2)], [False, False])
        self.db.refresh(post); self.assertEqual((self.count(Bookmark), post.bookmark_count), (0, 0))
        # Without the field the call still flips the save, as the web client expects.
        self.assertEqual([save() for _ in range(3)], [True, False, True])
        self.assertEqual(self.count(LifetimeInteraction), 1)

    # ── 6. duplicate approvals ──────────────────────────────────────────────

    def test_approving_twice_grants_one_reward_one_history_line_and_one_publication(self):
        place = self.place(); self.login(self.admin)
        first = self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        again = self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        other = self.client.post(f"/api/admin/places/{place.id}/review", json={"action": "approve"})
        self.assertEqual([r.status_code for r in (first, again, other)], [200, 200, 200])
        self.assertEqual([r.json()["rewarded"] for r in (first, again, other)], [True, False, False])
        self.assertEqual({r.json()["reward"]["reward_id"] for r in (first, again, other)}, {place.id + "_discover"})
        def ledger():
            return (self.aura(), self.count(AuraReward), self.count(AuraHistory), self.count(Notification, Notification.kind == "place_approved"),
                    self.count(AuraSnapshot, AuraSnapshot.slot.like("discovery:%")))
        self.assertEqual(ledger(), (100, 1, 1, 1, 1))
        # The worker afterwards, in this interval and later ones, adds nothing to any of them.
        now = utcnow()
        for step in range(4):
            self.assertEqual(worker.run_batch(self.factory, now=now + INTERVAL * step)["failed"], 0)
            self.assertEqual(ledger(), (100, 1, 1, 1, 1))
        self.login(self.author)
        status = self.client.get(f"/api/users/{self.author.id}/profile").json()["aura_status"]
        self.assertEqual((status["published_aura"], status["discovery_aura"]), (100, 100))

    def test_a_rejected_place_earns_nothing(self):
        rejected = self.place(); self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/places/{rejected.id}/review", json={"action": "reject", "reason": "Not a real place"}).status_code, 200)
        self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": rejected.id}).status_code, 409)
        self.assertEqual((self.aura(), self.count(AuraReward)), (0, 0))

    # ── 7. rollback ─────────────────────────────────────────────────────────

    def test_a_failed_publication_takes_the_approval_and_the_reward_down_with_it(self):
        place = self.place(); self.login(self.admin)
        with patch("app.services.aura.reputation_inputs", side_effect=RuntimeError("simulated failure while publishing")):
            with self.assertRaises(RuntimeError):
                self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        with self.factory() as db:
            self.assertEqual(db.get(Place, place.id).status, "pending")
        self.assertEqual((self.aura(), self.count(AuraReward), self.count(AuraHistory), self.count(AuraSnapshot), self.count(Notification)), (0, 0, 0, 0, 0))
        approved = self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        self.assertTrue(approved.json()["rewarded"]); self.assertEqual((self.aura(), self.count(AuraReward)), (100, 1))

    def test_a_vote_that_fails_midway_leaves_nothing_behind(self):
        post = self.post()
        with patch("app.services.social.create_notification", side_effect=RuntimeError("simulated failure after the vote was staged")):
            with self.assertRaises(RuntimeError):
                toggle_vote(self.db, self.viewer.id, "post", post.id, 1)
        self.db.rollback()
        self.assertEqual((self.count(Vote), self.count(LifetimeInteraction)), (0, 0))
        with self.factory() as db:
            self.assertEqual(db.get(Post, post.id).vote_score, 0)
        with patch("app.services.social.create_notification", side_effect=RuntimeError("simulated failure after the save was staged")):
            with self.assertRaises(RuntimeError):
                toggle_bookmark(self.db, self.viewer.id, post.id)
        self.db.rollback()
        self.assertEqual((self.count(Bookmark), self.count(LifetimeInteraction)), (0, 0))

    def test_a_publication_that_fails_midway_changes_nothing(self):
        post = self.post()
        for person in self.people(5): self.react(person, post, 1)
        def refuse(mapper, connection, target):
            raise RuntimeError("simulated failure while writing the history line")
        event.listen(AuraHistory, "before_insert", refuse)
        try:
            with self.assertLogs("sheheri.aura", level="ERROR"):
                result = worker.run_batch(self.factory)
        finally:
            event.remove(AuraHistory, "before_insert", refuse)
        self.assertEqual((result["failed"], result["failed_ids"]), (1, [self.author.id]))
        self.assertEqual((self.aura(), self.count(AuraHistory), self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id)), (0, 0, 0))
        self.assertEqual(worker.run_batch(self.factory, only=result["failed_ids"]), {"handled": 1, "failed": 0, "failed_ids": []})
        self.assertEqual((self.aura(), self.count(AuraHistory), self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id)), (5, 1, 1))

    # ── 8. worker retries and restarts ──────────────────────────────────────

    def test_an_unchanged_score_is_carried_forward_instead_of_stored_again(self):
        post = self.post(); fans = self.people(8)
        for fan in fans[:5]: self.react(fan, post, 1)
        start = utcnow(); bucket = int(start.replace(tzinfo=timezone.utc).timestamp()) // PUBLISH_SECONDS * PUBLISH_SECONDS
        self.assertEqual(worker.run_batch(self.factory, now=start)["failed"], 0)
        profiles = self.count(User)
        self.assertEqual(self.count(AuraSnapshot), profiles)
        first = self.db.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == self.author.id))
        first_id, first_published = first.id, first.created_at
        for step in range(1, 5):
            worker.run_batch(self.factory, now=start + INTERVAL * step)
        self.assertEqual(self.count(AuraSnapshot), profiles)             # four more intervals, not one more row
        self.db.expire_all()
        carried = self.db.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == self.author.id))
        self.assertEqual((carried.id, carried.bucket, carried.display_aura), (first_id, bucket + 4 * PUBLISH_SECONDS, 5))
        self.assertEqual(carried.payload["snapshot_bucket"], bucket)     # when this state was first published
        self.assertGreater(carried.created_at, first_published)          # "last published" moved on
        self.assertEqual((self.aura(), self.count(AuraHistory)), (5, 1))
        self.assertFalse(publication_status(self.db, self.author.id)["delayed"])
        # A real change is a new row, for the profile that changed and nobody else.
        for fan in fans[5:]: self.react(fan, post, 1)
        worker.run_batch(self.factory, now=start + INTERVAL * 5)
        self.assertEqual(self.count(AuraSnapshot), profiles + 1)
        self.assertEqual(self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id), 2)
        self.assertEqual((self.aura(), self.count(AuraHistory)), (10, 2))

    def test_an_interval_published_out_of_order_never_moves_a_snapshot_backwards(self):
        start = utcnow()
        later = self.publish(now=start + INTERVAL * 3)
        earlier = self.publish(now=start)
        self.assertEqual((earlier.id, earlier.bucket), (later.id, later.bucket))
        self.assertEqual(self.count(AuraSnapshot), 1)

    def test_a_batch_snapshot_follows_an_immediate_one_once_then_carries_forward(self):
        place = self.place(); self.login(self.admin)
        self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        mine = lambda *where: self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id, *where)
        self.assertEqual((mine(), mine(AuraSnapshot.slot == "batch")), (1, 0))
        now = utcnow()
        for step in range(1, 4):
            worker.run_batch(self.factory, now=now + INTERVAL * step)
            self.assertEqual((mine(), mine(AuraSnapshot.slot == "batch")), (2, 1))
        self.assertEqual((self.aura(), self.count(AuraHistory)), (100, 1))

    def test_the_publication_made_last_is_the_one_reported_whatever_interval_it_names(self):
        place = self.place(); self.login(self.admin)
        self.publish(now=utcnow() + INTERVAL * 2)                              # filed under a later interval (a host whose clock runs ahead)
        self.client.post("/api/admin/approve_place", json={"place_id": place.id})   # published after it, under the current one
        self.db.expire_all()
        status = publication_status(self.db, self.author.id)
        self.assertEqual((status["published_aura"], status["discovery_aura"]), (100, 100))
        self.assertEqual(lifetime_summary(self.db, self.author.id)["discovery_aura"], 100)

    def test_a_restart_in_the_same_interval_repeats_nothing(self):
        place = self.place(); post = self.post(); self.login(self.admin)
        self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        for person in self.people(5): self.react(person, post, 1)
        stamp = self.inside_this_interval()
        state = lambda: (self.aura(), self.count(AuraSnapshot), self.count(AuraHistory), self.count(AuraReward), self.count(Notification))
        running = worker.Publisher(self.factory)
        self.assertEqual(running.tick(stamp)["failed"], 0)
        published = state()
        self.assertEqual(published[0], 105)
        self.assertIsNone(running.tick(stamp + 15))                      # same interval: nothing is due
        restarted = worker.Publisher(self.factory)                       # a new process knows nothing ...
        self.assertEqual(restarted.tick(stamp + 30)["failed"], 0)        # ... so it walks the interval again
        self.assertEqual(state(), published)                             # ... and finds everything already there
        self.assertEqual(worker.run_once(self.factory), [])
        self.assertEqual(state(), published)

    def test_a_failing_profile_is_retried_alone_and_only_a_few_times(self):
        calls = []
        real = worker.publish_aura
        def broken(session, user_id, **kwargs):
            calls.append(user_id)
            if user_id == self.author.id:
                raise RuntimeError("simulated failure for one profile")
            return real(session, user_id, **kwargs)
        start = (int(utcnow().replace(tzinfo=timezone.utc).timestamp()) // PUBLISH_SECONDS + 4) * PUBLISH_SECONDS
        publisher = worker.Publisher(self.factory, retry_limit=3, retry_seconds=30)
        with patch.object(worker, "publish_aura", broken), self.assertLogs("sheheri.aura", level="ERROR") as logs:
            first = publisher.tick(start)
            self.assertEqual((first["handled"], first["failed_ids"]), (2, [self.author.id]))
            self.assertEqual(sorted(calls), sorted([self.author.id, self.viewer.id, self.admin.id]))
            calls.clear()
            due = {30: 1, 90: 2, 210: 3}                                 # 30 s, then 60 s, then 120 s apart
            for second in range(15, PUBLISH_SECONDS, 15):
                result = publisher.tick(start + second)
                self.assertEqual(result is not None, second in due, second)
            self.assertEqual(calls, [self.author.id] * 3)               # only the failed profile, three more times
            self.assertTrue(any("gave up on 1 profile" in line for line in logs.output))
            calls.clear()
            self.assertEqual(publisher.tick(start + PUBLISH_SECONDS)["failed"], 1)   # the next interval starts over
            self.assertEqual(len(calls), 3)
            self.assertIsNone(publisher.tick(start + PUBLISH_SECONDS + 15))
            self.assertEqual(publisher.tick(start + PUBLISH_SECONDS + 30)["failed"], 1)   # ... with its own three retries
        self.assertEqual(self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id), 0)
        self.assertEqual(self.count(AuraSnapshot), 2)

    def test_a_profile_that_recovers_is_published_on_the_retry_and_left_alone_after(self):
        post = self.post()
        for person in self.people(5): self.react(person, post, 1)
        failures = iter([True])
        real = worker.publish_aura
        def flaky(session, user_id, **kwargs):
            if user_id == self.author.id and next(failures, False):
                raise OperationalError("SELECT 1", {}, Exception("deadlock detected"))
            return real(session, user_id, **kwargs)
        start = self.inside_this_interval()
        publisher = worker.Publisher(self.factory)
        with patch.object(worker, "publish_aura", flaky), self.assertLogs("sheheri.aura", level="ERROR"):
            self.assertEqual(publisher.tick(start)["failed_ids"], [self.author.id])
            self.assertEqual(publisher.tick(start + 30), {"handled": 1, "failed": 0, "failed_ids": []})
            self.assertIsNone(publisher.tick(start + 60)); self.assertIsNone(publisher.tick(start + 300))
        self.assertEqual((self.aura(), self.count(AuraHistory), self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id)), (5, 1, 1))

    def test_one_shot_run_reports_what_it_could_not_publish(self):
        real = worker.publish_aura
        def broken(session, user_id, **kwargs):
            if user_id == self.viewer.id:
                raise RuntimeError("simulated failure for one profile")
            return real(session, user_id, **kwargs)
        with patch.object(worker, "publish_aura", broken), self.assertLogs("sheheri.aura", level="ERROR"):
            self.assertEqual(worker.run_once(self.factory), [self.viewer.id])
        hiccup = iter([True])
        def flaky(session, user_id, **kwargs):
            if user_id == self.viewer.id and next(hiccup, False):
                raise RuntimeError("simulated one-off failure")
            return real(session, user_id, **kwargs)
        with patch.object(worker, "publish_aura", flaky), self.assertLogs("sheheri.aura", level="ERROR"):
            self.assertEqual(worker.run_once(self.factory), [])           # failed, tried once more, published
        self.assertEqual(self.count(AuraSnapshot), 3)
        self.assertEqual(worker.run_once(self.factory), [])

    def test_stored_rows_with_impossible_values_do_not_block_a_profile(self):
        post = self.post(created_at=self.day(3)); fans = self.people(6)
        for fan in fans: self.react(fan, post, 1, at=self.day(2))
        self.assertEqual(self.item(self.score(), post)["voters"], 6)
        # 1. An interaction stamped ahead of this clock waits; it does not stop the publication.
        self.first_seen(fans[0], post, utcnow() + timedelta(hours=6))
        deferred = self.score()
        self.assertEqual((self.item(deferred, post)["voters"], deferred["input_anomalies"]), (5, {"future_interactions_deferred": 1}))
        self.assertEqual(self.item(self.score(now=utcnow() + timedelta(hours=7)), post)["voters"], 6)
        # 2. One stamped before its own account existed is counted from the account's creation.
        self.db.execute(update(User).where(User.id == fans[1].id).values(created_at=self.day(2, 13))); self.db.commit()
        moved = self.score()
        self.assertEqual(moved["input_anomalies"], {"first_seen_moved_to_account_creation": 1, "future_interactions_deferred": 1})
        self.assertEqual((self.item(moved, post)["voters"], self.item(moved, post)["upvotes"]), (5, 4.25))
        # 3. A vote that is neither -1 nor +1 is not guessed into either.
        self.unchecked("UPDATE votes SET net_addition = 7 WHERE user_id = :actor", actor=fans[2].id)
        # 4. A negative reward is not subtracted; a proper one still counts.
        place, other = self.place(status="approved"), self.place(name="Second Gate Tea Stall", status="approved")
        self.unchecked("INSERT INTO aura_rewards (reward_id, place_id, user_id, amount, created_at) VALUES ('legacy_negative', :place, :owner, -500, :now)", place=place.id, owner=self.author.id, now=str(utcnow()))
        self.db.add(AuraReward(reward_id=other.id + "_discover", place_id=other.id, user_id=self.author.id, amount=100)); self.db.commit()
        odd = self.score()
        self.assertEqual(odd["input_anomalies"], {"first_seen_moved_to_account_creation": 1, "future_interactions_deferred": 1, "invalid_rewards_ignored": 1, "invalid_votes_ignored": 1})
        self.assertEqual((self.item(odd, post)["voters"], odd["discovery_aura"]), (4, 100))
        # The worker publishes the profile, says what it left out, and says it once.
        with self.assertLogs("sheheri.aura", level="WARNING") as logs:
            result = worker.run_batch(self.factory)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(len([line for line in logs.output if "without some stored rows" in line]), 1)
        self.assertEqual(self.aura(), 105)   # 100 + floor to 5 of 8 * log2(1 + 3.25 / 4)
        snapshot = self.db.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == self.author.id))
        self.assertEqual(snapshot.payload["input_anomalies"], odd["input_anomalies"])
        with self.assertNoLogs("sheheri.aura", level="WARNING"):
            worker.run_batch(self.factory, now=utcnow() + INTERVAL)
        self.assertEqual(self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id), 1)

    def test_the_watch_loop_survives_a_database_outage(self):
        post = self.post()
        for person in self.people(5): self.react(person, post, 1)
        attempts = itertools.count(1)
        def factory():
            if next(attempts) <= 3:
                raise OperationalError("SELECT 1", {}, Exception("connection refused"))
            return self.factory()
        slept = []
        with self.assertLogs("sheheri.aura", level="INFO") as logs:
            worker.watch(factory, clock=lambda: 1_000_000.0, sleep=slept.append, ticks=5)
        self.assertEqual(slept, [worker.POLL_SECONDS] * 5)
        text_log = "\n".join(logs.output)
        self.assertEqual(text_log.count("Traceback"), 1)                # one traceback for the outage, not one per attempt
        self.assertIn("still cannot run (attempt 3)", text_log)
        self.assertIn("reached the database again after 3 failed attempt(s)", text_log)
        self.assertEqual((self.aura(), self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id)), (5, 1))

    def test_a_batch_stops_early_only_when_the_database_itself_is_gone(self):
        self.people(20)
        attempted = []
        def failing(session, user_id, **kwargs):
            attempted.append(user_id)
            raise OperationalError("SELECT 1", {}, Exception("server closed the connection unexpectedly"))
        with patch.object(worker, "publish_aura", failing):
            with patch.object(worker, "database_reachable", return_value=False), self.assertLogs("sheheri.aura", level="ERROR"):
                with self.assertRaises(worker.DatabaseUnavailable):
                    worker.run_batch(self.factory)
            self.assertEqual(len(attempted), worker.HEALTH_CHECK_EVERY)  # not all 23 profiles
            attempted.clear()
            # The database answers, so these are 23 separate problems: none of them may hide the others.
            with self.assertLogs("sheheri.aura", level="ERROR") as logs:
                result = worker.run_batch(self.factory)
        self.assertEqual((len(attempted), result["handled"], result["failed"]), (23, 0, 23))
        # Every failure is in the log, but only the first few with a full traceback.
        self.assertEqual((len(logs.output), "\n".join(logs.output).count("Traceback")), (23, worker.TRACEBACK_LIMIT))
        self.assertTrue(worker.database_reachable(self.factory))

    def test_a_short_retry_that_fails_entirely_is_checked_for_an_outage_too(self):
        def failing(session, user_id, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("server closed the connection unexpectedly"))
        with patch.object(worker, "publish_aura", failing), self.assertLogs("sheheri.aura", level="ERROR"):
            with patch.object(worker, "database_reachable", return_value=False):
                with self.assertRaises(worker.DatabaseUnavailable):
                    worker.run_batch(self.factory, only=[self.author.id, self.viewer.id])
            self.assertEqual(worker.run_batch(self.factory, only=[self.author.id])["failed"], 1)

    def test_a_run_of_held_rows_ends_the_pass_instead_of_waiting_on_each(self):
        self.people(20)
        class LockNotAvailable(Exception):
            sqlstate = "55P03"
        attempted = []
        real = worker.publish_aura
        def held(session, user_id, **kwargs):
            attempted.append(user_id)
            raise OperationalError("SELECT users FOR NO KEY UPDATE", {}, LockNotAvailable("canceling statement due to lock timeout"))
        with patch.object(worker, "publish_aura", held), self.assertLogs("sheheri.aura", level="ERROR") as logs:
            with self.assertRaises(worker.DatabaseBusy):
                worker.run_batch(self.factory)
        self.assertEqual(len(attempted), worker.HEALTH_CHECK_EVERY)      # five waits, not twenty-three
        self.assertEqual((len(logs.output), "\n".join(logs.output).count("Traceback")), (worker.HEALTH_CHECK_EVERY, 0))
        # Held rows scattered among free ones are single failures, to be retried like any other.
        turn = itertools.count()
        def some_held(session, user_id, **kwargs):
            if next(turn) % 3 == 0:
                raise OperationalError("SELECT users FOR NO KEY UPDATE", {}, LockNotAvailable("canceling statement due to lock timeout"))
            return real(session, user_id, **kwargs)
        with patch.object(worker, "publish_aura", some_held), self.assertLogs("sheheri.aura", level="ERROR"):
            result = worker.run_batch(self.factory)
        self.assertEqual((result["handled"], result["failed"]), (15, 8))

    def test_an_outage_during_the_retries_does_not_use_them_up(self):
        real = worker.publish_aura
        healthy = [False]
        def broken(session, user_id, **kwargs):
            if user_id == self.author.id and not healthy[0]:
                raise RuntimeError("simulated failure for one profile")
            return real(session, user_id, **kwargs)
        start = self.inside_this_interval()
        publisher = worker.Publisher(self.factory)
        with patch.object(worker, "publish_aura", broken), self.assertLogs("sheheri.aura", level="ERROR"):
            self.assertEqual(publisher.tick(start)["failed_ids"], [self.author.id])
            with patch.object(worker, "run_batch", side_effect=worker.DatabaseUnavailable("the database is not reachable")):
                for second in (30, 45, 60, 75, 90, 105):
                    with self.assertRaises(worker.DatabaseUnavailable):
                        publisher.tick(start + second)
            # Six failed attempts to reach the database are not three retries of the profile.
            self.assertEqual((publisher.pending, publisher.attempts), ([self.author.id], 0))
            healthy[0] = True
            self.assertEqual(publisher.tick(start + 120), {"handled": 1, "failed": 0, "failed_ids": []})
        self.assertEqual(self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id), 1)

    def test_the_worker_reaches_every_profile_not_only_the_first_page(self):
        extra = 2 * worker.PAGE_SIZE + 5
        self.db.add_all([User(anonymous_name=f"bulk_{number}") for number in range(extra)]); self.db.commit()
        result = worker.run_batch(self.factory)
        self.assertEqual((result["handled"], result["failed"], self.count(AuraSnapshot)), (extra + 3, 0, extra + 3))

    def test_the_command_exits_nonzero_when_someone_could_not_be_published(self):
        with patch.object(worker.logging, "basicConfig"):
            with patch.object(worker, "run_once", return_value=[self.author.id]), patch("sys.argv", ["aura_worker"]):
                with self.assertRaises(SystemExit) as stopped:
                    worker.main()
            self.assertEqual(stopped.exception.code, 1)
            with patch.object(worker, "run_once", return_value=[]), patch("sys.argv", ["aura_worker"]):
                self.assertIsNone(worker.main())
            with patch.object(worker, "watch") as loop, patch.object(worker, "run_once") as once, patch("sys.argv", ["aura_worker", "--watch"]):
                worker.main()
            loop.assert_called_once_with(shard=None); once.assert_not_called()
            with patch.object(worker, "watch") as loop, patch("sys.argv", ["aura_worker", "--watch", "--shard", "2/4"]):
                worker.main()
            loop.assert_called_once_with(shard=(2, 4))
            for wrong in ("4/4", "-1/4", "1/0", "half", "1/2/3"):
                with patch("sys.argv", ["aura_worker", "--shard", wrong]), patch("sys.stderr"):
                    with self.assertRaises(SystemExit) as refused:
                        worker.main()
                self.assertEqual(refused.exception.code, 2, wrong)

    def test_shards_together_publish_every_profile_exactly_once(self):
        self.db.add_all([User(anonymous_name=f"shard_{number}") for number in range(2 * worker.PAGE_SIZE + 7)]); self.db.commit()
        everybody = set(self.db.scalars(select(User.id)))
        now = utcnow()
        handled = 0
        seen = []
        for index in range(3):
            shard = (index, 3)
            mine = set(worker.profile_ids(self.factory, shard))
            seen.append(mine)
            handled += worker.run_batch(self.factory, now=now, shard=shard)["handled"]
        self.assertEqual(set().union(*seen), everybody)                              # nobody left out ...
        self.assertEqual(sum(len(part) for part in seen), len(everybody))           # ... nobody twice
        self.assertTrue(all(seen))                                                  # and every process has work
        self.assertEqual((handled, self.count(AuraSnapshot)), (len(everybody), len(everybody)))
        # A process started with the wrong count overlaps another one: harmless, nothing is published twice.
        self.assertEqual(worker.run_batch(self.factory, now=now, shard=(0, 2))["failed"], 0)
        self.assertEqual(self.count(AuraSnapshot), len(everybody))

    def test_a_batch_longer_than_the_interval_says_so(self):
        publisher = worker.Publisher(self.factory)
        clock = iter([0.0, PUBLISH_SECONDS + 1.0])
        with patch.object(worker.time, "monotonic", lambda: next(clock)), self.assertLogs("sheheri.aura", level="WARNING") as logs:
            publisher.tick(utcnow().timestamp())
        self.assertIn("longer than the 900 s interval", logs.output[0])
        self.assertIn("--shard", logs.output[0])

    def test_the_latest_snapshot_is_never_a_tie_even_on_a_clock_that_stands_still(self):
        place = self.place(); self.login(self.admin)
        frozen = utcnow()
        with patch("app.services.aura.utcnow", return_value=frozen):
            self.client.post("/api/admin/approve_place", json={"place_id": place.id})          # an immediate snapshot ...
            for step in range(1, 4):
                worker.run_batch(self.factory, now=frozen + INTERVAL * step)                      # ... then three ordinary ones
        rows = self.db.scalars(select(AuraSnapshot).where(AuraSnapshot.user_id == self.author.id).order_by(AuraSnapshot.created_at)).all()
        self.assertEqual([row.slot.split(":")[0] for row in rows], ["discovery", "batch"])
        self.assertLess(rows[0].created_at, rows[1].created_at)
        self.assertEqual(rows[1].created_at - rows[0].created_at, timedelta(microseconds=3))    # one step per publication

    def test_scattered_failures_never_look_like_an_outage(self):
        self.people(20)
        calls = itertools.count()
        real = worker.publish_aura
        def every_other(session, user_id, **kwargs):
            if next(calls) % 2:
                raise RuntimeError("simulated failure for one profile")
            return real(session, user_id, **kwargs)
        with patch.object(worker, "publish_aura", every_other), patch.object(worker, "database_reachable", return_value=False) as probe:
            with self.assertLogs("sheheri.aura", level="ERROR"):
                result = worker.run_batch(self.factory)
        self.assertEqual((result["handled"], result["failed"]), (12, 11))
        probe.assert_not_called()                                        # eleven failures, never five in a row

    # ── 9. moderation ───────────────────────────────────────────────────────

    def remove_by_moderator(self, target, kind="post", reporters=None):
        for reporter in reporters or [self.viewer]:
            create_report(self.db, reporter.id, kind, target.id, "This breaks the community rules")
        outcomes = []
        for report in self.db.scalars(select(Report).where(Report.target_id == target.id, Report.status == "open")).all():
            outcomes.append(handle_report_action(self.db, self.admin.id, report.id, "delete_content", "Reviewed: breaks the community rules"))
        return outcomes

    def test_moderator_removal_drops_positive_points_but_keeps_negative_ones(self):
        liked = self.post(created_at=self.day(6)); disliked = self.post(created_at=self.day(5)); expired = self.post(created_at=self.day(4))
        crowd = self.people(15)
        for person in crowd[:5]: self.react(person, liked, 1, at=self.day(3))
        for person in crowd[5:10]: self.react(person, disliked, -1, at=self.day(3))
        for person in crowd[10:]: self.react(person, expired, 1, at=self.day(3))
        self.assertAlmostEqual(self.score()["discussion_aura"], points(5) - points(5) + points(5))
        # Gone because it expired or its author removed it: the contribution stays.
        self.db.execute(update(Post).where(Post.id == expired.id).values(is_deleted=True)); self.db.commit()
        self.assertAlmostEqual(self.item(self.score(), expired)["points"], points(5))
        # Removed by a moderator after review: the positive item gives nothing, the negative one still costs.
        self.remove_by_moderator(liked); self.remove_by_moderator(disliked)
        result = self.score()
        self.assertEqual(self.item(result, liked)["points"], 0)
        self.assertAlmostEqual(self.item(result, disliked)["points"], -points(5))
        self.assertAlmostEqual(result["discussion_aura"], points(5) - points(5))
        self.assertEqual((result["moderation_penalty"], self.count(AuraPenalty)), (20, 2))

    def test_one_profiles_removals_are_not_charged_to_anybody_else(self):
        self.post(); theirs = self.post(user_id=self.viewer.id)
        self.remove_by_moderator(theirs, reporters=self.people(1))
        self.assertEqual((self.score()["moderation_penalty"], self.score(self.viewer)["moderation_penalty"]), (0, 10))

    def test_an_item_removed_under_the_old_rules_gives_no_positive_points(self):
        post = self.post()
        for person in self.people(5): self.react(person, post, 1)
        self.assertAlmostEqual(self.score()["discussion_aura"], points(5))
        self.db.add(AuraHistory(user_id=self.author.id, target_id=post.id, target_type="post", change=-10, reason="content removed by moderator: spam")); self.db.commit()
        result = self.score()
        self.assertEqual((self.item(result, post)["points"], result["moderation_penalty"], result["discussion_aura"]), (0, 10, 0))

    def test_a_ban_decided_on_a_report_is_published_at_once(self):
        post = self.post(); place = self.place(); self.login(self.admin)
        self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        create_report(self.db, self.viewer.id, "post", post.id, "This breaks the community rules")
        report = self.db.scalar(select(Report))
        handle_report_action(self.db, self.admin.id, report.id, "ban_user", "Repeated abuse after warnings")
        self.assertEqual((self.aura(), self.history()), (0, [100, -100]))
        published = self.db.scalar(select(AuraSnapshot).where(AuraSnapshot.slot == "ban:" + report.id))
        self.assertEqual((published.user_id, published.raw_aura, published.display_aura), (self.author.id, 0, 0))

    def test_each_removal_is_penalised_once_however_often_it_is_handled(self):
        post = self.post(); reply = self.comment(self.post()); reporters = self.people(3)
        place = self.place(); self.login(self.admin)
        self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        self.assertEqual(self.aura(), 100)
        for reporter in reporters:
            create_report(self.db, reporter.id, "post", post.id, "This breaks the community rules")
        first, *later = self.db.scalars(select(Report.id).where(Report.target_id == post.id)).all()
        remove = lambda report_id: handle_report_action(self.db, self.admin.id, report_id, "delete_content", "Reviewed: breaks the community rules")
        remove(first)
        charged_once = (90, 1, 10)
        self.assertEqual((self.aura(), self.count(AuraPenalty), self.score()["moderation_penalty"]), charged_once)
        worker.run_batch(self.factory, now=utcnow() + INTERVAL)          # an ordinary publication in between
        for report_id in later:
            remove(report_id)                                            # the same post, handled twice more
        self.assertEqual((self.aura(), self.count(AuraPenalty), self.score()["moderation_penalty"]), charged_once)
        self.assertEqual(self.history(), [100, -10])
        # Every handled report is its own audited publication, also when it changed nothing.
        self.assertEqual(self.count(AuraSnapshot, AuraSnapshot.slot.like("moderation:%")), 3)
        # A removal recorded the old way, as a history line, is not charged a second time.
        self.db.add(AuraHistory(user_id=self.author.id, target_id=reply.id, target_type="comment", change=-10, reason="content removed by moderator: spam")); self.db.commit()
        self.remove_by_moderator(reply, kind="comment")
        self.assertEqual((self.count(AuraPenalty), self.score()["moderation_penalty"]), (1, 20))
        for step in range(2, 5):
            worker.run_batch(self.factory, now=utcnow() + INTERVAL * step)
        self.assertEqual(self.aura(), 80)

    def test_a_banned_account_shows_zero_until_it_is_unbanned_and_published_again(self):
        place = self.place(); post = self.post(); self.login(self.admin)
        self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        for person in self.people(5): self.react(person, post, 1)
        now = utcnow(); worker.run_batch(self.factory, now=now)
        self.assertEqual(self.aura(), 105)
        banned = self.client.post(f"/api/admin/users/{self.author.id}/ban", json={"reason": "Repeated abuse after warnings"})
        self.assertEqual(banned.status_code, 200, banned.text)
        self.assertEqual(self.aura(), 0)                                 # at once, not at the next interval
        self.assertEqual(self.client.get(f"/api/users/{self.author.id}").json()["aura"], 0)
        worker.run_batch(self.factory, now=now + INTERVAL)
        self.assertEqual(self.aura(), 0)
        latest = self.db.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == self.author.id).order_by(AuraSnapshot.bucket.desc()).limit(1))
        self.assertEqual((latest.raw_aura, latest.display_aura), (0, 0))
        unbanned = self.client.post(f"/api/admin/users/{self.author.id}/unban", json={"reason": "Appeal accepted"})
        self.assertEqual(unbanned.status_code, 200, unbanned.text)
        self.assertEqual(self.aura(), 0)                                 # not handed back by the unban itself
        worker.run_batch(self.factory, now=now + INTERVAL * 2)
        self.assertEqual(self.aura(), 105)
        worker.run_batch(self.factory, now=now + INTERVAL * 3)
        self.assertEqual(self.history(), [100, 5, -105, 105])

    def test_a_deleted_account_has_no_score(self):
        post = self.post()
        for person in self.people(5): self.react(person, post, 1)
        worker.run_batch(self.factory); self.assertEqual(self.aura(), 5)
        self.db.execute(update(User).where(User.id == self.author.id).values(is_deleted=True)); self.db.commit()
        self.assertEqual(self.score()["raw_aura"], 0)
        worker.run_batch(self.factory, now=utcnow() + INTERVAL)
        self.assertEqual((self.aura(), self.history()), (0, [5, -5]))

    def test_a_ban_and_unban_between_two_publications_still_restores_the_score(self):
        post = self.post(); self.login(self.admin)
        for person in self.people(5): self.react(person, post, 1)
        now = utcnow(); worker.run_batch(self.factory, now=now)
        self.client.post(f"/api/admin/users/{self.author.id}/ban", json={"reason": "Mistaken identity"})
        self.client.post(f"/api/admin/users/{self.author.id}/unban", json={"reason": "Mistaken identity, reversed"})
        self.assertEqual(self.aura(), 0)
        # The calculated state is the one already published, so the snapshot is carried forward;
        # the score and its history line must come back all the same.
        worker.run_batch(self.factory, now=now + INTERVAL)
        self.assertEqual((self.aura(), self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id)), (5, 1))
        self.assertEqual(self.db.scalar(select(func.sum(AuraHistory.change)).where(AuraHistory.user_id == self.author.id)), 5)

    def test_votes_alone_never_change_an_account_status(self):
        items = [self.post(created_at=self.day(2)) for _ in range(3)]
        replies = [self.comment(post, created_at=self.day(2)) for post in items]
        crowd = self.people(40)
        for person in crowd:
            for post in items: self.react(person, post, -1, at=self.day(1))
            for reply in replies: self.react(person, reply, -1, kind="comment")
        result = self.score()
        self.assertLess(result["discussion_aura"], -100); self.assertEqual(result["raw_aura"], 0)
        worker.run_batch(self.factory)
        self.assertEqual(run_sweep(self.factory)["applied"], [])
        with self.factory() as db:
            self.assertIsNone(evaluate_user(db, self.author.id)); db.commit()
            author = db.get(User, self.author.id)
            self.assertEqual((author.moderation_status, author.is_banned, author.aura), ("active", False, 0))
        self.assertEqual(self.count(ModerationAutoAction), 0)

    # ── API contract ────────────────────────────────────────────────────────

    def test_profile_returns_the_published_score_with_policy_and_times(self):
        post = self.post(); fans = self.people(8)
        for fan in fans[:5]: self.react(fan, post, 1)
        self.login(self.author)
        before = self.client.get(f"/api/users/{self.author.id}/profile").json()["aura_status"]
        self.assertEqual((before["published_aura"], before["published_at"], before["delayed"]), (0, None, True))
        worker.run_batch(self.factory)
        for fan in fans[5:]: self.react(fan, post, 1)                    # cast, not yet published
        profile = self.client.get(f"/api/users/{self.author.id}/profile").json()
        status = profile["aura_status"]
        self.assertEqual(status["policy_version"], "karma-v2.1")
        self.assertEqual((status["published_aura"], profile["stats"]["aura"], profile["viewer"]["aura"]), (5, 5, 5))
        self.assertFalse(status["delayed"])
        now = datetime.now(timezone.utc)
        published = datetime.fromisoformat(status["published_at"]); upcoming = datetime.fromisoformat(status["next_update_at"])
        self.assertLessEqual(published, now); self.assertGreater(published, now - timedelta(minutes=1))
        self.assertGreater(upcoming, now - timedelta(seconds=1)); self.assertLessEqual(upcoming, now + INTERVAL)
        self.assertEqual((int(upcoming.timestamp()) % PUBLISH_SECONDS, upcoming.utcoffset()), (0, timedelta(0)))
        self.assertAlmostEqual(status["discussion_aura"], points(5))
        self.assertEqual(profile["lifetime_interactions"]["totals"], dict(likes=8, dislikes=0, bookmarks=0))

    def test_lifetime_statistics_and_the_breakdown_stay_with_the_owner(self):
        post = self.post()
        for person in self.people(5): self.react(person, post, 1)
        worker.run_batch(self.factory)
        self.login(self.viewer)
        self.assertEqual(self.client.get(f"/api/users/{self.author.id}/profile").status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.get(f"/api/users/{self.author.id}/profile").status_code, 403)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(f"/api/users/{self.author.id}/profile").status_code, 403)
        public = self.client.get(f"/api/users/{self.author.id}").json()
        self.assertEqual(public["aura"], 5)
        self.assertEqual(set(public["aura_status"]), {"policy_version", "published_aura", "published_at", "next_update_at", "delayed"})
        self.assertEqual((public["aura_status"]["published_aura"], public["aura_status"]["policy_version"]), (5, "karma-v2.1"))
        flat = str(public)
        for private in ("lifetime", "likes", "dislikes", "discussion_aura", "moderation_penalty", "aura_history", "breakdown"):
            self.assertNotIn(private, flat)

    def test_a_score_nobody_has_published_lately_is_marked_delayed(self):
        self.publish(now=utcnow() - timedelta(minutes=40))
        self.assertTrue(publication_status(self.db, self.author.id)["delayed"])
        worker.run_batch(self.factory)
        self.db.expire_all()
        self.assertFalse(publication_status(self.db, self.author.id)["delayed"])
        self.assertEqual(self.count(AuraSnapshot, AuraSnapshot.user_id == self.author.id), 1)

    def test_delayed_means_a_full_interval_and_a_minute_without_publication(self):
        self.publish()
        now = int(datetime.now(timezone.utc).timestamp())
        def delayed_when_last_published(seconds_ago):
            self.db.execute(update(AuraSnapshot).values(bucket=now - seconds_ago)); self.db.commit(); self.db.expire_all()
            return publication_status(self.db, self.author.id)["delayed"]
        self.assertFalse(delayed_when_last_published(PUBLISH_SECONDS + 30))
        self.assertTrue(delayed_when_last_published(PUBLISH_SECONDS + 90))

    def test_a_new_account_is_not_marked_delayed_before_its_first_interval_is_over(self):
        fresh = User(anonymous_name="just_joined"); self.db.add(fresh); self.db.commit()
        status = self.client.get(f"/api/users/{fresh.id}").json()["aura_status"]
        self.assertEqual((status["delayed"], status["published_at"], status["published_aura"]), (False, None, 0))
        self.db.execute(update(User).where(User.id == fresh.id).values(created_at=utcnow() - timedelta(seconds=PUBLISH_SECONDS + 90))); self.db.commit()
        self.assertTrue(self.client.get(f"/api/users/{fresh.id}").json()["aura_status"]["delayed"])

    def test_the_public_profile_does_not_read_the_private_breakdown(self):
        worker.run_batch(self.factory)
        statements = []
        def record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)
        event.listen(self.engine, "before_cursor_execute", record)
        try:
            self.assertEqual(self.client.get(f"/api/users/{self.author.id}").status_code, 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record)
        snapshot_reads = [statement for statement in statements if "aura_snapshots" in statement]
        self.assertEqual(len(snapshot_reads), 1)
        self.assertNotIn("payload", snapshot_reads[0])

    # ── backfill ────────────────────────────────────────────────────────────

    def test_the_backfill_publishes_a_score_that_differs_from_the_one_on_record(self):
        post = self.post(); voters = self.people(5)
        worker.run_batch(self.factory)                                         # published while there was nothing to count
        self.db.add_all([Vote(user_id=voter.id, target_type="post", target_id=post.id, net_addition=1, created_at=self.day(2)) for voter in voters]); self.db.commit()
        backfill(self.db, apply=True)
        self.assertEqual((self.aura(), self.history()), (5, [5]))
        stored = self.db.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == self.author.id, AuraSnapshot.slot == "migration"))
        self.assertEqual((stored.display_aura, self.count(AuraSnapshot, AuraSnapshot.slot == "migration")), (5, 1))   # the author's changed; nobody else's did

    def test_the_backfill_writes_no_receipts_for_an_author_who_is_banned(self):
        post = self.post(); voters = self.people(3)
        self.db.add_all([Vote(user_id=voter.id, target_type="post", target_id=post.id, net_addition=1, created_at=self.day(2)) for voter in voters])
        self.db.execute(update(User).where(User.id == self.author.id).values(is_banned=True, moderation_status="banned")); self.db.commit()
        backfill(self.db, apply=True)
        self.assertEqual((self.count(LifetimeInteraction), self.aura()), (0, 0))

    def test_running_the_backfill_again_later_adds_nothing(self):
        post = self.post(); voters = self.people(3)
        self.db.add_all([Vote(user_id=voter.id, target_type="post", target_id=post.id, net_addition=1, created_at=self.day(2)) for voter in voters]); self.db.commit()
        backfill(self.db, apply=True)
        state = lambda: (self.count(AuraSnapshot), self.count(AuraHistory), self.count(LifetimeInteraction), self.aura())
        first = state()
        self.assertEqual(first, (6, 1, 3, 5))
        # The same command an hour later: nothing new to record and nothing new to publish.
        self.db.execute(update(AuraSnapshot).values(bucket=AuraSnapshot.bucket - 3600)); self.db.commit()
        backfill(self.db, apply=True)
        self.assertEqual(state(), first)
        # After the worker's first batch, neither of them adds rows again.
        worker.run_batch(self.factory)
        settled = self.count(AuraSnapshot)
        backfill(self.db, apply=True); worker.run_batch(self.factory, now=utcnow() + INTERVAL); backfill(self.db, apply=True)
        self.assertEqual((self.count(AuraSnapshot), state()[1:]), (settled, first[1:]))

    def test_backfill_reads_stored_interactions_never_counters(self):
        demo = self.post(vote_score=500, bookmark_count=120, comment_count=80, report_count=3)
        self.db.execute(update(User).where(User.id == self.author.id).values(aura=900)); self.db.commit()
        preview = backfill(self.db)
        mine = next(row for row in preview if row["user_id"] == self.author.id)
        self.assertEqual((mine["before"], mine["after"], mine["interactions"]), (900, 0, dict(likes=0, dislikes=0, bookmarks=0)))
        self.assertEqual((self.aura(), self.count(LifetimeInteraction), self.count(AuraSnapshot), self.count(AuraHistory)), (900, 0, 0, 0))
        backfill(self.db, apply=True)
        self.assertEqual((self.aura(), self.count(LifetimeInteraction)), (0, 0))
        self.assertEqual([(h.change, h.reason) for h in self.db.scalars(select(AuraHistory)).all()], [(-900, "Karma policy initialized")])
        backfill(self.db, apply=True)
        self.assertEqual((self.aura(), self.count(AuraHistory)), (0, 1))
        with self.factory() as db:
            self.assertEqual(db.get(Post, demo.id).vote_score, 500)      # the counter itself is left as it was

    def test_backfill_gives_each_stored_vote_and_save_one_receipt_at_its_own_time(self):
        post = self.post(created_at=self.day(9)); voters = self.people(4); cast = self.day(6, 15)
        self.db.add_all([Vote(user_id=voter.id, target_type="post", target_id=post.id, net_addition=1, created_at=cast) for voter in voters[:3]])
        self.db.add(Bookmark(user_id=voters[0].id, post_id=post.id, saved_at=cast + timedelta(hours=1)))
        # One of them already has a receipt, written days later when the vote was switched under the old code.
        self.db.add(LifetimeInteraction(actor_id=voters[1].id, recipient_id=self.author.id, target_type="post", target_id=post.id, channel="vote", kind="likes", created_at=cast + timedelta(days=2)))
        self.db.commit()
        self.unchecked("INSERT INTO votes (id, target_type, target_id, user_id, net_addition, created_at) VALUES ('vte_legacy_odd', 'post', :post, :actor, 3, :at)", post=post.id, actor=voters[3].id, at=str(cast))
        with self.assertLogs("sheheri.aura", level="WARNING") as logs:
            backfill(self.db, apply=True); backfill(self.db, apply=True)
        self.assertIn("invalid_votes_ignored", logs.output[0])
        receipts = self.db.scalars(select(LifetimeInteraction).order_by(LifetimeInteraction.channel, LifetimeInteraction.actor_id)).all()
        self.assertEqual(len(receipts), 4)
        self.assertEqual({(r.channel, r.kind, r.created_at) for r in receipts}, {("vote", "likes", cast), ("save", "bookmarks", cast + timedelta(hours=1))})
        self.assertNotIn(voters[3].id, {r.actor_id for r in receipts})   # a value of 3 is not evidence of a like
        self.assertEqual(self.aura(), 5)                                 # three voters; the save adds a quarter at most


if __name__ == "__main__":
    unittest.main()
