"""Fixes from the third test round (October 2026): attacks, abuse, India, data.

Each test names what a person could do, or lose, before the fix. Isolated like
the other regressions: in-memory SQLite, never the .env database.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import io
import logging
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import main as api
from app.config import Settings, _check_deployment, get_settings
from app.database import Base, get_db
from app.dependencies import SESSION_COOKIE, issue_token
from app.http_guards import RedactQueryStrings
from app.models import (Block, Bookmark, Comment, DirectMessage, FeedExposure, Notification, Post,
                        RequestReceipt, User, utcnow)
from app.rate_limit import client_address, limiter
from app.routers import admin, media, messages, moderation, posts, users
from app.services import receipts
from app.spatial import distance_m
from app.text_rules import alias_skeleton, check_alias, clean_text

try:
    from PIL import Image
    HAVE_PILLOW = True
except ImportError:   # the image tests need Pillow, as uploads do
    HAVE_PILLOW = False


def jpeg_with_gps(width=3000, height=2000):
    """A JPEG as a phone writes it: GPS position, make and model in EXIF."""
    image = Image.new("RGB", (width, height), (90, 140, 200))
    exif = Image.Exif()
    exif[0x010F] = "Xiaomi"            # Make
    exif[0x0110] = "Redmi Note 13"     # Model
    gps = {1: "N", 2: (25.0, 35.0, 38.84), 3: "E", 4: (85.0, 8.0, 15.4)}
    exif[0x8825] = gps                 # GPSInfo
    out = io.BytesIO()
    image.save(out, "JPEG", quality=95, exif=exif)
    return out.getvalue()


class Round3Tests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        # Never the Cloudinary account a local .env may name: uploads here go
        # to a temporary folder (with Cloudinary set in .env, the upload test
        # tried to send its photo to the real account).
        cloud = patch.object(get_settings(), "cloudinary_cloud_name", None)
        cloud.start(); self.addCleanup(cloud.stop)
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        old = utcnow() - timedelta(days=30)
        self.author = User(anonymous_name="amber_lane", created_at=old)
        self.viewer = User(anonymous_name="paper_plane", created_at=old)
        self.other = User(anonymous_name="tea_tiger", created_at=old)
        self.admin = User(anonymous_name="reviewer", is_admin=True, created_at=old)
        self.db.add_all([self.author, self.viewer, self.other, self.admin]); self.db.commit()
        app = FastAPI(); app.state.limiter = limiter
        limiter.enabled = False
        app.add_exception_handler(OperationalError, api.database_unavailable)
        for router in (posts.router, users.router, messages.router, moderation.router, media.router, admin.router):
            app.include_router(router)

        def dependency():
            with Session(self.engine, expire_on_commit=False, autoflush=False) as session:
                yield session
        app.dependency_overrides[get_db] = dependency
        self.app = app

    def tearDown(self):
        limiter.enabled = False
        limiter.reset()
        self.db.close(); self.engine.dispose()

    def as_user(self, user):
        client = TestClient(self.app)
        client.cookies.set(SESSION_COOKIE, issue_token(user.id))
        return client

    def write(self, user, headers=None, **values):
        body = dict(title="Chai near the gate", content="Who else is at the tea stall right now?", place="Main gate", category="Food", tags=[])
        body.update(values)
        response = self.as_user(user).post("/api/posts", json=body, headers=headers or {})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["post"]

    def count(self, model, *where):
        return self.db.scalar(select(func.count()).select_from(model).where(*where))

    def fresh(self, obj):
        self.db.expire_all()
        return self.db.get(type(obj), obj.id)

    # ── photos ───────────────────────────────────────────────────────────────

    @unittest.skipUnless(HAVE_PILLOW, "Pillow is not installed")
    def test_an_uploaded_photo_keeps_no_gps_position_or_phone_model(self):
        # Before: the file was stored byte for byte, so anybody opening a
        # post's photo could read where it was taken (often at home).
        with tempfile.TemporaryDirectory() as folder, patch.object(media, "UPLOAD_DIR", Path(folder)):
            response = self.as_user(self.author).post("/api/media/upload", files={"file": ("home.jpg", jpeg_with_gps(), "image/jpeg")})
            self.assertEqual(response.status_code, 200, response.text)
            stored = Path(folder) / response.json()["url"].rsplit("/", 1)[-1]
            with Image.open(stored) as image:
                exif = image.getexif()
                self.assertNotIn(0x8825, exif)          # GPS
                self.assertNotIn(0x010F, exif)          # Make
                self.assertNotIn(0x0110, exif)          # Model
                self.assertLessEqual(max(image.size), 2048)

    @unittest.skipUnless(HAVE_PILLOW, "Pillow is not installed")
    def test_a_file_that_is_an_image_and_a_script_is_refused(self):
        polyglot = b"GIF89a/*\x01\x00\x01\x00\x00\x00\x00*/=1;alert(document.domain)//;" + b"\x00" * 32
        with tempfile.TemporaryDirectory() as folder, patch.object(media, "UPLOAD_DIR", Path(folder)):
            response = self.as_user(self.author).post("/api/media/upload", files={"file": ("x.gif", polyglot, "image/gif")})
            self.assertEqual(response.status_code, 415)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_uploads_are_served_as_inert_images(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            app = FastAPI(); app.mount("/uploads", api.UploadedFiles(directory=folder))
            response = TestClient(app).get("/uploads/a1.png")
            self.assertEqual(response.headers["x-content-type-options"], "nosniff")
            self.assertIn("sandbox", response.headers["content-security-policy"])

    # ── every request ───────────────────────────────────────────────────────

    def test_api_answers_carry_security_headers_and_refuse_huge_bodies(self):
        client = TestClient(api.app)
        health = client.get("/api/health")
        self.assertEqual(health.headers["x-content-type-options"], "nosniff")
        self.assertEqual(health.headers["x-frame-options"], "DENY")
        self.assertEqual(health.headers["cache-control"], "no-store")
        # Before: a 30 MB JSON body was read and parsed in full before validation refused it.
        big = client.post("/api/posts", content=b'{"title": "' + b"x" * (2 * 1024 * 1024) + b'"}', headers={"content-type": "application/json"})
        self.assertEqual(big.status_code, 413)
        self.assertIn("too large", big.json()["detail"])

    def test_a_database_outage_answers_503_with_retry_after(self):
        # Before: a bare "Internal Server Error" (no CORS headers, so the browser
        # showed a network error) and the connection was closed after it.
        def down():
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))
            yield  # pragma: no cover
        self.app.dependency_overrides[get_db] = down
        response = TestClient(self.app).get("/api/feed")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["retry-after"], "5")

    def test_access_log_lines_lose_the_query_string(self):
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', ("10.0.0.1:5", "GET", "/api/feed?user_lat=25.594&user_lng=85.137", "1.1", 200), None)
        RedactQueryStrings().filter(record)
        self.assertNotIn("25.594", record.getMessage())
        self.assertIn("/api/feed?", record.getMessage())

    def test_rate_limit_address_comes_from_the_trusted_proxy_hop(self):
        class Req:
            def __init__(self, xff):
                self.headers = {"x-forwarded-for": xff}
                self.client = type("C", (), {"host": "10.1.1.1"})()
        settings = get_settings()
        with patch.object(settings, "trusted_proxy_hops", 0):
            self.assertEqual(client_address(Req("6.6.6.6, 203.0.113.9")), "10.1.1.1")
        with patch.object(settings, "trusted_proxy_hops", 1):
            # The first entry is written by the client and must never count.
            self.assertEqual(client_address(Req("6.6.6.6, 203.0.113.9")), "203.0.113.9")

    def test_deployment_settings_that_lose_data_refuse_to_start(self):
        with self.assertRaises(RuntimeError):
            _check_deployment(Settings(database_url="postgresql+psycopg://u:p@db/x", encryption_key=None, session_secret="s" * 40))
        _check_deployment(Settings(database_url="postgresql+psycopg://u:p@db/x", encryption_key="k", session_secret="s" * 40))
        self.assertFalse(Settings(frontend_base_url="https://sheheri.app").docs_enabled)
        self.assertTrue(Settings(frontend_base_url="http://localhost:3000").docs_enabled)

    # ── text ────────────────────────────────────────────────────────────────

    def test_invisible_and_direction_characters_are_removed_and_hindi_joiners_kept(self):
        post = self.write(self.author, title="Report ‮txt.exe here", content="Line one\x1b[31m​​ and क्‍ष stays\r\n\r\n\r\n\r\nend")
        self.assertEqual(post["title"], "Report txt.exe here")
        self.assertEqual(post["content"], "Line one[31m and क्‍ष stays\n\nend")

    def test_a_hindi_word_is_found_whichever_way_it_was_typed(self):
        # "ज़ायका" typed with a precomposed nukta letter, searched with base + nukta.
        self.write(self.author, title="ज़ायका chai point", content="Best kulhad chai near the station today")
        found = self.as_user(self.viewer).get("/api/feed", params={"search": "ज़ायका"}).json()["posts"]
        self.assertEqual(len(found), 1)
        found = self.as_user(self.viewer).get("/api/feed", params={"search": "ज़ायका"}).json()["posts"]
        self.assertEqual(len(found), 1)

    def test_search_treats_percent_and_underscore_literally_and_needs_three_letters(self):
        self.write(self.author, title="Flat 100% off on thali", content="Only today at the corner dhaba")
        self.write(self.author, title="Another plain post here", content="Nothing about discounts in this one")
        viewer = self.as_user(self.viewer)
        self.assertEqual(len(viewer.get("/api/feed", params={"search": "100%"}).json()["posts"]), 1)
        self.assertEqual(len(viewer.get("/api/feed", params={"search": "100_"}).json()["posts"]), 0)
        self.assertEqual(viewer.get("/api/feed", params={"search": "%"}).status_code, 422)
        self.assertEqual(viewer.get("/api/feed", params={"search": "qz"}).status_code, 422)
        self.assertEqual(viewer.get("/api/feed", params={"search": "x" * 101}).status_code, 422)

    def test_aliases_cannot_pose_as_staff_or_as_someone_else(self):
        viewer = self.as_user(self.viewer)
        for alias in ("admin", "Sheheri_Official", "TheSheheriTeam", "moderator", "аmber_lane", "amberа"):
            self.assertEqual(viewer.patch("/api/users/me", json={"anonymous_name": alias}).status_code, 422, alias)
        for alias in ("Amber_Lane", "amber lane", "amber.lane", "AMBER-LANE"):
            self.assertEqual(viewer.patch("/api/users/me", json={"anonymous_name": alias}).status_code, 409, alias)
        self.assertEqual(viewer.patch("/api/users/me", json={"anonymous_name": "chai वाला"}).status_code, 422)   # mixed scripts
        ok = viewer.patch("/api/users/me", json={"anonymous_name": "चायवाला_7"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(alias_skeleton("Amber_Lane"), alias_skeleton("amber lane"))
        self.assertEqual(check_alias("  badminton_king "), "badminton_king")

    def test_saving_a_bio_never_trips_over_an_old_alias(self):
        # An alias from before these rules (here a staff-like one) can stay;
        # saving the profile sends it again unchanged.
        self.db.get(User, self.other.id).anonymous_name = "admin_raj"; self.db.commit()
        response = self.as_user(self.other).patch("/api/users/me", json={"anonymous_name": "admin_raj", "bio": "Chai lover"})
        self.assertEqual(response.status_code, 200, response.text)

    # ── retries on a weak signal ────────────────────────────────────────────

    def test_a_retried_post_comment_and_message_are_stored_once(self):
        key = {"Idempotency-Key": "draft-0001-abcdef"}
        first = self.write(self.author, headers=key)
        again = self.write(self.author, headers=key)
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(self.count(Post, Post.user_id == self.author.id), 1)
        viewer = self.as_user(self.viewer)
        c1 = viewer.post(f"/api/posts/{first['id']}/comments", json={"content": "Coming in ten"}, headers={"Idempotency-Key": "reply-0001-abc"}).json()
        c2 = viewer.post(f"/api/posts/{first['id']}/comments", json={"content": "Coming in ten"}, headers={"Idempotency-Key": "reply-0001-abc"}).json()
        self.assertEqual(c1["comment"]["id"], c2["comment"]["id"])
        self.assertEqual(self.fresh(self.db.get(Post, first["id"])).comment_count, 1)
        m1 = viewer.post("/api/messages/conversations", json={"recipient_id": self.author.id, "content": "Namaste"}, headers={"Idempotency-Key": "dm-0001-abcdef"}).json()
        m2 = viewer.post("/api/messages/conversations", json={"recipient_id": self.author.id, "content": "Namaste"}, headers={"Idempotency-Key": "dm-0001-abcdef"}).json()
        self.assertEqual(m1["message"]["id"], m2["message"]["id"])
        self.assertEqual(self.count(DirectMessage), 1)
        # A key belongs to one kind of write, and has a fixed shape.
        self.assertEqual(viewer.post("/api/posts", json=dict(title="Chai near the gate", content="Who else is at the tea stall right now?", place="Main gate", category="Food"), headers={"Idempotency-Key": "reply-0001-abc"}).status_code, 409)
        self.assertEqual(viewer.post("/api/posts", json=dict(title="Chai near the gate", content="Who else is at the tea stall right now?", place="Main gate", category="Food"), headers={"Idempotency-Key": "bad key!"}).status_code, 422)

    def test_old_receipts_are_purged(self):
        self.db.add(RequestReceipt(user_id=self.author.id, idempotency_key="old-key-0001", kind="post", target_id="pst_x", created_at=utcnow() - timedelta(days=8)))
        self.db.add(RequestReceipt(user_id=self.author.id, idempotency_key="new-key-0001", kind="post", target_id="pst_y", created_at=utcnow()))
        self.db.commit()
        with Session(self.engine) as session:
            self.assertEqual(receipts.purge(session), 1)
        self.assertEqual(self.count(RequestReceipt), 1)

    # ── messages ────────────────────────────────────────────────────────────

    def test_new_conversations_with_strangers_are_capped_per_day(self):
        # Before: ten new conversations a minute, without end, to anyone.
        strangers = [User(anonymous_name=f"stranger_{i}", created_at=utcnow() - timedelta(days=30)) for i in range(5)]
        self.db.add_all(strangers); self.db.commit()
        viewer = self.as_user(self.viewer)
        with patch.object(get_settings(), "dm_new_conversations_per_day", 3):
            codes = [viewer.post("/api/messages/conversations", json={"recipient_id": s.id, "content": "Hi there"}).status_code for s in strangers[:4]]
            self.assertEqual(codes, [200, 200, 200, 429])
            # Talking to someone you already talk to is not limited.
            self.assertEqual(viewer.post("/api/messages/conversations", json={"recipient_id": strangers[0].id, "content": "Again"}).status_code, 200)
            # A stranger who wrote first can be answered.
            first = self.as_user(strangers[4]).post("/api/messages/conversations", json={"recipient_id": self.viewer.id, "content": "Hello"}).json()
            self.assertEqual(viewer.post(f"/api/messages/conversations/{first['conversation']['id']}", json={"content": "Hello back"}).status_code, 200)

    def test_no_messages_to_deleted_or_banned_accounts(self):
        gone = User(anonymous_name="gone_person", is_deleted=True); banned = User(anonymous_name="banned_person", is_banned=True, moderation_status="banned")
        self.db.add_all([gone, banned]); self.db.commit()
        viewer = self.as_user(self.viewer)
        for person in (gone, banned):
            self.assertEqual(viewer.post("/api/messages/conversations", json={"recipient_id": person.id, "content": "Hi"}).status_code, 404)

    # ── deleting your own things ────────────────────────────────────────────

    def test_an_author_can_delete_a_post_and_a_comment(self):
        # Before: nobody could remove what they wrote; only moderators could.
        post = self.write(self.author, latitude=26.47, longitude=73.11)
        viewer = self.as_user(self.viewer)
        comment = viewer.post(f"/api/posts/{post['id']}/comments", json={"content": "Wrong place, sorry"}).json()["comment"]
        self.assertEqual(viewer.delete(f"/api/posts/{post['id']}").status_code, 404)          # not yours
        self.assertEqual(self.as_user(self.author).delete(f"/api/comments/{comment['id']}").status_code, 404)
        self.assertEqual(viewer.delete(f"/api/comments/{comment['id']}").status_code, 200)
        self.assertEqual(viewer.delete(f"/api/comments/{comment['id']}").status_code, 200)    # twice: counted once
        self.assertEqual(self.fresh(self.db.get(Post, post["id"])).comment_count, 0)
        self.assertEqual(self.as_user(self.author).delete(f"/api/posts/{post['id']}").status_code, 200)
        stored = self.fresh(self.db.get(Post, post["id"]))
        self.assertTrue(stored.is_deleted)
        self.assertIsNone(stored.latitude); self.assertIsNone(stored.location)
        self.assertEqual(viewer.get(f"/api/posts/{post['id']}").status_code, 404)
        self.assertEqual(viewer.get("/api/feed").json()["posts"], [])

    def test_a_removed_comment_leaves_the_count(self):
        from app.services.social import handle_report_action
        post = self.write(self.author)
        comment = self.as_user(self.viewer).post(f"/api/posts/{post['id']}/comments", json={"content": "Spam spam spam"}).json()["comment"]
        self.as_user(self.other).post("/api/reports", json={"target_type": "comment", "target_id": comment["id"], "description": "Spam or harmful comment"})
        report_id = self.db.scalar(select(func.min(Comment.id)))  # placeholder to keep the session warm
        from app.models import Report
        report = self.db.scalar(select(Report).where(Report.target_id == comment["id"]))
        with Session(self.engine, expire_on_commit=False) as session:
            handle_report_action(session, self.admin.id, report.id, "delete_content", "Spam")
        self.assertIsNotNone(report_id)
        self.assertEqual(self.fresh(self.db.get(Post, post["id"])).comment_count, 0)

    def test_moderators_see_each_reported_item_once_and_decide_it_once(self):
        # Before: one card per report (a post reported by 150 people was 150
        # cards), and each decision closed only that one report.
        post = self.write(self.author, title="Earn 5000 per day from home", content="DM me now for this limited work from home offer")
        reporters = [User(anonymous_name=f"reporter_{i}", created_at=utcnow() - timedelta(days=30)) for i in range(4)]
        self.db.add_all(reporters); self.db.commit()
        for person in reporters:
            self.assertEqual(self.as_user(person).post("/api/reports", json={"target_type": "post", "target_id": post["id"], "description": f"Scam, reported by {person.anonymous_name}"}).status_code, 200)
        moderator = self.as_user(self.admin)
        items = moderator.get("/api/admin/reports/items").json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["open_reports"], 4)
        self.assertEqual(len(items[0]["reasons"]), 3)
        self.assertEqual(items[0]["target"]["title"], "Earn 5000 per day from home")
        decided = moderator.post(f"/api/admin/reports/{items[0]['report_id']}/action", json={"action": "delete_content", "reason": "Work from home scam", "close_all": True}).json()
        self.assertEqual(decided["closed"], 4)
        self.assertEqual(moderator.get("/api/admin/reports/items").json()["items"], [])
        self.assertTrue(self.fresh(self.db.get(Post, post["id"])).is_deleted)
        self.assertEqual(self.as_user(self.viewer).get("/api/admin/reports/items").status_code, 403)

    # ── your account ────────────────────────────────────────────────────────

    def test_deleting_an_account_erases_it_and_keeps_everyone_elses_counts(self):
        post = self.write(self.author, latitude=26.47, longitude=73.11, poll_question="Chai ya coffee?", poll_options=["Chai", "Coffee"])
        other_post = self.write(self.other)
        author = self.as_user(self.author)
        author.post(f"/api/posts/{other_post['id']}/comments", json={"content": "Count me in"})
        author.post("/api/bookmarks", json={"post_id": other_post["id"], "saved": True})
        author.post("/api/votes", json={"target_type": "post", "target_id": other_post["id"], "value": 1})
        convo = author.post("/api/messages/conversations", json={"recipient_id": self.viewer.id, "content": "My number is 98xxxxxx"}).json()
        author.post("/api/blocks", json={"blocked_id": self.other.id})
        self.db.add(FeedExposure(post_id=other_post["id"], viewer_id=self.author.id)); self.db.commit()

        self.assertEqual(author.request("DELETE", "/api/users/me", json={"confirm": "wrong_alias"}).status_code, 422)
        response = author.request("DELETE", "/api/users/me", json={"confirm": "Amber_Lane"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(SESSION_COOKIE, response.headers.get("set-cookie", ""))

        self.db.expire_all()
        gone = self.db.get(User, self.author.id)
        self.assertTrue(gone.is_deleted)
        self.assertTrue(gone.anonymous_name.startswith("deleted_"))
        self.assertIsNone(gone.google_sid); self.assertIsNone(gone.bio)
        own = self.db.get(Post, post["id"])
        self.assertTrue(own.is_deleted); self.assertEqual(own.content, "[deleted]"); self.assertIsNone(own.latitude)
        theirs = self.db.get(Post, other_post["id"])
        self.assertEqual(theirs.comment_count, 0)
        self.assertEqual(theirs.bookmark_count, 0)
        self.assertEqual(theirs.vote_score, 1)          # votes stay: other people's scores do not move
        self.assertEqual(self.count(Bookmark, Bookmark.user_id == self.author.id), 0)
        self.assertEqual(self.count(Block, Block.blocker_id == self.author.id), 0)
        self.assertEqual(self.count(FeedExposure, FeedExposure.viewer_id == self.author.id), 0)
        self.assertEqual(self.count(Notification, Notification.user_id == self.author.id), 0)
        message = self.db.scalar(select(DirectMessage).where(DirectMessage.sender_id == self.author.id))
        self.assertTrue(message.hidden_from_recipient); self.assertIsNone(message.encrypted_content)
        inbox = self.as_user(self.viewer).get(f"/api/messages/conversations/{convo['conversation']['id']}").json()["messages"]
        self.assertEqual(inbox, [])
        # The old session no longer works, and an admin cannot delete itself.
        self.assertEqual(author.get("/api/users/me").status_code, 401)
        self.assertEqual(self.as_user(self.admin).request("DELETE", "/api/users/me", json={"confirm": "reviewer"}).status_code, 409)

    def test_a_deleted_account_leaves_a_sealed_record_for_a_limited_time(self):
        # India's IT Rules 2021 ask an intermediary to keep registration details
        # 180 days after an account ends, and removed content 180 days for
        # investigations. Before: deleting the account right after a moderator
        # removed its post erased that post's text, photo and place for good.
        from app.models import DeletedAccountHold, Report
        from app.services.account import purge_holds, read_hold
        stored = self.db.get(User, self.author.id); stored.google_sid = "google-subject-1234"; self.db.commit()
        threat = self.write(self.author, title="Meet at the gate", content="A threat that a moderator removed", latitude=26.47, longitude=73.11)
        self.write(self.author, title="Quiet post", content="Nothing anybody reported here")
        self.assertEqual(self.as_user(self.viewer).post("/api/reports", json={"target_type": "post", "target_id": threat["id"], "description": "This threatens people at the gate"}).status_code, 200)
        report_id = self.db.scalar(select(Report.id).where(Report.target_id == threat["id"]))
        self.assertEqual(self.as_user(self.admin).post(f"/api/admin/reports/{report_id}/action", json={"action": "delete_content", "reason": "Threat"}).status_code, 200)

        response = self.as_user(self.author).request("DELETE", "/api/users/me", json={"confirm": "amber_lane"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["sealed_record_days"], 180)
        self.db.expire_all()
        hold = self.db.get(DeletedAccountHold, self.author.id)
        self.assertNotIn("amber_lane", hold.sealed)                 # encrypted: a database dump does not show it
        self.assertNotIn("google-subject-1234", hold.sealed)
        self.assertEqual((hold.purge_after - hold.deleted_at).days, 180)
        record = read_hold(self.db, self.author.id)
        self.assertEqual(record["account"]["alias"], "amber_lane")
        self.assertEqual(record["account"]["google_sid"], "google-subject-1234")
        self.assertEqual([p["content"] for p in record["posts"]], ["A threat that a moderator removed"])   # reported only
        self.assertEqual(record["posts"][0]["reports"][0]["status"], "delete_content")
        self.assertIsNotNone(record["posts"][0]["latitude"])
        self.assertEqual(self.db.get(Post, threat["id"]).content, "[deleted]")   # what people can see is gone as before
        # Erased once its time is up, not a second before.
        self.assertEqual(purge_holds(self.db, now=hold.purge_after - timedelta(seconds=1)), 0)
        self.assertEqual(purge_holds(self.db, now=hold.purge_after), 1)
        self.assertIsNone(read_hold(self.db, self.author.id))

    def test_with_the_hold_set_to_zero_nothing_is_kept(self):
        from app.models import DeletedAccountHold
        get_settings.cache_clear()
        try:
            with patch.dict(os.environ, {"DELETED_ACCOUNT_HOLD_DAYS": "0"}):
                response = self.as_user(self.author).request("DELETE", "/api/users/me", json={"confirm": "amber_lane"})
        finally:
            get_settings.cache_clear()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["sealed_record_days"], 0)
        self.assertEqual(self.count(DeletedAccountHold), 0)
        for bad in (-1, 3651):
            with self.assertRaises(RuntimeError):
                _check_deployment(Settings(session_secret="isolated-sheheri-regression-session-key", _env_file=None, deleted_account_hold_days=bad))

    def test_rate_limit_counters_can_be_shared_between_api_processes(self):
        # Before: always in each process's memory. With uvicorn --workers 2 a
        # script opening new connections got 120 sign-ups a minute through one
        # address instead of 60 (measured; 60 with RATE_LIMIT_STORAGE_URI=redis).
        import subprocess, sys
        def limiter_with(uri):
            code = ("from app.rate_limit import limiter\n"
                    "print(type(limiter._storage).__name__, limiter._in_memory_fallback_enabled)")
            env = {**os.environ, "DATABASE_URL": "sqlite://", "RATE_LIMIT_STORAGE_URI": uri}
            return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120,
                                  cwd=str(Path(__file__).resolve().parents[1]))
        default = limiter_with("memory://")
        self.assertEqual(default.stdout.split(), ["MemoryStorage", "False"], default.stderr[-400:])
        shared = limiter_with("redis://127.0.0.1:1/0")      # nothing listens there: the limiter connects lazily
        try:
            import redis  # noqa: F401
        except ImportError:   # without the client library the API refuses to start, saying what is missing
            self.assertNotEqual(shared.returncode, 0)
            self.assertIn("redis", shared.stderr)
        else:                 # shared counters, and per-process memory while Redis is unreachable
            self.assertEqual(shared.stdout.split(), ["RedisStorage", "True"], shared.stderr[-400:])

    def test_a_person_can_download_their_data(self):
        post = self.write(self.author, content="My kulhad chai review, written for the export test")
        viewer = self.as_user(self.viewer)
        viewer.post(f"/api/posts/{post['id']}/comments", json={"content": "Nice review"})
        viewer.post("/api/messages/conversations", json={"recipient_id": self.author.id, "content": "Where exactly?"})
        response = self.as_user(self.author).get("/api/users/me/export")
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response.headers["content-disposition"])
        data = response.json()
        self.assertEqual(data["account"]["alias"], "amber_lane")
        self.assertEqual(data["posts"][0]["content"], "My kulhad chai review, written for the export test")
        self.assertEqual(data["messages"][0]["messages"][0]["text"], "Where exactly?")
        self.assertNotIn("Nice review", [c["text"] for c in data["comments"]])   # someone else's comment


@unittest.skipUnless(HAVE_PILLOW, "Pillow is not installed")
class PhotoCleanupTests(unittest.TestCase):
    """Photos stored before the upload fix: metadata removed, pixels untouched."""

    def photo(self, fmt, **save):
        image = Image.new("RGB", (64, 48))
        image.putdata([(x * 4 % 256, y * 5 % 256, (x * y) % 256) for y in range(48) for x in range(64)])
        out = io.BytesIO(); image.save(out, fmt, **save)
        return out.getvalue()

    def pixels(self, data):
        with Image.open(io.BytesIO(data)) as image:
            return image.convert("RGB").tobytes()

    def test_a_jpeg_loses_gps_and_camera_but_keeps_pixels_and_orientation(self):
        from app.strip_photo_metadata import strip_metadata
        exif = Image.Exif(); exif[0x010F] = "Xiaomi"; exif[0x0112] = 6; exif[0x8825] = {1: "N", 2: (25.0, 35.0, 38.84)}
        original = self.photo("JPEG", quality=90, exif=exif)
        cleaned = strip_metadata(original)
        self.assertEqual(self.pixels(cleaned), self.pixels(original))
        with Image.open(io.BytesIO(cleaned)) as image:
            tags = image.getexif()
            self.assertNotIn(0x8825, tags); self.assertNotIn(0x010F, tags)
            self.assertEqual(tags.get(0x0112), 6)                # a portrait photo stays upright
        self.assertIsNone(strip_metadata(cleaned))                    # a second run finds nothing to do

    def test_png_and_webp_lose_their_metadata_chunks(self):
        from PIL import PngImagePlugin
        from app.strip_photo_metadata import strip_metadata
        info = PngImagePlugin.PngInfo(); info.add_text("Comment", "home, Patna")
        exif = Image.Exif(); exif[0x8825] = {1: "N", 2: (25.0, 35.0, 38.84)}
        png = self.photo("PNG", pnginfo=info, exif=exif)
        webp = self.photo("WEBP", lossless=True, exif=exif)
        for original in (png, webp):
            cleaned = strip_metadata(original)
            self.assertIsNotNone(cleaned)
            self.assertEqual(self.pixels(cleaned), self.pixels(original))
            with Image.open(io.BytesIO(cleaned)) as image:
                self.assertNotIn(0x8825, image.getexif())
                self.assertNotIn("Comment", image.info)
        self.assertIsNone(strip_metadata(self.photo("PNG")))      # nothing to remove: left alone

    def test_the_cleanup_reports_first_and_rewrites_only_when_asked(self):
        from app.strip_photo_metadata import run
        exif = Image.Exif(); exif[0x8825] = {1: "N", 2: (25.0, 35.0, 38.84)}
        with tempfile.TemporaryDirectory() as folder:
            dirty = Path(folder) / "a1.jpg"; dirty.write_bytes(self.photo("JPEG", exif=exif))
            (Path(folder) / "b2.jpg").write_bytes(self.photo("JPEG"))
            before = dirty.read_bytes()
            counts = run(False, folder=Path(folder))
            self.assertEqual((counts["local_checked"], counts["local_with_metadata"], counts["rewritten"]), (2, 1, 0))
            self.assertEqual(dirty.read_bytes(), before)
            counts = run(True, folder=Path(folder))
            self.assertEqual(counts["rewritten"], 1)
            self.assertEqual(run(False, folder=Path(folder))["local_with_metadata"], 0)

    def test_cloudinary_originals_are_replaced_under_the_same_public_id(self):
        from types import SimpleNamespace
        from app.strip_photo_metadata import run
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        exif = Image.Exif(); exif[0x8825] = {1: "N", 2: (25.0, 35.0, 38.84)}
        photo = self.photo("JPEG", exif=exif)
        with Session(engine) as session:
            author = User(anonymous_name="amber_lane"); session.add(author); session.flush()
            session.add(Post(user_id=author.id, title="Chai", content="Kulhad chai near the station", place="Patna", category="Food",
                             image_url="https://res.cloudinary.com/demo/image/upload/v1712/sheheri_uploads/abc123.jpg"))
            session.add(Post(user_id=author.id, title="Other", content="Someone else's cloud entirely", place="Patna", category="Food",
                             image_url="https://res.cloudinary.com/other/image/upload/v1/x/y.jpg"))
            session.commit()
            uploads = []
            settings = SimpleNamespace(cloudinary_cloud_name="demo")
            with tempfile.TemporaryDirectory() as folder:
                dry = run(False, folder=Path(folder), session=session, settings=settings, fetch=lambda url: photo, upload=lambda data, pid: uploads.append(pid))
                self.assertEqual((dry["cloud_checked"], dry["cloud_with_metadata"], uploads), (1, 1, []))
                done = run(True, folder=Path(folder), session=session, settings=settings, fetch=lambda url: photo, upload=lambda data, pid: uploads.append(pid))
        self.assertEqual((done["rewritten"], uploads), (1, ["sheheri_uploads/abc123"]))
        engine.dispose()


class TextRuleTests(unittest.TestCase):
    def test_clean_text_forms(self):
        self.assertEqual(clean_text("a‮b⁦c⁩d﻿"), "abcd")
        self.assertEqual(clean_text("x\ty\nz", multiline=False), "x y z")
        self.assertEqual(clean_text("क्‍ष"), "क्‍ष")      # ZWJ kept in text
        with self.assertRaises(ValueError):
            check_alias("क्‍षा")                                     # but not in an alias

    def test_an_alias_can_be_written_in_any_of_indias_main_scripts(self):
        # Before: English letters or Devanagari only, so a Tamil, Bengali or
        # Telugu speaker could not write an alias in their own script.
        for alias in ("தமிழ் பையன்", "রাহুল_৪", "తెలుగు_అబ్బాయి", "ਪੰਜਾਬੀ_ਮੁੰਡਾ", "മലയാളി", "ગુજરાતી", "राहुल_99"):
            self.assertEqual(check_alias(alias), alias)
        # Still one script per alias (a Bengali ৪ looks like an 8), and no punctuation or emoji.
        for alias in ("rahul_৪", "राहुल_rahul", "தமிழ்_ಕನ್ನಡ", "abc।", "abc😀", "شہری_لڑکا"):
            with self.assertRaises(ValueError, msg=alias):
                check_alias(alias)


if __name__ == "__main__":
    unittest.main()
