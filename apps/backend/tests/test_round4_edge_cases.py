"""Round 4: how ordinary people break things without meaning to.

Each test names what went wrong before the change, found by the edge-case run
(stress_test/edge_cases.py). Isolated like the other regressions: in-memory
SQLite, never the .env database.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import unicodedata
import unittest
from datetime import timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.database import Base, get_db
from app.dependencies import SESSION_COOKIE, issue_token
from app.models import Post, User, utcnow
from app.rate_limit import limiter
from app.routers import posts, users
from app.schemas import NULL_ISLAND, PlaceInput, PostCreate, PresenceInput
from app.services import retention
from app.spatial import distance_m
from app.text_rules import MAX_MARKS, clean_line, clean_text

VERSION = get_settings().privacy_notice_version
POST = {"title": "Chai near the gate", "content": "Who else is at the tea stall right now?", "place": "Sardarpura", "category": "Help",
        "latitude": 26.2375, "longitude": 73.0225}


class TextThatDrawsNothing(unittest.TestCase):
    def test_characters_that_draw_nothing_are_removed_and_a_blank_result_is_refused(self):
        # Before: eight Hangul fillers passed as a six-character title, and a
        # row of joiners as a post: an empty-looking card, or a blank alias.
        self.assertEqual(clean_line("x\u3164y\u2800z\u115f"), "xyz")
        for blank in ("\u3164" * 8, "\u200c" * 8, "\u200d\u200c" * 10, "\u0301" * 20, "\u2800 \u2800"):
            with self.assertRaises(ValueError, msg=repr(blank)):
                clean_text(blank)
        self.assertEqual(clean_text(""), "")                          # an empty optional field stays allowed
        self.assertEqual(clean_text("   "), "")

    def test_towers_of_combining_marks_are_cut_and_indian_scripts_are_untouched(self):
        # Before: "zalgo" text kept 100 marks on one letter, drawn over the
        # lines above and below it (other posts, the buttons).
        tower = "Z" + "\u0336\u0337\u0338\u0334" * 25 + "algo"
        cut = clean_line(tower)
        self.assertEqual(cut, "Z" + ("\u0336\u0337\u0338\u0334")[:MAX_MARKS] + "algo")
        for text in ("क़ुँवर साहब", "ज़िंदगी", "ক্ষমা", "ਖ਼ੁਸ਼ੀ", "ಕ್ಷೇತ್ರ", "Việt Nam", "👨\u200d👩\u200d👧 family", "🏴\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f flag"):
            self.assertEqual(clean_line(text), unicodedata.normalize("NFC", text), text)

    def test_direction_overrides_still_go(self):
        self.assertEqual(clean_line("Plain title \u202egnp.exe"), "Plain title gnp.exe")


class NullIsland(unittest.TestCase):
    def test_a_post_at_exactly_zero_zero_is_refused_with_a_useful_message(self):
        # Before: a phone without a GPS fix answered 0, 0 and the post was
        # filed in the Atlantic, where nobody nearby would ever see it.
        with self.assertRaises(ValidationError) as caught:
            PostCreate(**{**POST, "latitude": 0, "longitude": 0})
        self.assertIn(NULL_ISLAND, str(caught.exception))
        PostCreate(**{**POST, "latitude": 0, "longitude": 73.0225})     # the equator or the prime meridian alone are real places
        PostCreate(**{**POST, "latitude": None, "longitude": None})     # no position at all stays allowed

    def test_sos_presence_needs_a_real_position_only_when_switched_on(self):
        with self.assertRaises(ValidationError):
            PresenceInput(opt_in=True, latitude=0, longitude=0)
        PresenceInput(opt_in=False, latitude=0, longitude=0)

    def test_places_are_pinned_by_hand_and_keep_any_position(self):
        PlaceInput(name="Campus Food Court", category="restaurant", latitude=0, longitude=0)


class ApiEdges(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        old = utcnow() - timedelta(days=30)
        # "ज़रा": the nukta letter stored in its NFC form, ज + ़ (U+091C U+093C).
        self.hindi = User(anonymous_name=unicodedata.normalize("NFC", "ज़रा_dost"), created_at=old, consent_version=VERSION, consent_at=old)
        self.db.add(self.hindi); self.db.commit()
        app = FastAPI(); app.state.limiter = limiter
        limiter.enabled = False
        for router in (posts.router, users.router):
            app.include_router(router)

        def dependency():
            with Session(self.engine, expire_on_commit=False, autoflush=False) as session:
                yield session
        app.dependency_overrides[get_db] = dependency
        self.app = app

    def tearDown(self):
        limiter.reset()
        self.db.close(); self.engine.dispose()

    def as_user(self, user):
        client = TestClient(self.app)
        client.cookies.set(SESSION_COOKIE, issue_token(user.id))
        return client

    def test_a_hindi_alias_typed_with_another_keyboard_still_confirms_the_deletion(self):
        # Before: typing ज़ as one character (U+095B), as many Hindi keyboards
        # do, never matched the stored ज + nukta: the account could not be deleted.
        stored = self.hindi.anonymous_name
        self.assertEqual(stored[:2], "ज़")
        typed = "ज़" + stored[2:]
        self.assertNotEqual(typed, stored)
        r = self.as_user(self.hindi).request("DELETE", "/api/users/me", json={"confirm": typed})
        self.assertEqual(r.status_code, 200, r.text)

    def test_the_viewer_comes_with_the_server_clock(self):
        # Before: "5m ago" was worked out with the phone's clock; three days
        # ahead, every new post said "3d ago". The app now corrects by this.
        from datetime import datetime, timezone
        body = self.as_user(self.hindi).get("/api/users/me").json()
        self.assertTrue(body["server_time"].endswith("Z"))
        server = datetime.fromisoformat(body["server_time"][:-1]).replace(tzinfo=timezone.utc)
        self.assertLess(abs((datetime.now(timezone.utc) - server).total_seconds()), 5)

    def test_a_search_of_characters_that_draw_nothing_is_no_search_not_an_error(self):
        r = TestClient(self.app).get("/api/feed", params={"search": "\u3164\u3164\u3164\u3164"})
        self.assertEqual(r.status_code, 200, r.text)

    def test_the_age_statement_must_be_a_real_yes(self):
        # Before: "adult": "yes" (or 1, or "on") was read as true.
        visitor = TestClient(self.app)
        for odd in ("yes", 1, "true", "on"):
            r = visitor.post("/api/users/bootstrap", json={"consent": {"notice_version": VERSION, "adult": odd}})
            self.assertEqual(r.status_code, 422, (odd, r.text))
        self.assertEqual(visitor.post("/api/users/bootstrap", json={"consent": {"notice_version": VERSION, "adult": True}}).status_code, 200)

    def test_the_api_refuses_blank_looking_posts_and_null_island(self):
        client = self.as_user(self.hindi)
        self.assertEqual(client.post("/api/posts", json={**POST, "title": "\u3164" * 8}).status_code, 422)
        r = client.post("/api/posts", json={**POST, "latitude": 0, "longitude": 0})
        self.assertEqual(r.status_code, 422)
        self.assertIn("did not give a real position", r.text)
        self.assertEqual(client.post("/api/posts", json=POST).status_code, 200)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(Post)), 1)


def _gif(comments=0, comment_size=255):
    """A 1x1 GIF with this many comment blocks before its image."""
    import struct
    out = bytearray(b"GIF89a" + struct.pack("<HH", 1, 1) + bytes([0x80, 0, 0]) + b"\x00\x00\x00\xff\xff\xff")
    block = b"!\xfe" + bytes([comment_size]) + b"c" * comment_size + b"\x00"
    out += block * comments
    out += b"," + struct.pack("<HHHH", 0, 0, 1, 1) + b"\x00" + b"\x02\x02\x44\x01\x00" + b";"
    return bytes(out)


class PhotosFromStrangers(unittest.TestCase):
    def test_a_gif_stuffed_with_comments_is_refused_before_pillow_reads_it(self):
        # Before: 30,000 comment blocks (7.8 MB) took Pillow 12.3.0 9 s per
        # open, twice per upload: five uploads a minute kept a core busy.
        import time
        from app.services.images import ImageRejected, clean_image, gif_comments
        bomb = _gif(30000)
        self.assertEqual(gif_comments(bomb), (30000, 30000 * 255))
        started = time.perf_counter()
        with self.assertRaises(ImageRejected) as refused:
            clean_image(bomb)
        self.assertLess(time.perf_counter() - started, 1.0)
        self.assertIn("hidden text", str(refused.exception))
        data, mime, _ext = clean_image(_gif(1, 17))             # a GIF with one comment, as editors write
        self.assertEqual(mime, "image/gif")
        self.assertNotIn(b"cccc", data)                          # and the comment is not kept

    def test_only_the_four_formats_are_ever_decoded(self):
        # Pillow has decoders for dozens of formats, several with advisories in
        # October 2026 (TIFF, EPS, PDF, XBM, MIC, MSP). None of them runs now.
        import io
        from unittest.mock import patch
        from PIL import Image, TiffImagePlugin
        from app.services.images import ImageRejected, clean_image
        tiff = io.BytesIO(); Image.new("RGB", (8, 8)).save(tiff, "TIFF")
        with patch.object(TiffImagePlugin.TiffImageFile, "_open", side_effect=AssertionError("the TIFF decoder ran")):
            with self.assertRaises(ImageRejected):
                clean_image(tiff.getvalue())


class Housekeeping(unittest.TestCase):
    def test_one_failing_step_does_not_stop_the_others(self):
        # The standalone moderation worker (MODERATION_SWEEP_MINUTES=0) erased
        # nothing before: it ran the moderation sweep only.
        from unittest.mock import patch
        from app import housekeeping

        def down():
            raise RuntimeError("database away")
        calls = []
        steps = (("receipts", lambda: calls.append("receipts") or 1), ("holds", down),
                 ("retention", lambda: calls.append("retention") or {"feed_history": 2}))
        with patch.object(housekeeping, "STEPS", steps), self.assertLogs("sheheri.housekeeping", level="ERROR"):
            out = housekeeping.run_housekeeping()
        self.assertEqual(out, {"receipts": 1, "holds": "failed", "retention": {"feed_history": 2}})
        self.assertEqual(calls, ["receipts", "retention"])


class RetentionLock(unittest.TestCase):
    def test_without_postgresql_the_run_needs_no_lock(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        counts = retention.purge_expired_once(sessionmaker(bind=engine, expire_on_commit=False), get_settings())
        self.assertNotIn("skipped", counts)
        self.assertIn("media_deleted", counts)
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
