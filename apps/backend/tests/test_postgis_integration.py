"""The same code against real PostgreSQL + PostGIS + pg_trgm.

SQLite cannot check geography distances, trigram matching, row locks or query
plans, so these tests run only when a throwaway database is offered:

    SHEHERI_TEST_POSTGRES_URL=postgresql+psycopg://user:pass@localhost:5432/sheheri_test
    python -m unittest tests.test_postgis_integration -v

THE DATABASE IS WIPED. Its name must end in "_test"; anything else is refused,
so this cannot be pointed at a live database by accident. Without the variable
every test here is skipped and the rest of the suite is unaffected.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import contextlib
import faulthandler
import io
import itertools
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from app import migrate
from app.aura_worker import run_batch
from app.config import get_settings
from app.database import Base, get_db, refuse_unstorable_input, tune_postgres_session
from app.dependencies import issue_token
from app.ledger import claim
from app.migrate_lifetime_aura import migrate as backfill
from app.models import AuraHistory, AuraPenalty, AuraReward, AuraSnapshot, Block, Bookmark, Comment, Conversation, FeedExposure, LifetimeInteraction, ModerationAutoAction, Notification, Place, Poll, PollOption, PollVote, Post, Report, User, Vote, utcnow
from app.models_sos import EmergencyPresence, PushOutbox, PushSubscription, SmsBinding
from app.rate_limit import limiter
from app.routers import admin, moderation, places, posts, sos, users
from app.schemas import PlaceInput, PlaceSubmit, ReviewInput, SmsPayload
from app.services.aura import latest_snapshot, publish_aura, reputation_inputs
from app.services.karma import PUBLISH_SECONDS
from app.services.moderation import Policy, collect_evidence, evaluate_user, run_sweep
from app.services.social import cast_poll_vote, create_report, get_or_create_conversation, handle_report_action, toggle_block, toggle_bookmark, toggle_vote
from app.spatial import LOCATION_GRID_DEGREES, coarse_point, point_text

URL = os.environ.get("SHEHERI_TEST_POSTGRES_URL", "")
LAT, LNG = 26.4710, 73.1140
# The whole ladder, ban included. What ships by default stops at ghost mode.
POLICY = Policy(min_views=10, min_reporters=3, cooldown_hours=24, min_account_age_hours=24, max_step="banned")
WORKERS = 16


def refusal(url):
    if not url:
        return "set SHEHERI_TEST_POSTGRES_URL to a throwaway PostGIS database to run these"
    parsed = make_url(url)
    if not parsed.drivername.startswith("postgresql"):
        return "SHEHERI_TEST_POSTGRES_URL must be a postgresql+psycopg URL"
    if not (parsed.database or "").endswith("_test"):
        return f'refusing to wipe "{parsed.database}": the database name must end in _test'
    return None


@unittest.skipIf(refusal(URL), refusal(URL))
class PostgisIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(URL, pool_size=WORKERS + 4, max_overflow=4)
        with cls.engine.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA public CASCADE")
            conn.exec_driver_sql("CREATE SCHEMA public")
        with contextlib.redirect_stdout(io.StringIO()):
            cls.applied = migrate.apply_all(cls.engine)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        # These tests take real row locks. If a change ever makes one of them wait
        # on a lock it holds itself, say where and stop, instead of hanging the run.
        faulthandler.dump_traceback_later(180, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("TRUNCATE " + ", ".join(table.name for table in Base.metadata.sorted_tables) + " CASCADE")
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        self.names = itertools.count(1)
        self.author = User(anonymous_name="amber_lane", aura=0)
        self.viewer = User(anonymous_name="paper_plane")
        self.admin = User(anonymous_name="reviewer", is_admin=True)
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
        self.client.close(); self.db.close()

    # ── fixtures ────────────────────────────────────────────────────────────

    def login(self, user):
        self.client.cookies.set("sheheri_session", issue_token(user.id))

    def session(self):
        return Session(self.engine, expire_on_commit=False, autoflush=False)

    def at(self, metres=0.0, bearing=90.0):
        """Latitude/longitude exactly `metres` from the origin, measured on the spheroid by PostGIS itself."""
        with self.engine.connect() as conn:
            lat, lng = conn.execute(text(
                "SELECT ST_Y(p::geometry), ST_X(p::geometry) FROM (SELECT ST_Project(ST_SetSRID(ST_Point(:lng, :lat), 4326)::geography, :metres, radians(:bearing)) AS p) AS projected"
            ), {"lat": LAT, "lng": LNG, "metres": float(metres), "bearing": float(bearing)}).one()
        return {"latitude": lat, "longitude": lng}

    def post(self, metres=0.0, bearing=90.0, **values):
        spot = self.at(metres, bearing)
        defaults = dict(user_id=self.author.id, title="A local question", content="Anyone know what is happening around here?", place="Campus", category="Campus", location=point_text(spot["latitude"], spot["longitude"]), **spot)
        defaults.update(values)
        row = Post(**defaults); self.db.add(row); self.db.commit(); return row

    def place(self, metres=0.0, bearing=90.0, **values):
        spot = self.at(metres, bearing)
        defaults = dict(name="Campus Food Court", category="restaurant", aliases=["fc", "foodcourt"], location=point_text(spot["latitude"], spot["longitude"]), creator_id=self.author.id, status="pending", **spot)
        defaults.update(values); row = Place(**defaults); self.db.add(row); self.db.commit(); return row

    def people(self, count, age_days=60, **values):
        rows = [User(anonymous_name=f"person_{next(self.names)}", created_at=utcnow() - timedelta(days=age_days), **values) for _ in range(count)]
        self.db.add_all(rows); self.db.commit(); return rows

    def round_of_reports(self, crowd, reporters=3, at=None, author=None):
        """The author writes a post at `at`; `crowd` sees it and the first `reporters` of them report it."""
        stamp = {"created_at": at} if at else {}
        when = {"created_at": at + timedelta(minutes=5)} if at else {}
        post = self.post(user_id=(author or self.author).id, **stamp)
        self.db.add_all([FeedExposure(post_id=post.id, viewer_id=person.id, **when) for person in crowd])
        self.db.add_all([Report(target_type="post", target_id=post.id, reporter_id=person.id, description="This breaks the community rules", **when) for person in crowd[:reporters]])
        self.db.commit(); return post

    def step(self, at, policy=POLICY):
        action = evaluate_user(self.db, self.author.id, now=at, policy=policy); self.db.commit()
        return action.to_status if action else None

    def count(self, model, *where):
        with self.session() as db:
            return db.scalar(select(func.count()).select_from(model).where(*where))

    def together(self, work, workers=WORKERS):
        """Run `work(index)` on `workers` threads released at the same instant."""
        barrier = threading.Barrier(workers)
        def run(index):
            barrier.wait(timeout=30)
            return work(index)
        with ThreadPoolExecutor(workers) as pool:
            return list(pool.map(run, range(workers)))

    def plan_of(self, marker, request):
        """EXPLAIN the statement containing `marker` that `request()` sends, with its real parameters."""
        captured = []
        def record(conn, cursor, statement, parameters, context, executemany):
            if marker in statement:
                captured.append((statement, parameters))
        event.listen(self.engine, "before_cursor_execute", record)
        try:
            response = request()
        finally:
            event.remove(self.engine, "before_cursor_execute", record)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(captured, f"no statement containing {marker!r} was sent")
        statement, parameters = captured[-1]
        with self.engine.connect() as conn:
            return "\n".join(row[0] for row in conn.exec_driver_sql("EXPLAIN " + statement, parameters)), response.json()

    def bulk_posts(self, total):
        with self.engine.begin() as conn:
            # The same positions on every run: with random ones the plan checks
            # below changed with the dice (an index scan and a scan of all 3,000
            # posts cost about the same for some layouts; 1 run in 6 failed).
            conn.execute(text("SELECT setseed(0.42)"))
            conn.execute(text("""
                INSERT INTO posts (id, user_id, title, content, is_deleted, place, category, created_at, vote_score, comment_count, bookmark_count, report_count, is_ephemeral, is_verified_location, latitude, longitude, location)
                SELECT 'pst_bulk_' || g, :author, 'Bulk post', 'Generated for a query plan check.', false, 'Campus', 'Campus',
                       (now() AT TIME ZONE 'utc') - make_interval(secs => g), 0, 0, 0, 0, false, false, lat, lng, ST_SetSRID(ST_Point(lng, lat), 4326)::geography
                FROM (SELECT g, :lat + (random() - 0.5) * 0.2 AS lat, :lng + (random() - 0.5) * 0.2 AS lng FROM generate_series(1, :total) AS g) AS spots
            """), {"author": self.author.id, "lat": LAT, "lng": LNG, "total": total})
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql("ANALYZE posts")

    def bulk_places(self, total):
        with self.engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO places (id, name, category, description, aliases, latitude, longitude, location, status, creator_id, show_credit, review_note, created_at)
                SELECT 'plc_bulk_' || g, 'Bulk place ' || g, 'other', '', '{}', lat, lng, ST_SetSRID(ST_Point(lng, lat), 4326)::geography, 'approved', :creator, true, '', now() AT TIME ZONE 'utc'
                FROM (SELECT g, :lat + (random() - 0.5) * 0.2 AS lat, :lng + (random() - 0.5) * 0.2 AS lng FROM generate_series(1, :total) AS g) AS spots
            """), {"creator": self.author.id, "lat": LAT, "lng": LNG, "total": total})
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql("ANALYZE places")

    # ── schema ──────────────────────────────────────────────────────────────

    def test_migrations_build_an_empty_database_and_are_repeatable(self):
        self.assertEqual(self.applied, [path.name for path in migrate.migration_files()])
        self.assertIn("007_aura_integrity.sql", self.applied)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(migrate.apply_all(self.engine), [])
        with self.engine.connect() as conn:
            self.assertEqual(migrate.schema_report(conn), [])
            indexes = set(conn.execute(text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")).scalars())
        expected = {"ix_posts_location_gist", "ix_places_location_gist", "ix_places_name_trgm", "ix_places_aliases_gin", "ix_posts_created_id",
                    "ix_emergency_presence_location", "ix_moderation_auto_actions_user_created", "ix_moderation_actions_user_created", "ix_reports_created_at", "ix_aura_snapshots_user_latest"}
        self.assertEqual(expected - indexes, set())

    def test_startup_says_nothing_on_a_migrated_database_and_names_what_an_older_one_lacks(self):
        import app.database as database
        with patch.object(database, "engine", self.engine):
            with self.assertNoLogs("sheheri", level="WARNING"):
                database.init_db()
            with self.engine.begin() as conn:      # as if the migration that added this column had never been applied
                conn.exec_driver_sql("ALTER TABLE aura_penalties RENAME COLUMN reason TO reason_set_aside")
            try:
                with self.assertLogs("sheheri", level="ERROR") as logs:
                    database.init_db()             # it still starts: tables exist, and create_all never adds a column
            finally:
                with self.engine.begin() as conn:
                    conn.exec_driver_sql("ALTER TABLE aura_penalties RENAME COLUMN reason_set_aside TO reason")
        self.assertEqual(len(logs.output), 1)
        self.assertIn("column aura_penalties.reason is missing", logs.output[0])
        self.assertIn("python -m app.migrate --apply", logs.output[0])
        with self.engine.connect() as conn:
            self.assertEqual(migrate.schema_report(conn), [])

    def test_migration_006_lines_up_the_ban_flag_and_refuses_an_unknown_status(self):
        script = (Path(migrate.__file__).resolve().parents[1] / "migrations" / "006_auto_moderation.sql").read_text(encoding="utf-8-sig")
        flag_only, lifted, odd = self.people(3)
        constraint = "SELECT count(*) FROM pg_constraint WHERE conname = 'ck_user_moderation_status'"
        with self.engine.connect() as conn:
            outer = conn.begin()
            try:
                # The table as the older code left it: no constraint, and the two columns out of step.
                conn.exec_driver_sql("ALTER TABLE users DROP CONSTRAINT ck_user_moderation_status")
                conn.execute(text("UPDATE users SET is_banned = true WHERE id = :id"), {"id": flag_only.id})                 # banned by the old button
                conn.execute(text("UPDATE users SET moderation_status = 'banned' WHERE id = :id"), {"id": lifted.id})      # unbanned by the old button
                conn.execute(text("UPDATE users SET moderation_status = 'shadow' WHERE id = :id"), {"id": odd.id})          # something no code writes
                attempt = conn.begin_nested()
                with self.assertRaises(DBAPIError):
                    conn.exec_driver_sql(script)
                attempt.rollback()
                self.assertEqual(conn.execute(text(constraint)).scalar(), 0)                                               # nothing of it was kept
                self.assertEqual(conn.execute(text("SELECT moderation_status FROM users WHERE id = :id"), {"id": flag_only.id}).scalar(), "active")
                conn.execute(text("UPDATE users SET moderation_status = 'active' WHERE id = :id"), {"id": odd.id})         # fixed by hand
                conn.exec_driver_sql(script); conn.exec_driver_sql(script)                                                 # twice is harmless
                rows = dict((row.id, (row.is_banned, row.moderation_status)) for row in conn.execute(text("SELECT id, is_banned, moderation_status FROM users WHERE id IN (:a, :b)"), {"a": flag_only.id, "b": lifted.id}))
                self.assertEqual(rows, {flag_only.id: (True, "banned"), lifted.id: (False, "active")})
                self.assertEqual(conn.execute(text(constraint)).scalar(), 1)
            finally:
                outer.rollback()   # leave the shared schema and rows as the other tests expect them

    def test_account_status_is_constrained_by_the_database(self):
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as conn:
                conn.execute(text("UPDATE users SET moderation_status = 'shadow' WHERE id = :id"), {"id": self.author.id})

    # ── /api/feed ───────────────────────────────────────────────────────────

    def test_three_strangers_cannot_locate_an_unlisted_post_through_postgis(self):
        # Before: three anonymous feed requests and their distances found where
        # the author was to within a few metres.
        g = LOCATION_GRID_DEGREES
        lat, lng = (int(LAT / g) + 0.5) * g, (int(LNG / g) + 0.5) * g      # the middle of a grid cell
        self.login(self.author)
        posted = self.client.post("/api/posts", json={"title": "Chai near the gate", "content": "Who else is at the tea stall right now?", "place": "Main gate", "category": "Food", "latitude": lat, "longitude": lng})
        self.assertEqual(posted.status_code, 200, posted.text)
        post_id = posted.json()["post"]["id"]
        anonymous = TestClient(self.client.app)
        sightings = []
        for vlat, vlng in ((lat + 0.018, lng), (lat, lng + 0.02), (lat - 0.013, lng - 0.016)):
            found = {p["id"]: p["distance_m"] for p in anonymous.get(f"/api/feed?user_lat={vlat}&user_lng={vlng}&radius_m=50000").json()["posts"]}
            sightings.append((vlat, vlng, found[post_id]))
        with self.engine.connect() as conn:
            stored = conn.execute(text("SELECT latitude, longitude, ST_Distance(location, ST_SetSRID(ST_Point(:lng, :lat), 4326)::geography) FROM posts WHERE id = :id"), {"id": post_id, "lat": lat, "lng": lng}).one()
        self.assertEqual((stored[0], stored[1]), coarse_point(lat, lng))
        self.assertGreater(stored[2], 150)                                   # what is stored is a grid point, ~190 m away
        for vlat, vlng, metres in sightings:
            self.assertEqual(metres % 50, 0)

    def test_migration_009_rounds_earlier_unlisted_posts_like_new_ones(self):
        earlier = [self.post(metres, bearing) for metres, bearing in ((137, 10), (1234, 200), (777, 300))]
        listed = self.place(60, 0, status="approved")
        on_place = self.post(60, 0, place_id=listed.id)
        sql = (Path(migrate.__file__).resolve().parents[1] / "migrations" / "009_privacy_and_indexes.sql").read_text(encoding="utf-8-sig")
        with self.engine.begin() as conn:
            conn.exec_driver_sql(sql)                                        # every statement in it can run twice
            conn.exec_driver_sql(sql)
        with self.engine.connect() as conn:
            for before in earlier:
                lat, lng, geo_lat, geo_lng = conn.execute(text("SELECT latitude, longitude, ST_Y(location::geometry), ST_X(location::geometry) FROM posts WHERE id = :id"), {"id": before.id}).one()
                self.assertEqual((lat, lng), coarse_point(before.latitude, before.longitude))
                self.assertAlmostEqual(geo_lat, lat, places=9); self.assertAlmostEqual(geo_lng, lng, places=9)
            kept = conn.execute(text("SELECT latitude, longitude FROM posts WHERE id = :id"), {"id": on_place.id}).one()
            self.assertEqual(tuple(kept), (on_place.latitude, on_place.longitude))   # a listed place is public and stays exact
            indexes = set(conn.execute(text("SELECT indexname FROM pg_indexes WHERE tablename IN ('users', 'notifications')")).scalars())
        self.assertTrue({"ix_users_aura", "ix_notifications_user_created"} <= indexes)

    def test_feed_radius_and_distance_are_metres_on_the_spheroid(self):
        inside = self.post(499, 45); outside = self.post(501, 45); close = self.post(120, 200)
        page = self.client.get(f"/api/feed?user_lat={LAT}&user_lng={LNG}&radius_m=500&limit=10").json()
        found = {p["id"]: p["distance_m"] for p in page["posts"]}
        self.assertEqual(set(found), {inside.id, close.id})
        # Posts without a listed place: the distance is given in 50 m steps (the
        # radius itself is exact: 499 m is in, 501 m is out).
        self.assertEqual(found[inside.id], 500.0); self.assertEqual(found[close.id], 100.0)
        self.assertEqual(page["stats"]["total_posts"], 2)
        self.assertIsNone(page["posts"][0]["latitude"])                       # an unlisted post never exposes its coordinates
        wider = self.client.get(f"/api/feed?user_lat={LAT}&user_lng={LNG}&radius_m=1000&limit=10").json()
        self.assertEqual({p["id"]: p["distance_m"] for p in wider["posts"]}[outside.id], 500.0)
        for sort in ("trending", "aura", "controversial"):
            self.assertEqual(self.client.get(f"/api/feed?sort={sort}&user_lat={LAT}&user_lng={LNG}&radius_m=1000").status_code, 200)

    def test_feed_pages_through_ties_without_gaps_or_repeats(self):
        stamp = utcnow() - timedelta(hours=1)
        expected = {self.post(created_at=stamp if index % 3 else stamp - timedelta(seconds=index)).id for index in range(25)}
        found = []; totals = set(); cursor = ""
        for _ in range(25):                                                     # never more pages than posts
            page = self.client.get("/api/feed?limit=7" + cursor).json()
            found += [p["id"] for p in page["posts"]]; totals.add(page["stats"]["total_posts"])
            if len(found) == 7:
                late = self.post()                                              # posted while the reader is scrolling
            if not page["next_cursor"]:
                break
            cursor = "&cursor=" + page["next_cursor"]
        self.assertEqual((len(found), set(found), totals), (25, expected, {25}))
        self.assertNotIn(late.id, found)

    def test_feed_plans_read_the_keyset_and_spatial_indexes(self):
        self.bulk_posts(30000)
        first = self.client.get("/api/feed?limit=12").json()
        plan, page = self.plan_of("feed_rank", lambda: self.client.get("/api/feed?limit=12&cursor=" + first["next_cursor"]))
        self.assertEqual(len(page["posts"]), 12)
        self.assertIn("ix_posts_created_id", plan); self.assertIn("ROW(", plan)   # one range condition on the cursor
        self.assertNotIn("Sort", plan); self.assertNotIn("Seq Scan on posts", plan)
        plan, page = self.plan_of("feed_rank", lambda: self.client.get(f"/api/feed?limit=12&user_lat={LAT}&user_lng={LNG}&radius_m=500"))
        self.assertTrue(page["posts"]); self.assertTrue(all(p["distance_m"] <= 500 for p in page["posts"]))
        self.assertIn("ix_posts_location_gist", plan); self.assertNotIn("Seq Scan on posts", plan)

    # ── places: duplicates, pending state, nearest-first ────────────────────

    def test_duplicate_detection_combines_radius_trigram_and_aliases(self):
        self.place(status="approved")                                          # Campus Food Court, aliases fc / foodcourt
        self.place(300, 0, name="चाय की दुकान", aliases=[], status="approved")
        def check(name, metres=20, bearing=90, aliases=()):
            response = self.client.post("/api/places/check", json=dict(name=name, category="restaurant", aliases=list(aliases), **self.at(metres, bearing)))
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["candidates"]
        names = lambda *args, **kwargs: [candidate["name"] for candidate in check(*args, **kwargs)]
        self.assertEqual(names("FC"), ["Campus Food Court"])                              # acronym, through the stored alias
        self.assertEqual(names("Campus Foodcourt"), ["Campus Food Court"])                # trigram on the name
        self.assertEqual(names("Foodcort"), ["Campus Food Court"])                        # typo of the alias "foodcourt"
        theirs = check("Mess Hall", aliases=["Campus Food Court"])                        # their alias is the stored name
        self.assertEqual((theirs[0]["name"], theirs[0]["match"]), ("Campus Food Court", {"name_similarity": 1.0, "alias": True}))
        self.assertEqual(names("Stationery Shop"), [])                                    # nearby, unrelated
        self.assertEqual(names("FC", metres=51), [])                                      # related, 51 m away
        self.assertEqual(names("FC", metres=49), ["Campus Food Court"])
        self.assertEqual(names("चाय दुकान", metres=310, bearing=0), ["चाय की दुकान"], "pg_trgm found no trigrams in Devanagari text: check this database's LC_CTYPE")
        hit = check("Campus Foodcourt")[0]
        expected = self.db.scalar(text("SELECT similarity('campus food court', 'campus foodcourt')")); self.db.rollback()
        self.assertEqual((hit["match"], round(hit["distance_m"])), ({"name_similarity": round(float(expected), 2), "alias": True}, 20))

    def test_an_approved_duplicate_blocks_approval_behind_many_pending_lookalikes(self):
        for index in range(12):
            self.place(name=f"Campus Food Court {index}", creator_id=self.people(1)[0].id)
        self.place(name="Food Ct", aliases=["campus food court"], status="approved")
        mine = self.place(name="Campus Food Court")
        self.login(self.admin)
        blocked = self.client.post("/api/admin/approve_place", json={"place_id": mine.id})
        self.assertEqual((blocked.status_code, [c["name"] for c in blocked.json()["detail"]["candidates"]]), (409, ["Food Ct"]))

    def test_submit_is_private_strict_and_idempotent(self):
        self.place(status="approved")
        spot = self.at(20)
        refused = self.client.post("/api/places/submit", json=dict(name="FC", category="restaurant", **spot))
        self.assertEqual((refused.status_code, refused.json()["detail"]["candidates"][0]["name"]), (409, "Campus Food Court"))
        payload = dict(name="FC", category="restaurant", confirmed_distinct=True, **spot)
        first = self.client.post("/api/places/submit", json=payload); again = self.client.post("/api/places/submit", json=payload)
        self.assertEqual((first.status_code, again.status_code, again.json()["created"]), (201, 200, False))
        self.assertEqual(first.json()["place"]["id"], again.json()["place"]["id"])
        mine = {p["status"] for p in self.client.get(f"/api/places?lat={LAT}&lng={LNG}").json()["places"]}
        self.login(self.author)
        theirs = {p["status"] for p in self.client.get(f"/api/places?lat={LAT}&lng={LNG}").json()["places"]}
        self.assertEqual((mine, theirs), ({"approved", "pending"}, {"approved"}))

    def test_simultaneous_identical_submissions_create_one_place(self):
        payload = PlaceSubmit(name="Shamiyana Chai", category="cafe", **self.at(700, 10))
        def submit(_):
            with self.session() as db:
                place, _, created = places.create_place(db, db.get(User, self.viewer.id), payload, strict=True)
                return place.id, created
        for round_number in range(6):
            with self.engine.begin() as conn:
                conn.exec_driver_sql("TRUNCATE places CASCADE")
            results = self.together(submit, workers=8)
            self.assertEqual(len({place_id for place_id, _ in results}), 1, f"round {round_number}")
            self.assertEqual(sorted(created for _, created in results), [False] * 7 + [True], f"round {round_number}")
            self.assertEqual(self.count(Place), 1, f"round {round_number}")

    def test_map_list_is_nearest_first_and_reads_the_spatial_index(self):
        self.bulk_places(20000)
        plan, body = self.plan_of("FROM places", lambda: self.client.get(f"/api/places?lat={LAT}&lng={LNG}&radius_m=5000"))
        distances = [place["distance_m"] for place in body["places"]]
        self.assertEqual((len(distances), body["has_more"]), (200, True))
        self.assertEqual(distances, sorted(distances))
        nearest = self.db.scalars(text("SELECT id FROM places ORDER BY ST_Distance(location, ST_SetSRID(ST_Point(:lng, :lat), 4326)::geography) LIMIT 150"), {"lat": LAT, "lng": LNG}).all(); self.db.rollback()
        self.assertEqual([place["id"] for place in body["places"]][:150], nearest)
        self.assertIn("ix_places_location_gist", plan); self.assertNotIn("Seq Scan on places", plan)
        plan, _ = self.plan_of("similarity(", lambda: self.client.post("/api/places/check", json=dict(name="Bulk place 77", category="other", **self.at(5))))
        self.assertIn("ix_places_location_gist", plan); self.assertNotIn("Seq Scan on places", plan)

    # ── /api/admin/approve_place ────────────────────────────────────────────

    def test_simultaneous_approvals_grant_one_reward(self):
        place = self.place()
        def approve(_):
            with self.session() as db:
                return places.review_place(db, db.get(User, self.admin.id), place.id, ReviewInput(action="approve"))["rewarded"]
        self.assertEqual(sorted(self.together(approve)), [False] * (WORKERS - 1) + [True])
        self.db.refresh(self.author); self.db.rollback()
        self.assertEqual((self.author.aura, self.count(AuraReward), self.count(Notification, Notification.kind == "place_approved")), (100, 1, 1))
        self.assertEqual(self.db.scalar(select(func.sum(AuraHistory.change)).where(AuraHistory.user_id == self.author.id)), 100)
        self.login(self.admin)
        replay = self.client.post("/api/admin/approve_place", json={"place_id": place.id}).json()
        self.assertEqual((replay["rewarded"], replay["reward"]), (False, {"reward_id": place.id + "_discover", "amount": 100}))

    def test_a_withdrawal_never_overwrites_an_approval(self):
        outcomes = set()
        for _ in range(12):
            place = self.place()
            def race(index):
                with self.session() as db:
                    try:
                        if index == 0:
                            return places.review_place(db, db.get(User, self.admin.id), place.id, ReviewInput(action="approve"))["rewarded"]
                        return places.withdraw(place.id, db.get(User, self.author.id), db)["status"]
                    except Exception as error:
                        return getattr(error, "status_code", type(error).__name__)
            approved, withdrawn = self.together(race, workers=2)
            with self.session() as db:
                outcomes.add((db.get(Place, place.id).status, approved, withdrawn, db.scalar(select(func.count()).select_from(AuraReward).where(AuraReward.place_id == place.id))))
        # Either the approval won (reward paid, withdrawal refused) or the withdrawal did (no reward).
        self.assertLessEqual(outcomes, {("approved", True, 403, 1), ("withdrawn", 409, "withdrawn", 0)})

    def waits_for_a_lock(self, runner, seconds=15):
        """True once some session of this database is waiting for a lock; False if `runner` ends first."""
        waiters = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
        deadline = time.monotonic() + seconds
        with self.engine.connect() as watcher:
            while runner.is_alive() and time.monotonic() < deadline:
                waiting = watcher.execute(waiters).scalar(); watcher.rollback()
                if waiting:
                    return True
                time.sleep(0.05)
        return False

    def test_an_edit_waits_for_a_review_in_progress_and_is_refused_once_it_is_approved(self):
        place = self.place()
        changed = PlaceInput(name="Something Else Entirely", category="restaurant", aliases=[], **self.at(0))
        outcome = {}
        def edit():
            with self.session() as db:
                try:
                    places.edit_pending(place.id, changed, db.get(User, self.author.id), db)
                    outcome["edit"] = "applied"
                except Exception as error:
                    outcome["edit"] = getattr(error, "status_code", type(error).__name__)
        waited = False
        with self.engine.connect() as review:
            # An approval that has changed the row and has not committed yet.
            review.execute(text("UPDATE places SET status = 'approved' WHERE id = :id"), {"id": place.id})
            runner = threading.Thread(target=edit); runner.start()
            try:
                waited = self.waits_for_a_lock(runner)
            finally:
                review.commit(); runner.join(timeout=30)   # never leave the suite hanging on the held row
        self.assertTrue(waited, "the edit never waited for the review in progress")
        with self.session() as db:
            stored = db.get(Place, place.id)
            # The edit saw the approval before deciding: refused, and the reviewed name stands.
            self.assertEqual((outcome["edit"], stored.status, stored.name), (409, "approved", "Campus Food Court"))

    def test_two_lookalikes_reviewed_at_once_are_not_both_approved(self):
        import app.services.aura as aura_service
        stranger = self.people(1)[0]
        first = self.place(); second = self.place(metres=10, creator_id=stranger.id)   # the same name, ten metres apart, two contributors
        entered, release, outcome = threading.Event(), threading.Event(), {}
        real = aura_service.publish_aura
        def held_open(*args, **kwargs):
            if not entered.is_set():            # the first approval stops here: checked, rewarded, not yet committed
                entered.set(); release.wait(timeout=60)
            return real(*args, **kwargs)
        def approve(place):
            def work():
                with self.session() as db:
                    try:
                        outcome[place.id] = places.review_place(db, db.get(User, self.admin.id), place.id, ReviewInput(action="approve"))["rewarded"]
                    except Exception as error:
                        outcome[place.id] = getattr(error, "status_code", type(error).__name__)
            return threading.Thread(target=work)
        one, two = approve(first), approve(second)
        waited = False
        with patch.object(aura_service, "publish_aura", held_open):
            one.start()
            try:
                self.assertTrue(entered.wait(timeout=30), "the first approval never reached its publication")
                two.start()
                waited = self.waits_for_a_lock(two)
            finally:
                release.set(); one.join(timeout=60)
                if two.ident is not None:
                    two.join(timeout=60)
        self.assertTrue(waited, "the second review did not wait for the first")
        with self.session() as db:
            statuses = (db.get(Place, first.id).status, db.get(Place, second.id).status)
        self.assertEqual((outcome[first.id], outcome[second.id], statuses, self.count(AuraReward)), (True, 409, ("approved", "pending"), 1))

    def test_the_ledger_key_alone_allows_one_winner(self):
        place = self.place()
        def grab(_):
            with self.session() as db:
                won = claim(db, AuraReward, reward_id=place.id + "_discover", place_id=place.id, user_id=self.author.id, amount=100)
                db.commit(); return won
        self.assertEqual(sorted(self.together(grab)), [False] * (WORKERS - 1) + [True])
        self.assertEqual(self.count(AuraReward), 1)

    def test_approval_shows_the_same_spot_and_the_same_contributor_whatever_the_names(self):
        stranger = self.people(1)[0]
        self.place(name="Sharma Tea Stall", aliases=[], status="approved", creator_id=stranger.id)
        same_spot = self.place(metres=6, name="शर्मा चाय की दुकान", aliases=[])              # the same stall in another script, by someone else
        beside = self.place(metres=20, name="Gupta Stationery", aliases=[], creator_id=self.viewer.id)   # 20 m away, by a third person
        mine_nearby = self.place(metres=40, bearing=270, name="Chai Adda Corner", aliases=[])   # by the author, 46 m from their other pending place
        self.login(self.admin)
        approve = lambda place, **extra: self.client.post("/api/admin/approve_place", json={"place_id": place.id, **extra})
        blocked = approve(same_spot)
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertEqual([(c["name"], c["match"]["same_spot"], c["match"]["same_contributor"], c["match"]["alias"], c["match"]["name_similarity"]) for c in blocked.json()["detail"]["candidates"]],
                         [("Sharma Tea Stall", True, False, False, 0.0)])
        self.assertEqual(approve(beside).json()["rewarded"], True)                                # not the same spot, not the same person
        self.assertEqual(approve(same_spot, confirmed_distinct=True, reason="A second stall on the same corner").json()["rewarded"], True)
        blocked = approve(mine_nearby)                                                            # the author already has an approved place 46 m away
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertEqual([(c["id"], c["match"]["same_contributor"], c["match"]["same_spot"]) for c in blocked.json()["detail"]["candidates"]], [(same_spot.id, True, False)])
        # A contributor checking a name is not told about places merely because they are close.
        self.login(self.viewer)
        self.assertEqual(self.client.post("/api/places/check", json=dict(name="Momo Point", category="restaurant", **self.at(1))).json()["candidates"], [])

    def test_a_failed_approval_leaves_no_trace(self):
        place = self.place(); self.login(self.admin)
        with patch("app.services.aura.publish_aura", side_effect=RuntimeError("simulated crash after the ledger insert")):
            with self.assertRaises(RuntimeError):
                self.client.post("/api/admin/approve_place", json={"place_id": place.id})
        self.db.refresh(place); self.db.refresh(self.author); self.db.rollback()
        self.assertEqual((place.status, self.author.aura, self.count(AuraReward), self.count(Notification)), ("pending", 0, 0, 0))
        self.assertTrue(self.client.post("/api/admin/approve_place", json={"place_id": place.id}).json()["rewarded"])

    # ── automatic moderation ────────────────────────────────────────────────

    def test_evidence_counts_people_once_and_judges_age_at_the_time(self):
        now = utcnow()
        posts = [self.post() for _ in range(10)]
        readers = self.people(100)
        self.db.add_all([FeedExposure(post_id=posts[index % 10].id, viewer_id=reader.id) for index, reader in enumerate(readers)])
        puppets = self.people(5)                                                # five accounts view and report all ten posts
        for post in posts:
            self.db.add_all([FeedExposure(post_id=post.id, viewer_id=p.id) for p in puppets])
            self.db.add_all([Report(target_type="post", target_id=post.id, reporter_id=p.id, description="This breaks the community rules") for p in puppets])
        # Three days old today, an hour old when they reported: never evidence.
        late = self.people(4, age_days=3); early = now - timedelta(days=3) + timedelta(hours=1)
        self.db.add_all([Report(target_type="post", target_id=posts[0].id, reporter_id=p.id, description="This breaks the community rules", created_at=early) for p in late])
        self.db.commit()
        with self.session() as db:
            evidence = collect_evidence(db, self.author.id, Policy(), utcnow())
        self.assertEqual((self.count(Report), evidence.reporters, evidence.audience), (54, 5, 105))   # 54 report rows, 5 people
        self.assertIsNone(self.step(utcnow(), Policy()))                        # 4.8% of the audience: below every threshold
        # Reported without a logged view: still part of the audience.
        unseen = self.people(2)
        self.db.add_all([Report(target_type="post", target_id=posts[1].id, reporter_id=p.id, description="This breaks the community rules") for p in unseen]); self.db.commit()
        with self.session() as db:
            evidence = collect_evidence(db, self.author.id, Policy(), utcnow())
        self.assertEqual((evidence.reporters, evidence.audience), (7, 107))

    def test_ladder_needs_new_posts_at_every_step_on_postgres(self):
        crowd = self.people(10); start = utcnow() - timedelta(days=30); hours = lambda h: start + timedelta(hours=h)
        self.author.aura = 40; self.db.commit()
        steps = []
        self.round_of_reports(crowd, at=hours(-2)); steps.append(self.step(hours(0)))
        steps.append(self.step(hours(30)))                                      # nothing new
        self.round_of_reports(crowd, at=hours(31)); steps.append(self.step(hours(32)))
        steps.append(self.step(hours(32 + 6 * 24)))                             # shadowban still running
        released = hours(32 + 7 * 24 + 1); steps.append(self.step(released))
        self.round_of_reports(crowd, at=released + timedelta(hours=1))
        steps.append(self.step(released + timedelta(hours=2)))                  # cooldown
        steps.append(self.step(released + timedelta(hours=25)))
        self.assertEqual(steps, ["warning", None, "ghost_mode", None, "warning", None, "banned"])
        self.db.refresh(self.author); self.db.rollback()
        self.assertEqual((self.author.is_banned, self.author.moderation_status, self.author.aura), (True, "banned", 0))
        self.assertEqual(self.count(ModerationAutoAction), 4)

    def test_simultaneous_evaluations_apply_one_step(self):
        self.round_of_reports(self.people(10))
        def evaluate(_):
            with self.session() as db:
                action = evaluate_user(db, self.author.id, policy=POLICY); db.commit()
                return bool(action)
        self.assertEqual(sorted(self.together(evaluate)), [False] * (WORKERS - 1) + [True])
        self.db.refresh(self.author); self.db.rollback()
        self.assertEqual((self.author.moderation_status, self.count(ModerationAutoAction), self.count(Notification, Notification.kind == "moderation_auto")), ("warning", 1, 1))

    def test_the_ledger_key_alone_stops_a_double_step_when_no_row_lock_is_taken(self):
        # Strip every FOR UPDATE: only the transition key in the ledger is left to decide.
        with patch.object(Select, "with_for_update", lambda self, **kwargs: self):
            for round_number in range(6):
                with self.engine.begin() as conn:
                    conn.exec_driver_sql("TRUNCATE moderation_auto_actions, notifications, reports, feed_exposures CASCADE")
                    conn.execute(text("UPDATE users SET moderation_status = 'active', is_banned = false"))
                self.round_of_reports(self.people(10))
                def evaluate(_):
                    with self.session() as db:
                        action = evaluate_user(db, self.author.id, policy=POLICY); db.commit()
                        return bool(action)
                self.assertEqual(sorted(self.together(evaluate)), [False] * (WORKERS - 1) + [True], f"round {round_number}")
                self.assertEqual((self.count(ModerationAutoAction), self.count(Notification, Notification.user_id == self.author.id)), (1, 1), f"round {round_number}")

    def test_the_engine_locks_the_account_weakly_and_never_waits_for_it(self):
        self.round_of_reports(self.people(10)); statements = []
        def record(conn, cursor, statement, parameters, context, executemany):
            if " FOR " in statement:
                statements.append(" ".join(statement.split()).rsplit(" FOR ", 1)[1])
        event.listen(self.engine, "before_cursor_execute", record)
        try:
            self.assertEqual(self.step(utcnow()), "warning")
        finally:
            event.remove(self.engine, "before_cursor_execute", record)
        self.assertEqual(statements, ["NO KEY UPDATE SKIP LOCKED"])

    def test_a_busy_account_is_skipped_not_waited_for(self):
        self.round_of_reports(self.people(10))
        with self.engine.connect() as holder:
            holder.execute(text("SELECT id FROM users WHERE id = :id FOR UPDATE"), {"id": self.author.id})   # e.g. a vote in flight
            started = utcnow()
            self.assertIsNone(self.step(utcnow()))
            result = run_sweep(self.session, policy=POLICY)
            self.assertLess((utcnow() - started).total_seconds(), 2)
            self.assertEqual((result["checked"], result["failed"], result["applied"]), (1, 0, []))
            holder.rollback()
        self.assertEqual(self.step(utcnow()), "warning")                        # picked up on the next pass

    def test_evaluation_does_not_deadlock_with_votes_and_saves(self):
        # The evaluated author votes on, and saves, an admin's post at the same
        # instant the engine steps them and notifies that admin.
        admin_post = self.post(user_id=self.admin.id)
        crowd = self.people(10)
        failures = []
        for round_number in range(12):
            with self.engine.begin() as conn:
                conn.exec_driver_sql("TRUNCATE moderation_auto_actions, notifications, reports, feed_exposures, votes, bookmarks, lifetime_interactions CASCADE")
                conn.execute(text("UPDATE users SET moderation_status = 'active', is_banned = false"))
            self.round_of_reports(crowd)
            def work(index):
                try:
                    with self.session() as db:
                        if index == 0:
                            evaluate_user(db, self.author.id, policy=POLICY); db.commit()
                        elif index == 1:
                            toggle_vote(db, self.author.id, "post", admin_post.id, 1)
                        else:
                            toggle_bookmark(db, self.author.id, admin_post.id)
                except Exception as error:   # a deadlock surfaces here as an OperationalError
                    failures.append((round_number, index, type(error).__name__, str(error)[:120]))
            self.together(work, workers=3)
        self.assertEqual(failures, [])

    def test_running_the_ladder_by_hand_needs_one_connection_not_two(self):
        self.round_of_reports(self.people(10))
        tight = create_engine(URL, pool_size=1, max_overflow=0, pool_timeout=3)
        try:
            app = FastAPI(); app.include_router(moderation.router)
            def dependency():
                with Session(tight, expire_on_commit=False, autoflush=False) as session:
                    yield session
            app.dependency_overrides[get_db] = dependency
            with TestClient(app) as client:
                client.cookies.set("sheheri_session", issue_token(self.admin.id))
                with patch.object(Policy, "from_settings", classmethod(lambda cls: POLICY)):
                    response = client.post("/api/admin/moderation/run")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual([a["to_status"] for a in response.json()["applied"]], ["warning"])
        finally:
            tight.dispose()

    def test_report_endpoint_and_admin_surface_work_end_to_end(self):
        post = self.post(); crowd = self.people(4)
        quick = Policy(min_views=4, min_reporters=2)
        with patch.object(Policy, "from_settings", classmethod(lambda cls: quick)):
            for person in crowd:
                self.login(person); self.client.post(f"/api/posts/{post.id}/view")
            for person in crowd[:2]:
                self.login(person)
                self.assertEqual(self.client.post("/api/reports", json={"target_type": "post", "target_id": post.id, "description": "This breaks the community rules"}).json(), {"status": "submitted"})
            self.db.refresh(self.author); self.db.rollback()
            self.assertEqual(self.author.moderation_status, "warning")
            self.login(self.admin)
            page = self.client.get("/api/admin/moderation").json()
            self.assertEqual((page["candidates"][0]["status"], page["candidates"][0]["auto"]["reporters"], page["candidates"][0]["auto"]["next_step"], len(page["recent_auto_actions"])), ("warning", 0, None, 1))
            self.assertEqual(self.client.post("/api/admin/moderation/run").json()["applied"], [])
        # A 500-character reason must not overflow notifications.summary VARCHAR(200).
        decided = self.client.post(f"/api/admin/users/{self.author.id}/moderation", json={"action": "banned", "reason": "x" * 500})
        self.assertEqual(decided.json(), {"status": "banned", "changed": True})
        self.assertEqual(self.client.get("/api/feed").json()["posts"], [])     # a banned author's posts are gone from the feed

    # ── Aura ────────────────────────────────────────────────────────────────
    # Race checks with a handful of threads released together. They show that
    # a given interleaving is handled; they are not load or stress tests.

    def test_people_reacting_to_each_other_at_once_do_not_deadlock(self):
        # A votes on and saves B's post while B does the same to A's. With
        # FOR UPDATE on the author rows this deadlocked every single time:
        # each transaction held one author's row, and its foreign-key check
        # (votes.user_id, bookmarks.user_id) needed the other's.
        first, second = self.people(2)
        failures = []
        for round_number in range(8):
            mine, theirs = self.post(user_id=first.id), self.post(user_id=second.id)
            def work(index):
                actor, target = ((first, theirs), (second, mine))[index % 2]
                try:
                    with self.session() as db:
                        if index < 2:
                            toggle_vote(db, actor.id, "post", target.id, 1)
                        else:
                            toggle_bookmark(db, actor.id, target.id, True)
                except Exception as error:   # a deadlock surfaces here as an OperationalError
                    failures.append((round_number, index, type(error).__name__, str(error)[:120]))
            self.together(work, workers=4)
        self.assertEqual(failures, [])
        self.assertEqual((self.count(Vote), self.count(Bookmark), self.count(LifetimeInteraction)), (16, 16, 32))

    def test_people_reporting_each_other_at_once_do_not_deadlock(self):
        first, second = self.people(2)
        failures = []
        for round_number in range(8):
            with self.engine.begin() as conn:
                conn.exec_driver_sql("TRUNCATE reports CASCADE")
            def work(index):
                reporter, reported = ((first, second), (second, first))[index]
                try:
                    with self.session() as db:
                        create_report(db, reporter.id, "user", reported.id, "This account breaks the community rules")
                except Exception as error:
                    failures.append((round_number, index, type(error).__name__, str(error)[:120]))
            self.together(work, workers=2)
        self.assertEqual(failures, [])
        self.assertEqual(self.count(Report), 2)

    def test_account_and_content_rows_are_locked_without_blocking_foreign_keys(self):
        post = self.post(); place = self.place()
        def locks_taken_by(action):
            """The tables row-locked by `action`, in order, with the lock mode sent."""
            taken = []
            def record(conn, cursor, statement, parameters, context, executemany):
                flat = " ".join(statement.split())
                if " FOR " in flat and "pg_advisory" not in flat:
                    taken.append((flat.split(" FROM ")[1].split()[0], flat[flat.rindex(" FOR ") + 1:]))
            event.listen(self.engine, "before_cursor_execute", record)
            try:
                action()
            finally:
                event.remove(self.engine, "before_cursor_execute", record)
            return taken
        def publish():
            publish_aura(self.db, self.author.id); self.db.commit()
        def approve():
            self.login(self.admin)
            self.assertEqual(self.client.post("/api/admin/approve_place", json={"place_id": place.id}).status_code, 200)
        weak = "FOR NO KEY UPDATE"   # serialises writers of the row, does not block a foreign-key check
        # The item first, then its author: the same order everywhere, so two requests cannot wait on each other.
        self.assertEqual(locks_taken_by(lambda: toggle_vote(self.db, self.viewer.id, "post", post.id, 1))[:2], [("posts", weak), ("users", weak)])
        self.assertEqual(locks_taken_by(lambda: toggle_vote(self.db, self.viewer.id, "post", post.id, 1))[:2], [("posts", weak), ("users", weak)])   # a repeat too
        self.assertEqual(locks_taken_by(lambda: toggle_vote(self.db, self.viewer.id, "post", post.id, 0))[:2], [("posts", weak), ("users", weak)])
        self.db.rollback()
        self.assertEqual(locks_taken_by(lambda: toggle_bookmark(self.db, self.viewer.id, post.id, True))[:2], [("posts", weak), ("users", weak)])
        self.assertEqual(locks_taken_by(lambda: create_report(self.db, self.viewer.id, "post", post.id, "This breaks the community rules")), [("posts", weak)])
        self.assertEqual(locks_taken_by(lambda: create_report(self.db, self.viewer.id, "user", self.author.id, "This account breaks the community rules")), [("users", weak)])
        self.assertEqual(locks_taken_by(publish), [("users", weak)])
        approval = locks_taken_by(approve)
        self.assertEqual(approval[:2], [("places", "FOR UPDATE"), ("users", weak)])
        self.assertEqual({mode for table, mode in approval if table == "users"}, {weak})

    def test_vote_reward_and_ledger_rules_are_enforced_by_the_database(self):
        post = self.post(); place = self.place(status="approved")
        toggle_vote(self.db, self.viewer.id, "post", post.id, 1)
        publish_aura(self.db, self.author.id); self.db.commit()
        snapshot = self.db.scalar(select(AuraSnapshot).where(AuraSnapshot.user_id == self.author.id))
        values = {"post": post.id, "place": place.id, "author": self.author.id, "viewer": self.viewer.id, "admin": self.admin.id, "bucket": snapshot.bucket}
        refused = {
            "a vote of +2": "INSERT INTO votes (id, target_type, target_id, user_id, net_addition, created_at) VALUES ('vte_bad', 'post', :post, :admin, 2, now())",
            "a vote of 0": "INSERT INTO votes (id, target_type, target_id, user_id, net_addition, created_at) VALUES ('vte_bad', 'post', :post, :admin, 0, now())",
            "a second vote by the same person": "INSERT INTO votes (id, target_type, target_id, user_id, net_addition, created_at) VALUES ('vte_bad', 'post', :post, :viewer, -1, now())",
            "a second receipt for the same first reaction": "INSERT INTO lifetime_interactions (id, actor_id, recipient_id, target_type, target_id, channel, kind) VALUES ('lti_bad', :viewer, :author, 'post', :post, 'vote', 'dislikes')",
            "a receipt for one's own post": "INSERT INTO lifetime_interactions (id, actor_id, recipient_id, target_type, target_id, channel, kind) VALUES ('lti_bad', :author, :author, 'post', :post, 'vote', 'likes')",
            "a save receipt filed as a like": "INSERT INTO lifetime_interactions (id, actor_id, recipient_id, target_type, target_id, channel, kind) VALUES ('lti_bad', :admin, :author, 'post', :post, 'save', 'likes')",
            "a negative reward": "INSERT INTO aura_rewards (reward_id, place_id, user_id, amount, created_at) VALUES ('rwd_bad', :place, :author, -100, now())",
            "a penalty of zero": "INSERT INTO aura_penalties (penalty_id, user_id, target_type, target_id, amount, reason) VALUES ('pen_bad', :author, 'post', :post, 0, 'x')",
            "a second snapshot for one interval and slot": "INSERT INTO aura_snapshots (id, user_id, policy_version, bucket, slot, raw_aura, display_aura, payload) VALUES ('asp_bad', :author, 'karma-v2.1', :bucket, 'batch', 0, 0, '{}')",
            "a negative published score": "INSERT INTO aura_snapshots (id, user_id, policy_version, bucket, slot, raw_aura, display_aura, payload) VALUES ('asp_bad', :author, 'karma-v2.1', 1, 'batch', -5, -5, '{}')",
        }
        for what, statement in refused.items():
            with self.assertRaises(IntegrityError, msg=what):
                with self.engine.begin() as conn:
                    conn.execute(text(statement), values)
        with self.engine.begin() as conn:   # and a second reward for one place
            conn.execute(text("INSERT INTO aura_rewards (reward_id, place_id, user_id, amount, created_at) VALUES ('rwd_one', :place, :author, 100, now())"), values)
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as conn:
                conn.execute(text("INSERT INTO aura_rewards (reward_id, place_id, user_id, amount, created_at) VALUES ('rwd_two', :place, :author, 100, now())"), values)

    def test_publishers_racing_on_one_profile_publish_once(self):
        post = self.post()
        for person in self.people(5):
            toggle_vote(self.db, person.id, "post", post.id, 1)
        now = utcnow()
        def publish_at(moment):
            def work(index):
                with self.session() as db:
                    snapshot = publish_aura(db, self.author.id, now=moment); db.commit()
                    return snapshot.id
            return work
        mine = (AuraSnapshot.user_id == self.author.id,)
        first = set(self.together(publish_at(now), workers=8))
        self.assertEqual((len(first), self.count(AuraSnapshot, *mine), self.count(AuraHistory)), (1, 1, 1))
        # The next interval, again from eight sides at once: the same row carried forward once.
        second = set(self.together(publish_at(now + timedelta(seconds=PUBLISH_SECONDS)), workers=8))
        self.assertEqual((second, self.count(AuraSnapshot, *mine), self.count(AuraHistory)), (first, 1, 1))
        self.db.rollback()
        self.assertEqual(self.db.get(User, self.author.id, populate_existing=True).aura, 5)

    def test_a_stuck_transaction_delays_one_profile_not_the_whole_batch(self):
        import app.aura_worker as worker
        outcome = {}
        def batch():
            with patch.object(worker, "LOCK_WAIT_SECONDS", 1):
                outcome["result"] = run_batch(self.session)
        with self.engine.connect() as holder:
            holder.execute(text("SELECT id FROM users WHERE id = :id FOR UPDATE"), {"id": self.author.id})   # left open by somebody
            runner = threading.Thread(target=batch)
            try:
                with self.assertLogs("sheheri.aura", level="ERROR") as logs:
                    runner.start(); runner.join(timeout=20)
                waiting = runner.is_alive()
            finally:
                holder.rollback(); runner.join(timeout=30)   # never leave the suite hanging on the held row
        self.assertFalse(waiting, "the batch was still waiting behind the held row after 20 seconds")
        result = outcome["result"]
        self.assertEqual((result["handled"], result["failed_ids"]), (2, [self.author.id]))
        self.assertIn("lock timeout", "\n".join(logs.output))
        self.assertEqual(run_batch(self.session, only=result["failed_ids"]), {"handled": 1, "failed": 0, "failed_ids": []})
        self.assertEqual(self.count(AuraSnapshot), 3)
        with self.session() as db:   # the limit applied to those transactions only
            self.assertEqual(db.execute(text("SHOW lock_timeout")).scalar(), "0")

    def test_an_unchanged_score_is_carried_forward_on_postgres(self):
        # The stored payload comes back from a PostgreSQL json column equal to
        # what was computed, fractions included, or every interval would look
        # like a change and store a new row.
        post = self.post(); fans = self.people(5)
        for fan in fans:
            toggle_vote(self.db, fan.id, "post", post.id, 1)
        toggle_bookmark(self.db, fans[0].id, post.id, True)
        now = utcnow()
        self.assertEqual(run_batch(self.session, now=now)["failed"], 0)
        profiles = self.count(User)
        self.assertEqual(self.count(AuraSnapshot), profiles)
        for step in range(1, 4):
            self.assertEqual(run_batch(self.session, now=now + timedelta(seconds=PUBLISH_SECONDS * step))["failed"], 0)
        self.assertEqual((self.count(AuraSnapshot), self.count(AuraHistory)), (profiles, 1))
        with self.session() as db:
            snapshot = latest_snapshot(db, self.author.id)
            bucket = int(now.replace(tzinfo=timezone.utc).timestamp()) // PUBLISH_SECONDS * PUBLISH_SECONDS
            self.assertEqual((snapshot.bucket, snapshot.payload["snapshot_bucket"], snapshot.display_aura), (bucket + 3 * PUBLISH_SECONDS, bucket, 10))
            self.assertAlmostEqual(snapshot.payload["discussion_aura"], 11.699250014423123)

    def test_votes_arriving_while_a_profile_is_published_are_all_kept(self):
        post = self.post(); fans = self.people(7)
        def work(index):
            with self.session() as db:
                if index == 0:
                    publish_aura(db, self.author.id); db.commit()
                else:
                    toggle_vote(db, fans[index - 1].id, "post", post.id, 1)
        self.together(work, workers=8)
        self.db.rollback()
        self.assertEqual((self.count(Vote), self.count(LifetimeInteraction), self.db.get(Post, post.id, populate_existing=True).vote_score), (7, 7, 7))
        with self.session() as db:
            row = reputation_inputs(db, db.get(User, self.author.id), utcnow())["breakdown"][0]
        self.assertEqual((row["voters"], row["upvotes"]), (7, 7.0))

    def test_two_moderators_removing_one_item_at_once_penalise_it_once(self):
        post = self.post(); reporters = self.people(2)
        second_admin = self.people(1, is_admin=True)[0]
        for reporter in reporters:
            create_report(self.db, reporter.id, "post", post.id, "This breaks the community rules")
        reports = self.db.scalars(select(Report.id).where(Report.target_id == post.id)).all()
        moderators = [self.admin.id, second_admin.id]
        def work(index):
            with self.session() as db:
                return handle_report_action(db, moderators[index], reports[index], "delete_content", "Reviewed: breaks the community rules")["status"]
        self.assertEqual(self.together(work, workers=2), ["delete_content", "delete_content"])
        self.assertEqual(self.count(AuraPenalty), 1)
        with self.session() as db:
            self.assertEqual(reputation_inputs(db, db.get(User, self.author.id), utcnow())["moderation_penalty"], 10)

    def test_the_penalty_key_alone_allows_one_charge_when_no_row_lock_is_taken(self):
        # Strip every row lock: only the key in aura_penalties is left to decide. "Look, then insert"
        # would let both moderators insert, and the second would fail on the primary key.
        second_admin = self.people(1, is_admin=True)[0]
        moderators = [self.admin.id, second_admin.id]
        reporters = self.people(2)
        with patch.object(Select, "with_for_update", lambda self, **kwargs: self):
            for round_number in range(6):
                post = self.post()
                for reporter in reporters:
                    create_report(self.db, reporter.id, "post", post.id, "This breaks the community rules")
                reports = self.db.scalars(select(Report.id).where(Report.target_id == post.id)).all()
                def work(index):
                    with self.session() as db:
                        return handle_report_action(db, moderators[index], reports[index], "delete_content", "Reviewed: breaks the community rules")["status"]
                self.assertEqual(self.together(work, workers=2), ["delete_content", "delete_content"], f"round {round_number}")
                self.assertEqual(self.count(AuraPenalty, AuraPenalty.target_id == post.id), 1, f"round {round_number}")

    def test_backfill_preview_changes_nothing_and_apply_is_repeatable(self):
        post = self.post(); voters = self.people(4)
        self.db.add_all([Vote(user_id=voter.id, target_type="post", target_id=post.id, net_addition=1) for voter in voters])
        self.db.add(Bookmark(user_id=voters[0].id, post_id=post.id))
        self.author.aura = 500; self.db.commit()
        with self.session() as db:
            preview = next(row for row in backfill(db) if row["user_id"] == self.author.id)
        self.assertEqual((preview["before"], preview["after"], preview["interactions"]), (500, 10, {"likes": 4, "dislikes": 0, "bookmarks": 1}))   # 8 for four likes, plus the quarter a save may add
        self.db.rollback()
        self.assertEqual((self.db.get(User, self.author.id, populate_existing=True).aura, self.count(LifetimeInteraction), self.count(AuraSnapshot), self.count(AuraHistory)), (500, 0, 0, 0))
        for _ in range(2):
            with self.session() as db:
                backfill(db, apply=True)
        self.db.rollback()
        self.assertEqual((self.db.get(User, self.author.id, populate_existing=True).aura, self.count(LifetimeInteraction)), (10, 5))

    def test_the_backfill_never_holds_more_than_one_account_row(self):
        import app.migrate_lifetime_aura as tool
        post = self.post()
        self.db.add(Vote(user_id=self.viewer.id, target_type="post", target_id=post.id, net_addition=1)); self.db.commit()
        held_elsewhere = []
        real = tool.import_existing
        def watched(session, user_id):
            real(session, user_id)
            with self.engine.connect() as other:   # what a request for any other account would find at this moment
                free = other.execute(text("SELECT id FROM users WHERE id <> :busy FOR NO KEY UPDATE SKIP LOCKED"), {"busy": user_id}).scalars().all()
                other.rollback()
            held_elsewhere.append(2 - len(free))
        with patch.object(tool, "import_existing", watched):
            with self.session() as db:
                tool.migrate(db)
            with self.session() as db:
                tool.migrate(db, apply=True)
        self.assertEqual(held_elsewhere, [0] * 6)   # three profiles, preview and apply
        self.assertEqual(self.count(LifetimeInteraction), 1)

    def test_rows_held_by_a_long_transaction_end_the_pass_instead_of_stalling_it(self):
        import app.aura_worker as worker
        self.people(17)   # twenty profiles
        outcome = {}
        def batch():
            with patch.object(worker, "LOCK_WAIT_SECONDS", 1):
                try:
                    outcome["result"] = run_batch(self.session)
                except Exception as error:
                    outcome["error"] = error
        with self.engine.connect() as holder:
            holder.execute(text("SELECT id FROM users FOR UPDATE"))   # a maintenance script holding every account row
            runner = threading.Thread(target=batch); started = utcnow()
            try:
                with self.assertLogs("sheheri.aura", level="ERROR") as logs:
                    runner.start(); runner.join(timeout=40)
                waiting, took = runner.is_alive(), (utcnow() - started).total_seconds()
            finally:
                holder.rollback(); runner.join(timeout=60)
        self.assertFalse(waiting, "the batch was still running after 40 seconds")
        self.assertIsInstance(outcome.get("error"), worker.DatabaseBusy)
        self.assertLess(took, 14)                                      # five one-second waits, not twenty
        self.assertEqual((len(logs.output), "\n".join(logs.output).count("Traceback")), (worker.HEALTH_CHECK_EVERY, 0))
        self.assertEqual(self.count(AuraSnapshot), 0)
        self.assertEqual(run_batch(self.session)["failed"], 0)         # and it publishes normally once the rows are free

    def test_migration_007_refuses_rows_that_break_its_rules_and_changes_nothing(self):
        script = (Path(migrate.__file__).resolve().parents[1] / "migrations" / "007_aura_integrity.sql").read_text(encoding="utf-8-sig")
        post = self.post()
        constraints = "SELECT count(*) FROM pg_constraint WHERE conname IN ('ck_vote_value', 'ck_aura_reward_nonnegative')"
        with self.engine.connect() as conn:
            outer = conn.begin()
            try:
                # The table as it was before 007: no rule yet, and one bad row already in it.
                conn.exec_driver_sql("ALTER TABLE votes DROP CONSTRAINT ck_vote_value")
                conn.exec_driver_sql("ALTER TABLE aura_rewards DROP CONSTRAINT ck_aura_reward_nonnegative")
                conn.exec_driver_sql("DROP INDEX ix_aura_snapshots_user_latest")
                conn.execute(text("INSERT INTO votes (id, target_type, target_id, user_id, net_addition, created_at) VALUES ('vte_old', 'post', :post, :actor, 4, now())"), {"post": post.id, "actor": self.viewer.id})
                attempt = conn.begin_nested()
                with self.assertRaises(DBAPIError) as refused:
                    conn.exec_driver_sql(script)
                attempt.rollback()
                self.assertIn("007 stopped and changed nothing: 1 vote row(s) hold a value other than -1 or +1, and 0 reward row(s)", str(refused.exception))
                self.assertEqual(conn.execute(text(constraints)).scalar(), 0)
                self.assertEqual(conn.execute(text("SELECT net_addition FROM votes WHERE id = 'vte_old'")).scalar(), 4)   # not rewritten, not deleted
                # Once the row has been dealt with by hand, the same file goes through, and twice is fine.
                conn.execute(text("DELETE FROM votes WHERE id = 'vte_old'"))
                conn.exec_driver_sql(script); conn.exec_driver_sql(script)
                self.assertEqual(conn.execute(text(constraints)).scalar(), 2)
                self.assertEqual(conn.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_aura_snapshots_user_latest'")).scalar(), 1)
            finally:
                outer.rollback()   # leave the shared schema exactly as the other tests expect it

    def test_migration_007_gives_up_instead_of_queueing_behind_a_busy_table(self):
        script = (Path(migrate.__file__).resolve().parents[1] / "migrations" / "007_aura_integrity.sql").read_text(encoding="utf-8-sig")
        constraints = "SELECT count(*) FROM pg_constraint WHERE conname IN ('ck_vote_value', 'ck_aura_reward_nonnegative')"
        undo = "ALTER TABLE votes DROP CONSTRAINT IF EXISTS ck_vote_value; ALTER TABLE aura_rewards DROP CONSTRAINT IF EXISTS ck_aura_reward_nonnegative"
        with self.engine.begin() as conn:
            conn.exec_driver_sql(undo)             # the schema as it is before 007
        try:
            with self.engine.connect() as reader:
                reader.execute(text("SELECT count(*) FROM votes"))   # an open transaction that has read the table
                started = utcnow()
                with self.assertRaises(DBAPIError) as refused:
                    with self.engine.begin() as conn:
                        conn.exec_driver_sql(script)
                took = (utcnow() - started).total_seconds()
                self.assertIn("lock timeout", str(refused.exception))
                self.assertTrue(4 <= took < 15, took)
                # While 007 waited and after it gave up, the table stayed usable and nothing of 007 was kept.
                with self.engine.connect() as other:
                    self.assertEqual(other.execute(text("SELECT count(*) FROM votes")).scalar(), 0)
                    self.assertEqual(other.execute(text(constraints)).scalar(), 0)
                reader.rollback()
        finally:
            with self.engine.begin() as conn:      # restore the schema the other tests expect
                conn.exec_driver_sql(script)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(constraints)).scalar(), 2)

    def test_the_latest_snapshot_is_read_through_its_index(self):
        with self.engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO aura_snapshots (id, user_id, policy_version, bucket, slot, raw_aura, display_aura, payload, created_at)
                SELECT 'asp_bulk_' || g, CASE WHEN g % 4 = 0 THEN :author ELSE :viewer END, 'karma-v2.1', g * 900, 'batch', 0, 0, '{"discussion_aura": 0}',
                       (now() AT TIME ZONE 'utc') - make_interval(mins => g)
                FROM generate_series(1, 20000) AS g
            """), {"author": self.author.id, "viewer": self.viewer.id})
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql("ANALYZE aura_snapshots")
        self.login(self.author)
        plan, body = self.plan_of("FROM aura_snapshots", lambda: self.client.get(f"/api/users/{self.author.id}"))
        self.assertIn("ix_aura_snapshots_user_latest", plan)
        self.assertNotIn("Sort", plan)
        self.assertEqual(body["aura_status"]["policy_version"], "karma-v2.1")

    # ── found by the stress test (100,000 people, 300,000 posts) ────────────

    def test_every_connection_of_the_app_runs_without_jit(self):
        # JIT compiled a dense-city feed for longer than the feed ran (3.4 s against 0.64 s).
        engine = create_engine(URL, pool_size=1, max_overflow=0)
        event.listen(engine, "connect", tune_postgres_session)
        try:
            for _ in range(2):                                   # a new connection, then the same one back from the pool
                with engine.connect() as conn:
                    self.assertEqual(conn.exec_driver_sql("SHOW jit").scalar(), "off")
                    conn.rollback()                              # a rollback does not undo it
                    self.assertEqual(conn.exec_driver_sql("SHOW jit").scalar(), "off")
        finally:
            engine.dispose()

    def test_newest_first_in_a_circle_gives_the_pages_of_the_unbounded_query(self):
        # The day, then the week, before the newest post are read first. Whatever
        # the mix of ages (ties included), the pages must be exactly the same.
        now = utcnow()
        hours = (1, 2, 2, 2, 2, 30, 50, 70, 100, 130, 200, 400, 700, 1000)
        expected = {self.post(300, 20 * index, created_at=now - timedelta(hours=h)).id for index, h in enumerate(hours)}
        self.post(5000, 0)                                       # outside the circle
        def pages():
            found, cursor = [], ""
            for _ in hours:                                      # never more pages than posts
                body = self.client.get(f"/api/feed?user_lat={LAT}&user_lng={LNG}&radius_m=1000&limit=2" + cursor).json()
                found.append([p["id"] for p in body["posts"]])
                if not body["next_cursor"]:
                    break
                cursor = "&cursor=" + body["next_cursor"]
            return found
        windowed = pages()
        with patch("app.services.feed.FRESH_WINDOWS", ()):
            unbounded = pages()
        self.assertEqual(windowed, unbounded)
        self.assertEqual({i for page in windowed for i in page}, expected)
        self.assertEqual(sum(len(page) for page in windowed), len(hours))

    def test_the_feed_count_stops_at_the_cap_without_reading_the_whole_circle(self):
        # Counting every post in a dense circle took longer than the page. The
        # count now stops at COUNT_CAP, through an index scan that can stop there
        # (a bitmap scan reads the whole circle first), and only for the count.
        self.bulk_posts(3000)
        captured = []
        def record(conn, cursor, statement, parameters, context, executemany):
            captured.append((statement, parameters))
        event.listen(self.engine, "before_cursor_execute", record)
        try:
            with patch("app.services.feed.COUNT_CAP", 500):
                page = self.client.get(f"/api/feed?user_lat={LAT}&user_lng={LNG}&radius_m=10000&limit=12").json()
        finally:
            event.remove(self.engine, "before_cursor_execute", record)
        self.assertEqual((page["stats"]["total_posts"], page["stats"]["total_posts_capped"], len(page["posts"])), (500, True, 12))
        statements = [statement for statement, _ in captured]
        count_at = next(i for i, statement in enumerate(statements) if "count(*)" in statement.lower())
        self.assertIn("enable_bitmapscan = off", statements[count_at - 1])
        self.assertIn("enable_bitmapscan TO DEFAULT", statements[count_at + 1])     # the page query plans as before
        statement, parameters = captured[count_at]
        with self.engine.connect() as conn, conn.begin():
            conn.exec_driver_sql("SET LOCAL enable_bitmapscan = off")
            plan = "\n".join(row[0] for row in conn.exec_driver_sql("EXPLAIN " + statement, parameters))
        self.assertIn("ix_posts_location_gist", plan); self.assertNotIn("Bitmap", plan); self.assertNotIn("Seq Scan on posts", plan)

    def test_a_search_is_counted_through_the_trigram_index(self):
        # The feed's count switches bitmap scans off (right for a circle), but a
        # GIN index can only be read through one: every search was counted by
        # reading all posts (0.37 s at 300,000 posts for a word in none of them).
        self.bulk_posts(5000)
        captured = []
        def record(conn, cursor, statement, parameters, context, executemany):
            captured.append((statement, parameters))
        event.listen(self.engine, "before_cursor_execute", record)
        try:
            page = self.client.get("/api/feed?search=zzqqxx&limit=12").json()
        finally:
            event.remove(self.engine, "before_cursor_execute", record)
        self.assertEqual(page["posts"], [])
        statements = [statement for statement, _ in captured]
        count_at = next(i for i, statement in enumerate(statements) if "count(*)" in statement.lower())
        self.assertNotIn("enable_bitmapscan = off", statements[count_at - 1])
        statement, parameters = captured[count_at]
        with self.engine.connect() as conn:
            plan = "\n".join(row[0] for row in conn.exec_driver_sql("EXPLAIN " + statement, parameters))
        self.assertIn("ix_posts_search_trgm", plan); self.assertNotIn("Seq Scan on posts", plan)

    def test_comments_arriving_together_are_all_counted(self):
        # Each request read comment_count and wrote it back plus one, so comments
        # sent at the same moment overwrote each other (142 of 164 lost in a storm).
        post = self.post(); crowd = self.people(WORKERS)
        clients = []
        for person in crowd:
            client = TestClient(self.client.app); client.cookies.set("sheheri_session", issue_token(person.id)); clients.append(client)
        try:
            codes = self.together(lambda index: clients[index].post(f"/api/posts/{post.id}/comments", json={"content": f"Same moment, voice {index}"}).status_code)
        finally:
            for client in clients:
                client.close()
        self.assertEqual(codes, [200] * WORKERS)
        self.db.refresh(post); self.db.rollback()
        self.assertEqual((post.comment_count, self.count(Comment, Comment.post_id == post.id)), (WORKERS, WORKERS))

    def test_poll_votes_arriving_together_keep_every_count_exact(self):
        # Option counts were read and written back in Python and drifted under
        # load, and a double tap could hit the one-vote-per-person key.
        post = self.post(); crowd = self.people(WORKERS)
        poll = Poll(post_id=post.id, question="Best chai on campus?", options=[PollOption(label="Kulhad"), PollOption(label="Masala")])
        self.db.add(poll); self.db.commit()
        first, second = poll.options
        failures = []
        def run(choose, who=lambda index: crowd[index]):
            def work(index):
                try:
                    with self.session() as db:
                        cast_poll_vote(db, who(index).id, poll.id, choose(index).id)
                except Exception as error:
                    failures.append((type(error).__name__, str(error)[:120]))
            self.together(work)
        run(lambda index: (first, second)[index % 2])                         # everyone at once
        run(lambda index: (second, first)[index % 2])                         # everyone changes their mind at once
        run(lambda index: first, who=lambda index: crowd[index // 2])         # double taps: two identical votes each
        self.assertEqual(failures, [])
        with self.session() as db:
            counts = dict(db.execute(select(PollOption.id, PollOption.vote_count).where(PollOption.poll_id == poll.id)).all())
            stored = dict(db.execute(select(PollVote.option_id, func.count()).where(PollVote.poll_id == poll.id).group_by(PollVote.option_id)).all())
        self.assertEqual(counts, {first.id: stored.get(first.id, 0), second.id: stored.get(second.id, 0)})
        self.assertEqual(sum(counts.values()), WORKERS)

    def test_a_double_tap_on_block_flips_twice_without_an_error(self):
        target = self.people(1)[0]
        failures, rounds = [], []
        for round_number in range(6):
            def work(_):
                try:
                    with self.session() as db:
                        return toggle_block(db, self.viewer.id, target.id)["blocked"]
                except Exception as error:                       # two inserts into the unique key: a server error
                    failures.append((round_number, type(error).__name__, str(error)[:120]))
            rounds.append(sorted(map(str, self.together(work, workers=2))))
        self.assertEqual(failures, [])
        self.assertEqual(rounds, [["False", "True"]] * 6)
        self.assertEqual(self.count(Block), 1)

    def test_two_people_opening_the_same_conversation_at_once_share_one(self):
        other = self.people(1)[0]
        failures = []
        for round_number in range(6):
            with self.engine.begin() as conn:
                conn.exec_driver_sql("TRUNCATE conversations CASCADE")
            def work(index):
                try:
                    with self.session() as db:
                        pair = (self.viewer.id, other.id) if index % 2 else (other.id, self.viewer.id)
                        return get_or_create_conversation(db, *pair).id
                except Exception as error:
                    failures.append((round_number, type(error).__name__, str(error)[:120]))
            self.assertEqual(len(set(self.together(work, workers=4))), 1, f"round {round_number}")
        self.assertEqual(failures, [])
        self.assertEqual(self.count(Conversation), 1)

    def test_an_alias_taken_by_someone_else_in_the_same_instant_is_refused_not_a_server_error(self):
        rival = self.people(1)[0]
        taken = []
        def take_it_first(conn, cursor, statement, parameters, context, executemany):
            # Between this request's check and its write, another request takes the alias.
            if statement.startswith("UPDATE users SET anonymous_name") and not taken:
                taken.append(True)
                with self.engine.begin() as other:
                    other.execute(text("UPDATE users SET anonymous_name = 'river_song_7' WHERE id = :id"), {"id": rival.id})
        event.listen(self.engine, "before_cursor_execute", take_it_first)
        try:
            response = self.client.patch("/api/users/me", json={"anonymous_name": "river_song_7"})
        finally:
            event.remove(self.engine, "before_cursor_execute", take_it_first)
        self.assertTrue(taken)
        self.assertEqual((response.status_code, response.json()["detail"]), (409, "That alias is already taken. Choose another one."))
        with self.session() as db:
            self.assertEqual(db.get(User, self.viewer.id).anonymous_name, "paper_plane")

    def test_a_burst_bigger_than_the_thread_pool_does_not_wait_on_itself(self):
        # The same-second upvote burst in miniature: 4 threads, 3 connections and
        # 24 people voting on one post at once, through the real session
        # dependency. A request that kept its connection while it queued for a
        # thread blocked the others until the pool timeout (then answered 500).
        import asyncio
        import anyio
        import httpx
        from sqlalchemy.orm import sessionmaker
        from app import database
        post = self.post(); crowd = self.people(24)
        engine = create_engine(URL, pool_size=3, max_overflow=0, pool_timeout=5)
        api = FastAPI(); api.state.limiter = limiter
        api.include_router(posts.router)
        async def burst():
            anyio.to_thread.current_default_thread_limiter().total_tokens = 4
            transport = httpx.ASGITransport(app=api, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://sheheri.test") as client:
                async def vote(person):
                    response = await client.post("/api/votes", json={"target_type": "post", "target_id": post.id, "value": 1},
                                                 headers={"Cookie": f"sheheri_session={issue_token(person.id)}"})
                    return response.status_code
                started = time.monotonic()
                codes = await asyncio.gather(*(vote(person) for person in crowd))
                return codes, time.monotonic() - started
        try:
            with patch.object(database, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)):
                codes, seconds = anyio.run(burst)
        finally:
            engine.dispose()
        self.assertEqual(codes, [200] * 24)
        self.assertLess(seconds, 5)                               # inside a single pool timeout
        self.db.refresh(post); self.db.rollback()
        self.assertEqual((post.vote_score, self.count(Vote)), (24, 24))

    def test_a_nul_character_is_removed_or_refused_never_a_server_error(self):
        # PostgreSQL cannot store NUL in text. Fuzzing found a profile edit that
        # answered 500 for it; any text field or search could do the same. Text
        # people write is now cleaned of it (text_rules, round 3); anything else
        # that reaches the database with one is refused as bad input.
        self.client.app.add_exception_handler(DataError, refuse_unstorable_input)
        edit = self.client.patch("/api/users/me", json={"bio": "chai\u0000time"})
        search = self.client.get("/api/feed", params={"search": "chai\x00"})
        posted = self.client.post("/api/posts", json={"title": "Chai\u0000", "content": "A post with a NUL character in its title.", "place": "Campus", "category": "Campus"})
        with self.assertLogs("sheheri", level="WARNING"):
            place = self.client.get("/api/feed", params={"place": "chai\x00"})
        self.assertEqual((edit.status_code, search.status_code, posted.status_code, place.status_code), (200, 200, 422, 422))
        with self.session() as db:
            self.assertEqual(db.get(User, self.viewer.id).bio, "chaitime")
        self.assertEqual(self.count(Post), 0)

    def test_a_repeated_vote_save_or_report_frees_the_rows_at_once(self):
        # Asking again for what is already so changes nothing. The transaction
        # used to stay open, holding the post's and the author's row locks, until
        # the request ended, and under a burst every other voter queued behind it.
        post = self.post()
        repeats = (lambda db: toggle_vote(db, self.viewer.id, "post", post.id, 1),
                   lambda db: toggle_bookmark(db, self.viewer.id, post.id, True),
                   lambda db: create_report(db, self.viewer.id, "post", post.id, "This breaks the community rules"))
        for action in repeats:
            with self.session() as db:
                action(db)                                       # the first time: a change, committed
        for action in repeats:
            with self.session() as db:
                action(db)                                       # again: nothing to change; this session stays open
                with self.engine.connect() as other:
                    other.execute(text("SELECT id FROM posts WHERE id = :id FOR UPDATE NOWAIT"), {"id": post.id})
                    other.execute(text("SELECT id FROM users WHERE id = :id FOR UPDATE NOWAIT"), {"id": self.author.id})
                    other.rollback()
        self.assertEqual((self.count(Vote), self.count(Bookmark), self.count(Report)), (1, 1, 1))

    # ── SOS ─────────────────────────────────────────────────────────────────

    def test_sos_reaches_opted_in_people_within_500_metres_only(self):
        inside, outside, silent = self.people(3)
        for person, metres, opt_in in ((inside, 499, True), (outside, 501, True), (silent, 100, False)):
            spot = self.at(metres, 135)
            self.db.add(EmergencyPresence(user_id=person.id, location=point_text(spot["latitude"], spot["longitude"]), opt_in=opt_in, **spot))
            self.db.add(PushSubscription(endpoint_hash=f"{person.id:0>64}"[-64:], user_id=person.id, subscription={}))
        self.db.add(SmsBinding(sender_digest=sos.sender_digest("+919999999999"), user_id=self.author.id)); self.db.commit()
        payload = SmsPayload(provider_message_id="gateway-1", sender="+919999999999", text=f"SOS {self.author.id} {LAT} {LNG}")
        with self.session() as db:
            event_row, created = sos.ingest_sms(db, payload)
        with self.session() as db:
            again, repeated = sos.ingest_sms(db, payload)
        self.assertEqual((created, repeated, again.id), (True, False, event_row.id))
        recipients = set(self.db.scalars(select(PushSubscription.user_id).join(PushOutbox, PushOutbox.endpoint_hash == PushSubscription.endpoint_hash))); self.db.rollback()
        self.assertEqual(recipients, {inside.id})

    # ── round 3: integrity check, migration 010, timeouts, account deletion ─

    def api_post(self, author, **values):
        self.login(author)
        body = dict(title="Chai near the gate", content="Who else is at the tea stall right now?", place="Main gate", category="Food", **self.at(300, 45))
        body.update(values)
        response = self.client.post("/api/posts", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["post"]

    def integrity(self):
        from app import db_check
        with self.engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            results = db_check.run_checks(conn, out=lambda *_: None)
            conn.rollback()
        return {name: count for name, count in results.items() if count}

    def test_the_integrity_check_passes_on_real_activity_and_repairs_a_broken_counter(self):
        from app import db_check
        post = self.api_post(self.author)
        self.login(self.viewer)
        self.client.post(f"/api/posts/{post['id']}/comments", json={"content": "Main bhi aa raha hoon"})
        self.client.post("/api/votes", json={"target_type": "post", "target_id": post["id"], "value": 1})
        self.client.post("/api/bookmarks", json={"post_id": post["id"], "saved": True})
        self.assertEqual(self.integrity(), {})
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE posts SET comment_count = 7, vote_score = -3 WHERE id = :id"), {"id": post["id"]})
        self.assertEqual(set(self.integrity()), {"posts.comment_count equals its comments that are not deleted", "posts.vote_score equals the sum of its votes"})
        with self.engine.begin() as conn:
            fixed = db_check.repair_counters(conn, out=lambda *_: None)
        self.assertEqual((fixed["posts.comment_count"], fixed["posts.vote_score"]), (1, 1))
        self.assertEqual(self.integrity(), {})

    def test_a_missing_unique_key_is_reported_by_the_check_and_the_migration_tool(self):
        # A database created by an older version of the code can lack a unique
        # key the race fixes rely on; the read-only tools now say so.
        from app import db_check
        with self.engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE bookmarks DROP CONSTRAINT uq_bookmark_user_post")
        try:
            with self.engine.connect() as conn:
                self.assertEqual(db_check.missing_unique_keys(conn), ["bookmarks (user_id, post_id)"])
                self.assertIn("unique key bookmarks (user_id, post_id) is missing (see python -m app.db_check)", migrate.schema_report(conn))
        finally:
            with self.engine.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE bookmarks ADD CONSTRAINT uq_bookmark_user_post UNIQUE (user_id, post_id)")

    def test_migration_010_normalizes_text_recounts_comments_and_indexes_search(self):
        import unicodedata
        from app.services.feed import SEARCH_TEXT, like_pattern
        typed = "\u095b\u093e\u092f\u0915\u093e kulhad chai"            # a nukta letter, precomposed
        post = self.post(title=typed)                                       # stored as it came, before round 3
        self.db.add(Comment(post_id=post.id, user_id=self.viewer.id, content="removed", is_deleted=True)); self.db.commit()
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE posts SET comment_count = 1 WHERE id = :id"), {"id": post.id})
        sql = (Path(migrate.__file__).resolve().parents[1] / "migrations" / "010_receipts_search_and_aliases.sql").read_text(encoding="utf-8-sig")
        with self.engine.begin() as conn:
            conn.exec_driver_sql(sql)
            conn.exec_driver_sql(sql)                                       # can run twice
        with self.engine.connect() as conn:
            title, count = conn.execute(text("SELECT title, comment_count FROM posts WHERE id = :id"), {"id": post.id}).one()
            self.assertEqual((title, count), (unicodedata.normalize("NFC", typed), 0))
            conn.exec_driver_sql("SET enable_seqscan = off")
            query = select(Post.id).where(SEARCH_TEXT.like(like_pattern("kulhad"), escape="\\"))
            plan = "\n".join(conn.execute(text("EXPLAIN " + str(query.compile(conn, compile_kwargs={"literal_binds": True})))).scalars())
            self.assertIn("ix_posts_search_trgm", plan)
            self.assertEqual(conn.execute(query).scalars().all(), [post.id])

    def test_every_connection_runs_with_statement_and_idle_timeouts(self):
        engine = create_engine(URL)
        event.listen(engine, "connect", tune_postgres_session)
        try:
            with engine.connect() as conn:
                self.assertEqual(conn.exec_driver_sql("SHOW statement_timeout").scalar(), "15s")
                self.assertEqual(conn.exec_driver_sql("SHOW idle_in_transaction_session_timeout").scalar(), "1min")
        finally:
            engine.dispose()

    def test_deleting_an_account_keeps_the_database_consistent(self):
        theirs = self.api_post(self.viewer)
        mine = self.api_post(self.author, poll_question="Chai ya coffee?", poll_options=["Chai", "Coffee"])
        self.login(self.author)
        self.client.post(f"/api/posts/{theirs['id']}/comments", json={"content": "Count me in please"})
        self.client.post("/api/bookmarks", json={"post_id": theirs["id"], "saved": True})
        self.client.post("/api/votes", json={"target_type": "post", "target_id": theirs["id"], "value": 1})
        response = self.client.request("DELETE", "/api/users/me", json={"confirm": "amber_lane"})
        self.assertEqual(response.status_code, 200, response.text)
        with self.session() as db:
            stored = db.get(Post, theirs["id"])
            self.assertEqual((stored.comment_count, stored.bookmark_count, stored.vote_score), (0, 0, 1))
            self.assertTrue(db.get(User, self.author.id).is_deleted)
            self.assertIsNone(db.get(Post, mine["id"]).location)
        self.assertEqual(self.integrity(), {})


    def test_a_deleted_account_leaves_a_sealed_record_until_its_time_is_up(self):
        from app.models import DeletedAccountHold
        from app.services.account import purge_holds, read_hold
        flagged = self.api_post(self.author, title="गेट पर मिलो", content="धमकी वाला पोस्ट, moderator ko report hua")
        self.login(self.viewer)
        self.assertEqual(self.client.post("/api/reports", json={"target_type": "post", "target_id": flagged["id"], "description": "Threatening post at the gate"}).status_code, 200)
        self.login(self.author)
        response = self.client.request("DELETE", "/api/users/me", json={"confirm": "amber_lane"})
        self.assertEqual(response.status_code, 200, response.text)
        with self.session() as db:
            record = read_hold(db, self.author.id)
            self.assertEqual(record["account"]["alias"], "amber_lane")
            self.assertEqual(record["posts"][0]["content"], "धमकी वाला पोस्ट, moderator ko report hua")
            self.assertEqual(record["posts"][0]["reports"][0]["status"], "open")
            self.assertEqual(db.get(Post, flagged["id"]).content, "[deleted]")
            hold = db.get(DeletedAccountHold, self.author.id)
            self.assertEqual(purge_holds(db, now=hold.purge_after), 1)
        self.assertEqual(self.integrity(), {})

    def test_migration_012_runs_twice_and_retention_works_through_batches(self):
        from app.models import FeedExposure, Grievance, Notification
        from app.services import retention
        sql = (Path(migrate.__file__).resolve().parents[1] / "migrations" / "012_consent_grievances_retention.sql").read_text(encoding="utf-8-sig")
        with self.engine.begin() as conn:
            conn.exec_driver_sql(sql)
            conn.exec_driver_sql(sql)                                       # can run twice
        post = self.post()
        self.bulk_posts(2500)
        old = utcnow() - timedelta(days=400)
        with self.engine.begin() as conn:
            conn.execute(text("""INSERT INTO feed_exposures (id, post_id, viewer_id, created_at)
                                 SELECT 'exp_old_' || g, 'pst_bulk_' || g, :viewer, :old FROM generate_series(1, 2500) AS g"""),
                         {"viewer": self.viewer.id, "old": old})
            conn.execute(text("""INSERT INTO notifications (id, user_id, kind, target_type, target_id, summary, created_at)
                                 SELECT 'ntf_old_' || g, :viewer, 'vote', 'post', :post, 'old', :old FROM generate_series(1, 1200) AS g"""),
                         {"post": post.id, "viewer": self.viewer.id, "old": old})
        with self.session() as db:
            db.add(FeedExposure(post_id=self.post().id, viewer_id=self.viewer.id))
            db.add(Grievance(category="other", description="closed long ago", status="resolved", created_at=old, due_at=old, closed_at=old))
            db.commit()
            with patch.object(retention, "BATCH", 1000):                    # several batches, like a large backlog
                counts = retention.purge_expired(db, get_settings())
            self.assertEqual((counts["feed_history"], counts["notifications"], counts["grievances"]), (2500, 1200, 1))
            self.assertEqual(db.scalar(select(func.count()).select_from(FeedExposure)), 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(Notification)), 0)

    def test_only_one_process_erases_at_a_time(self):
        # Every API process runs the sweep. Before, two of them deleted the
        # same backlog at once: double work, and a deadlock when their batches
        # locked the same rows in different orders.
        from sqlalchemy.orm import sessionmaker
        from app.services import retention
        factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.engine.connect() as other_process:
            self.assertTrue(other_process.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": retention.LOCK_KEY}).scalar())
            self.assertEqual(retention.purge_expired_once(factory, get_settings()), {"skipped": 1})
            other_process.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": retention.LOCK_KEY})
            other_process.commit()
        ran = retention.purge_expired_once(factory, get_settings())
        self.assertNotIn("skipped", ran)
        self.assertIn("feed_history", ran)
        with self.engine.connect() as conn:                                 # and the lock was given back
            self.assertTrue(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": retention.LOCK_KEY}).scalar())
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": retention.LOCK_KEY})
            conn.commit()

    def test_the_retention_run_merges_the_search_index_pending_list(self):
        # Before: the trigram index's pending list (filled by erasing expired
        # posts and by vote storms) was merged only at 4 MB or a vacuum; every
        # search read all of it, and the merge could stall a post's writers.
        from app.services import retention
        self.bulk_posts(800)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("ALTER INDEX ix_posts_search_trgm SET (fastupdate = on)")
            conn.execute(text("UPDATE posts SET content = content || ' चाय' WHERE id LIKE 'pst_bulk_%'"))
            pending = conn.execute(text("SELECT n_pending_tuples FROM pgstatginindex('ix_posts_search_trgm')")).scalar() \
                if conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'pgstattuple'")).scalar() else None
        with self.session() as db:
            merged = retention.flush_search_index(db)
        self.assertGreater(merged, 0)
        if pending is not None:
            self.assertGreater(pending, 0)
        with self.session() as db:
            self.assertEqual(retention.flush_search_index(db), 0)           # nothing left to merge

    def test_a_new_account_needs_the_notice_accepted_by_an_adult(self):
        from app.models import ConsentRecord
        visitor = TestClient(self.client.app)
        self.assertEqual(visitor.post("/api/users/bootstrap").status_code, 428)
        made = visitor.post("/api/users/bootstrap", json={"consent": {"notice_version": get_settings().privacy_notice_version, "adult": True}})
        self.assertEqual(made.status_code, 200, made.text)
        with self.session() as db:
            record = db.scalar(select(ConsentRecord).where(ConsentRecord.user_id == made.json()["viewer"]["id"]))
            self.assertTrue(record.adult_declared)

if __name__ == "__main__":
    unittest.main()
