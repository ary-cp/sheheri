"""Privacy, identity and safety fixes from the second stress test (October 2026).

Each test names what a person could do, or lose, before the fix. Isolated like
the other regressions: in-memory SQLite, never the .env database.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import itertools
import math
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
from authlib.integrations.starlette_client import OAuthError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import main as api
from app.config import Settings, get_settings
from app.database import Base, get_db, overloaded
from app.dependencies import SESSION_COOKIE, issue_token
from app.models import DirectMessage, FeedExposure, Notification, Place, Post, Report, User, utcnow
from app.rate_limit import limiter
from app.routers import auth, messages, moderation, notifications, polls, posts, users
from app.spatial import LOCATION_GRID_DEGREES, coarse_point, distance_m, point_text

SECRET = "isolated-sheheri-regression-session-key"
LAT, LNG = 26.4710, 73.1140


def cell_centre(lat, lng):
    g = LOCATION_GRID_DEGREES
    return (math.floor(lat / g) + 0.5) * g, (math.floor(lng / g) + 0.5) * g


def trilaterate(points):
    """Least-squares position from (lat, lng, metres) in a local plane."""
    lat0 = sum(p[0] for p in points) / len(points); lng0 = sum(p[1] for p in points) / len(points)
    ky, kx = 111_132.0, 111_320.0 * math.cos(math.radians(lat0))
    xy = [((p[1] - lng0) * kx, (p[0] - lat0) * ky, p[2]) for p in points]
    x = y = 0.0
    for _ in range(100):
        a = b = c = gx = gy = 0.0
        for px, py, d in xy:
            r = math.hypot(x - px, y - py) or 1e-9
            jx, jy, res = (x - px) / r, (y - py) / r, r - d
            a += jx * jx; b += jx * jy; c += jy * jy; gx += jx * res; gy += jy * res
        det = a * c - b * b
        if abs(det) < 1e-12:
            break
        dx, dy = (c * gx - b * gy) / det, (a * gy - b * gx) / det
        x, y = x - dx, y - dy
        if math.hypot(dx, dy) < 1e-4:
            break
    return lat0 + y / ky, lng0 + x / kx


# What the web app sends with a new account: the privacy notice it showed, accepted by an adult.
CONSENT = {"consent": {"notice_version": __import__("app.config", fromlist=["get_settings"]).get_settings().privacy_notice_version, "adult": True}}

class PrivacyAndSafetyTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        self.names = itertools.count(1)
        self.author = User(anonymous_name="amber_lane", username="Asha Verma", age=34, created_at=utcnow() - timedelta(days=30))
        self.viewer = User(anonymous_name="paper_plane", created_at=utcnow() - timedelta(days=30))
        self.admin = User(anonymous_name="reviewer", is_admin=True)
        self.db.add_all([self.author, self.viewer, self.admin]); self.db.commit()
        app = FastAPI(); app.state.limiter = limiter
        limiter.enabled = False
        for router in (posts.router, users.router, messages.router, notifications.router, polls.router, auth.router, moderation.router):
            app.include_router(router)
        def dependency():
            with Session(self.engine, expire_on_commit=False, autoflush=False) as session:
                yield session
        app.dependency_overrides[get_db] = dependency
        self.app = app
        self.client = TestClient(app)
        self.login(self.viewer)

    def tearDown(self):
        limiter.enabled = False
        limiter.reset()
        self.client.close(); self.db.close(); self.engine.dispose()

    # ── fixtures ────────────────────────────────────────────────────────────

    def login(self, user, client=None):
        (client or self.client).cookies.set(SESSION_COOKIE, issue_token(user.id))

    def as_user(self, user):
        client = TestClient(self.app)
        self.login(user, client)
        return client

    def write(self, user, **values):
        body = dict(title="Chai near the gate", content="Who else is at the tea stall right now?", place="Main gate", category="Food", tags=[])
        body.update(values)
        response = self.as_user(user).post("/api/posts", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["post"]

    def count(self, model, *where):
        return self.db.scalar(select(func.count()).select_from(model).where(*where))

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

    # ── who you are ─────────────────────────────────────────────────────────

    def test_public_payloads_never_carry_the_account_name_or_age(self):
        # Before: every post, comment and message carried `username` (the Google
        # name of an OAuth account) and `age`, to anybody, signed in or not.
        post = self.write(self.author)
        self.as_user(self.viewer).post(f"/api/posts/{post['id']}/comments", json={"content": "On my way there"})
        anonymous = TestClient(self.app)
        authors = [p["author"] for p in anonymous.get("/api/feed").json()["posts"]]
        detail = anonymous.get(f"/api/posts/{post['id']}").json()
        authors += [detail["post"]["author"]] + [c["author"] for c in detail["comments"]]
        for author in authors:
            self.assertNotIn("username", author); self.assertNotIn("age", author)
        own = self.as_user(self.author).get("/api/users/me").json()["viewer"]
        self.assertEqual((own["username"], own["age"], own["google_linked"]), ("Asha Verma", 34, False))

    def test_an_unlisted_post_keeps_only_its_neighbourhood(self):
        # Before: the exact phone fix was stored and used for every distance.
        post = self.write(self.author, latitude=26.4712349, longitude=73.1145678)
        row = self.db.get(Post, post["id"])
        self.assertEqual((row.latitude, row.longitude), coarse_point(26.4712349, 73.1145678))
        for value in (row.latitude, row.longitude):
            self.assertAlmostEqual(value / LOCATION_GRID_DEGREES, round(value / LOCATION_GRID_DEGREES), places=6)
        place = Place(name="Library steps", category="library", latitude=26.4719871, longitude=73.1131234, location=point_text(26.4719871, 73.1131234), creator_id=self.admin.id, status="approved")
        self.db.add(place); self.db.commit()
        listed = self.write(self.author, place_id=place.id, latitude=26.0, longitude=73.0)
        self.assertEqual((listed["latitude"], listed["longitude"]), (26.4719871, 73.1131234))   # a listed place stays exact

    def test_three_strangers_cannot_pin_down_where_a_post_was_written(self):
        # Before: three anonymous feed requests found the author's position to
        # within a few metres (5.6 m in the browser test, 0.02 m on SQLite).
        lat, lng = cell_centre(LAT, LNG)
        post = self.write(self.author, latitude=lat, longitude=lng)
        stranger = TestClient(self.app)
        points = []
        for vlat, vlng in ((lat + 0.018, lng), (lat, lng + 0.02), (lat - 0.013, lng - 0.016)):
            found = {p["id"]: p["distance_m"] for p in stranger.get(f"/api/feed?user_lat={vlat}&user_lng={vlng}&radius_m=50000&limit=48").json()["posts"]}
            self.assertEqual(found[post["id"]] % 50, 0)                       # 50 m steps
            points.append((vlat, vlng, found[post["id"]]))
        guess = trilaterate(points)
        self.assertGreater(distance_m(lat, lng, *guess), 100)

    def test_a_banned_cookie_gets_403_instead_of_a_new_account(self):
        # Before: the app called bootstrap after the 403 and got a fresh account.
        self.viewer.is_banned = True; self.viewer.moderation_status = "banned"; self.db.commit()
        before = self.count(User)
        self.assertEqual(self.client.post("/api/users/bootstrap").status_code, 403)
        self.assertEqual(self.count(User), before)
        self.assertEqual(TestClient(self.app).post("/api/users/bootstrap", json=CONSENT).status_code, 200)   # no cookie: a new visitor

    def test_anonymous_sign_up_is_limited_per_address(self):
        limiter.reset(); limiter.enabled = True
        statuses = [TestClient(self.app).post("/api/users/bootstrap", json=CONSENT).status_code for _ in range(61)]
        self.assertEqual(statuses[:60], [200] * 60)
        self.assertEqual(statuses[60], 429)

    def test_two_accounts_on_one_address_have_their_own_limits(self):
        # Before: limits counted per address, so everyone behind one campus or
        # office address shared a single bucket.
        post = self.write(self.author)
        limiter.reset(); limiter.enabled = True
        viewer = self.as_user(self.viewer)
        statuses = [viewer.post("/api/reports", json={"target_type": "post", "target_id": post["id"], "description": "Spam or harmful post"}).status_code for _ in range(6)]
        self.assertEqual(statuses[-1], 429)
        other = self.as_user(self.admin)
        self.assertEqual(other.post("/api/reports", json={"target_type": "post", "target_id": post["id"], "description": "Spam or harmful post"}).status_code, 200)

    def test_an_active_session_is_renewed_and_a_fresh_one_is_left_alone(self):
        # Before: the cookie ran out 7 days after the first visit, however
        # active the person was, and the app silently replaced the account.
        self.assertEqual(Settings.model_fields["jwt_ttl_days"].default, 90)
        lifetime = get_settings().jwt_ttl_days * 86400   # a JWT_TTL_DAYS in .env wins over the default
        now = datetime.now(timezone.utc)
        aged = jwt.encode({"sub": self.viewer.id, "iat": int((now - timedelta(days=2)).timestamp()), "exp": int((now + timedelta(hours=1)).timestamp())}, SECRET, algorithm="HS256")
        client = TestClient(self.app); client.cookies.set(SESSION_COOKIE, aged)
        response = client.get("/api/users/me")
        self.assertEqual(response.status_code, 200)
        renewed = jwt.decode(response.cookies[SESSION_COOKIE], SECRET, algorithms=["HS256"])
        self.assertEqual(renewed["sub"], self.viewer.id)
        self.assertAlmostEqual(renewed["exp"] - now.timestamp(), lifetime, delta=300)
        self.assertNotIn(SESSION_COOKIE, self.as_user(self.viewer).get("/api/users/me").cookies)   # issued today: no new cookie

    # ── Google / GitHub sign-in ─────────────────────────────────────────────

    @contextmanager
    def google(self, result=None, error=None):
        provider = MagicMock()
        provider.authorize_access_token = AsyncMock(side_effect=error) if error else AsyncMock(return_value=result)
        with patch.object(auth.settings, "google_oauth_enabled", True), patch.object(auth.settings, "google_client_id", "id"), \
                patch.object(auth.settings, "google_client_secret", "secret"), patch.object(auth, "oauth", MagicMock(google=provider)):
            yield

    def test_first_google_sign_in_keeps_the_anonymous_account(self):
        # Before: a new, empty account was created and the anonymous one (alias,
        # posts, Aura) became unreachable; the Google name was stored and public.
        before = self.count(User)
        with self.google({"userinfo": {"sub": "google-123", "name": "Paper Plane Real Name"}}):
            response = self.client.get("/api/auth/google/callback?code=c&state=s", follow_redirects=False)
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.headers["location"].endswith("/login/callback?google=1"))
            self.assertEqual(jwt.decode(response.cookies[SESSION_COOKIE], SECRET, algorithms=["HS256"])["sub"], self.viewer.id)
            self.db.refresh(self.viewer)
            self.assertEqual((self.viewer.google_sid, self.viewer.username, self.count(User)), ("google-123", None, before))
            other_device = TestClient(self.app)                                       # the same Google account elsewhere
            again = other_device.get("/api/auth/google/callback?code=c&state=s", follow_redirects=False)
            self.assertEqual(jwt.decode(again.cookies[SESSION_COOKIE], SECRET, algorithms=["HS256"])["sub"], self.viewer.id)

    def test_a_cancelled_or_refused_sign_in_returns_to_the_login_page(self):
        # Before: an exception, a 500 page on the API's host.
        with self.google(error=OAuthError(error="access_denied")):
            response = self.client.get("/api/auth/google/callback?error=access_denied&state=s", follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["location"].endswith("/login?error=cancelled"))
        self.viewer.is_banned = True; self.viewer.moderation_status = "banned"; self.db.commit()
        before = self.count(User)
        with self.google({"userinfo": {"sub": "google-999"}}):
            response = self.client.get("/api/auth/google/callback?code=c&state=s", follow_redirects=False)
        self.assertTrue(response.headers["location"].endswith("/login?error=banned"))
        self.assertEqual(self.count(User), before)

    # ── what a post may contain ─────────────────────────────────────────────

    def test_images_must_be_uploaded_through_sheheri(self):
        # Before: any address was stored and shown, so a post could make every
        # reader's browser call (and identify itself to) a stranger's server.
        author = self.as_user(self.author)
        body = dict(title="Chai near the gate", content="Who else is at the tea stall right now?", place="Main gate", category="Food")
        for bad in ("https://tracker.example/pixel.gif?u=1", "javascript:alert(1)", "http://example.com/a.png", "/uploads/../../etc/passwd"):
            self.assertEqual(author.post("/api/posts", json={**body, "image_url": bad}).status_code, 422, bad)
        stored = author.post("/api/posts", json={**body, "image_url": "http://127.0.0.1:8000/uploads/ab12.jpg"}).json()["post"]
        self.assertEqual(stored["image_url"], "/uploads/ab12.jpg")
        self.assertEqual(author.post(f"/api/posts/{stored['id']}/comments", json={"content": "photo", "media_url": "https://tracker.example/x.png"}).status_code, 422)
        self.assertEqual(author.patch("/api/users/me", json={"profile_image": "https://tracker.example/me.png"}).status_code, 422)

    def test_poll_options_are_checked_before_the_database_sees_them(self):
        body = dict(title="Chai near the gate", content="Who else is at the tea stall right now?", place="Main gate", category="Food", poll_question="Which one?")
        author = self.as_user(self.author)
        self.assertEqual(author.post("/api/posts", json={**body, "poll_options": ["x" * 121, "tea"]}).status_code, 422)
        self.assertEqual(author.post("/api/posts", json={**body, "poll_options": ["Tea", "tea "]}).status_code, 422)
        self.assertEqual(author.post("/api/posts", json={**body, "poll_options": ["Tea", "Coffee"]}).status_code, 200)

    # ── blocking ────────────────────────────────────────────────────────────

    def test_a_block_works_in_both_directions(self):
        # Before: the blocked person still read, commented on, voted on and saved
        # the blocker's posts, and each of those reached the blocker as a notification.
        post = self.write(self.author, poll_question="Tea or coffee?", poll_options=["Tea", "Coffee"])
        viewer = self.as_user(self.viewer)
        viewer_comment = viewer.post(f"/api/posts/{post['id']}/comments", json={"content": "Before the block"}).json()["comment"]
        author = self.as_user(self.author)
        author_comment = author.post(f"/api/posts/{post['id']}/comments", json={"content": "Author's own reply", "reply_to_id": viewer_comment["id"]}).json()["comment"]
        self.assertTrue(author.post("/api/blocks", json={"blocked_id": self.viewer.id}).json()["blocked"])
        notes = self.count(Notification, Notification.user_id == self.author.id)
        self.assertNotIn(post["id"], [p["id"] for p in viewer.get("/api/feed").json()["posts"]])
        self.assertEqual(viewer.get(f"/api/posts/{post['id']}").status_code, 404)
        self.assertEqual(viewer.post(f"/api/posts/{post['id']}/comments", json={"content": "Still here"}).status_code, 404)
        self.assertEqual(viewer.post("/api/votes", json={"target_type": "post", "target_id": post["id"], "value": -1}).status_code, 404)
        self.assertEqual(viewer.post("/api/bookmarks", json={"post_id": post["id"]}).status_code, 404)
        option = post["poll"]["options"][0]["id"]
        self.assertEqual(viewer.post("/api/polls/vote", json={"poll_id": post["poll"]["id"], "option_id": option}).status_code, 404)
        self.assertEqual(self.count(Notification, Notification.user_id == self.author.id), notes)
        self.assertEqual(viewer.post("/api/messages/conversations", json={"recipient_id": self.author.id, "content": "hello"}).status_code, 403)
        refused = author.post("/api/messages/conversations", json={"recipient_id": self.viewer.id, "content": "hello"})
        self.assertEqual(refused.status_code, 403); self.assertIn("Unblock", refused.json()["detail"])
        # Somebody else's post: the blocked person cannot reply to the blocker's comment there either.
        other = self.write(self.admin)
        mine = author.post(f"/api/posts/{other['id']}/comments", json={"content": "Author comments elsewhere"}).json()["comment"]
        self.assertEqual(viewer.post(f"/api/posts/{other['id']}/comments", json={"content": "Following you here", "reply_to_id": mine["id"]}).status_code, 400)
        self.assertNotIn(author_comment["id"], [c["id"] for c in viewer.get(f"/api/posts/{other['id']}").json()["comments"]])

    def test_a_block_does_not_silence_moderators(self):
        from app.services.social import create_notification
        self.as_user(self.viewer).post("/api/blocks", json={"blocked_id": self.admin.id})
        create_notification(self.db, self.viewer.id, "warning", self.admin.id, "user", self.viewer.id, "Moderator warning: keep it civil")
        self.db.commit()
        self.assertEqual(self.count(Notification, Notification.user_id == self.viewer.id, Notification.kind == "warning"), 1)

    # ── messages from ghost mode ────────────────────────────────────────────

    def test_messages_sent_from_ghost_mode_never_reach_the_recipient(self):
        # Before: only the notification was hidden; the message itself arrived.
        ghost = User(anonymous_name="ghost_writer", moderation_status="ghost_mode"); self.db.add(ghost); self.db.commit()
        sender = self.as_user(ghost)
        sent = sender.post("/api/messages/conversations", json={"recipient_id": self.viewer.id, "content": "you cannot see this"})
        self.assertEqual(sent.status_code, 200)
        conversation = sent.json()["conversation"]["id"]
        self.assertEqual([m["content"] for m in sender.get(f"/api/messages/conversations/{conversation}").json()["messages"]], ["you cannot see this"])
        self.assertEqual(self.client.get("/api/messages/conversations").json()["conversations"], [])
        self.assertEqual(self.client.get(f"/api/messages/conversations/{conversation}").json()["messages"], [])
        self.assertEqual(self.count(Notification, Notification.user_id == self.viewer.id), 0)
        self.assertTrue(self.db.scalar(select(DirectMessage.hidden_from_recipient)))

    # ── reactions and notifications ─────────────────────────────────────────

    def test_a_poll_vote_returns_the_choice_and_notifies_the_author_once(self):
        # Before: the answer had no choice in it (the app could show neither the
        # choice nor the results), and every tap sent another notification.
        post = self.write(self.author, poll_question="Tea or coffee?", poll_options=["Tea", "Coffee"])
        tea, coffee = (o["id"] for o in post["poll"]["options"])
        poll_id = post["poll"]["id"]
        first = self.client.post("/api/polls/vote", json={"poll_id": poll_id, "option_id": tea}).json()["poll"]
        self.assertEqual((first["viewer_vote_option"], first["total_votes"]), (tea, 1))
        self.client.post("/api/polls/vote", json={"poll_id": poll_id, "option_id": tea})
        changed = self.client.post("/api/polls/vote", json={"poll_id": poll_id, "option_id": coffee}).json()["poll"]
        self.assertEqual((changed["viewer_vote_option"], changed["total_votes"], [o["vote_count"] for o in changed["options"]]), (coffee, 1, [0, 1]))
        self.assertEqual(self.count(Notification, Notification.user_id == self.author.id, Notification.kind == "poll_vote"), 1)

    def test_saves_and_upvotes_notify_the_author_once_per_person(self):
        # Before: five taps on save sent three "saved your story", and an upvote
        # taken back and given again notified again.
        post = self.write(self.author)
        for _ in range(5):
            self.client.post("/api/bookmarks", json={"post_id": post["id"]})
        for value in (1, 0, 1, 0, 1):
            self.client.post("/api/votes", json={"target_type": "post", "target_id": post["id"], "value": value})
        kinds = self.db.scalars(select(Notification.kind).where(Notification.user_id == self.author.id)).all()
        self.assertEqual(sorted(kinds), ["bookmark", "vote"])

    def test_reply_notifications_name_the_post_to_open(self):
        # Before: the app linked a reply to /post/<comment id>: "Post not found".
        post = self.write(self.admin)
        mine = self.client.post(f"/api/posts/{post['id']}/comments", json={"content": "A question about this"}).json()["comment"]
        self.as_user(self.author).post(f"/api/posts/{post['id']}/comments", json={"content": "An answer", "reply_to_id": mine["id"]})
        self.as_user(self.author).post("/api/votes", json={"target_type": "comment", "target_id": mine["id"], "value": 1})
        notes = self.client.get("/api/notifications").json()["notifications"]
        self.assertEqual({(n["kind"], n["target_type"], n["post_id"]) for n in notes}, {("reply", "comment", post["id"]), ("vote", "comment", post["id"])})

    # ── admin and server ────────────────────────────────────────────────────

    def test_admin_moderation_lists_one_page_most_reported_first(self):
        # Before: every reported author of the week at once, with every feed view
        # of the week counted for all of them (5.8 s at 100,000 people).
        authors = [User(anonymous_name=f"author_{i}") for i in range(3)]
        reporters = [User(anonymous_name=f"reporter_{i}", created_at=utcnow() - timedelta(days=30)) for i in range(3)]
        self.db.add_all(authors + reporters); self.db.commit()
        for index, author in enumerate(authors):
            item = Post(user_id=author.id, title="Something", content="Something reported here", place="Gate", category="Food")
            self.db.add(item); self.db.commit()
            self.db.add_all([Report(target_type="post", target_id=item.id, reporter_id=r.id, description="Breaks the rules") for r in reporters[:index + 1]])
            self.db.add(FeedExposure(post_id=item.id, viewer_id=self.viewer.id))
        self.db.commit()
        admin = self.as_user(self.admin)
        first = admin.get("/api/admin/moderation?limit=2").json()
        self.assertEqual([c["unique_reporters"] for c in first["candidates"]], [3, 2])
        self.assertEqual((first["candidates_total"], first["next_offset"]), (3, 2))
        self.assertEqual([c["views"] for c in first["candidates"]], [1, 1])
        rest = admin.get("/api/admin/moderation?limit=2&offset=2").json()
        self.assertEqual(([c["unique_reporters"] for c in rest["candidates"]], rest["next_offset"]), ([1], None))

    def test_pool_exhaustion_answers_503_with_retry_after(self):
        # Before: HTTP 500 after the 30-second pool timeout, like a crash.
        app = FastAPI(); app.add_exception_handler(PoolTimeout, overloaded)
        @app.get("/busy")
        def busy():
            raise PoolTimeout("QueuePool limit of size 10 overflow 10 reached")
        response = TestClient(app).get("/busy")
        self.assertEqual((response.status_code, response.headers.get("retry-after")), (503, "5"))

    def test_cookie_cors_and_seed_defaults_follow_the_deployment(self):
        # Before: cookies without Secure, localhost origins trusted with
        # credentials and demo data with an admin account, wherever it ran.
        production = Settings(session_secret=SECRET, frontend_base_url="https://sheheri.app", cors_origins="https://sheheri.app", database_url="postgresql+psycopg://u:p@db/sheheri", auto_seed_demo="auto", cookie_secure="auto")
        local = Settings(session_secret=SECRET, frontend_base_url="http://localhost:3000", database_url="sqlite:///./sheheri.db", auto_seed_demo="auto", cookie_secure="auto")
        self.assertEqual((production.secure_cookies, production.seed_demo), (True, False))
        self.assertEqual((local.secure_cookies, local.seed_demo), (False, True))
        self.assertEqual(api.cors_origins_for(production), ["https://sheheri.app"])
        self.assertIn("http://127.0.0.1:3000", api.cors_origins_for(local))
        self.assertFalse(Settings(session_secret=SECRET, frontend_base_url="https://sheheri.app", cookie_secure="false").secure_cookies)
        with self.assertRaises(RuntimeError):
            Settings(session_secret=SECRET, auto_seed_demo="maybe").seed_demo

    def test_own_profile_reads_post_state_in_bulk(self):
        # Before: about four queries per post: 4,000 for an account with 1,000 posts.
        def queries():
            client = self.as_user(self.author)
            with self.statements() as seen:
                self.assertEqual(client.get(f"/api/users/{self.author.id}/profile").status_code, 200)
            return len(seen)
        for _ in range(3):
            self.write(self.author)
        few = queries()
        for _ in range(9):
            self.write(self.author)
        self.assertEqual(queries(), few)

    def test_own_profile_lists_the_newest_posts_and_counts_all(self):
        # Before: every post and save was serialized; 44,000 posts took 5 s.
        from app.services import social
        for _ in range(4):
            self.write(self.author)
        with patch.object(social, "PROFILE_LIST_LIMIT", 3):
            profile = self.as_user(self.author).get(f"/api/users/{self.author.id}/profile").json()
        self.assertEqual((len(profile["posts"]), profile["stats"]["posts"]), (3, 4))


if __name__ == "__main__":
    unittest.main()
