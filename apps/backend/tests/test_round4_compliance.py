"""Round 4 (October 2026): consent before an account, the age rule, grievances,
the rights a ban keeps, and erasing what is no longer needed.

Each test names what a person could get, or lose, before the change. Isolated
like the other regressions: in-memory SQLite, never the .env database.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import Settings, _check_deployment, get_settings
from app.database import Base, get_db
from app.dependencies import SESSION_COOKIE, issue_token
from app.models import (ConsentRecord, FeedExposure, Grievance, MediaDeletion, Notification, Post, Report, User,
                        utcnow)
from app.rate_limit import limiter
from app.routers import admin, legal, posts, users
from app.services import retention
from app.spatial import distance_m

VERSION = get_settings().privacy_notice_version
CONSENT = {"consent": {"notice_version": VERSION, "adult": True}}


class Round4Tests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        cloud = patch.object(get_settings(), "cloudinary_cloud_name", None)      # never a real Cloudinary account
        cloud.start(); self.addCleanup(cloud.stop)
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        old = utcnow() - timedelta(days=30)
        self.person = User(anonymous_name="amber_lane", created_at=old, consent_version=VERSION, consent_at=old,
                           privacy_reminded_at=utcnow(), rules_reminded_at=utcnow())
        self.other = User(anonymous_name="tea_tiger", created_at=old, consent_version=VERSION, consent_at=old)
        self.admin = User(anonymous_name="reviewer", is_admin=True, created_at=old, consent_version=VERSION, consent_at=old)
        self.db.add_all([self.person, self.other, self.admin]); self.db.commit()
        app = FastAPI(); app.state.limiter = limiter
        limiter.enabled = False
        for router in (posts.router, users.router, admin.router, legal.router):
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

    def count(self, model, *where):
        return self.db.scalar(select(func.count()).select_from(model).where(*where))

    def fresh(self, obj):
        self.db.expire_all()
        return self.db.get(type(obj), obj.id)

    # ── consent before an account ───────────────────────────────────────────

    def test_no_account_is_made_before_the_notice_is_accepted_by_an_adult(self):
        # Before: the first visit made an account at once, with no notice and
        # no question about age (DPDP Act 2023, sections 5, 6 and 9).
        before = self.count(User)
        visitor = TestClient(self.app)
        self.assertEqual(visitor.post("/api/users/bootstrap").status_code, 428)
        self.assertEqual(visitor.post("/api/users/bootstrap", json={"consent": {"notice_version": "2019-01", "adult": True}}).status_code, 409)
        refused = visitor.post("/api/users/bootstrap", json={"consent": {"notice_version": VERSION, "adult": False}})
        self.assertEqual(refused.status_code, 403)
        self.assertIn("18", refused.json()["detail"])
        self.assertEqual(self.count(User), before)                       # nothing was stored for any of them
        made = visitor.post("/api/users/bootstrap", json={"consent": {"notice_version": VERSION, "adult": True, "language": "hi"}})
        self.assertEqual(made.status_code, 200, made.text)
        me = made.json()["viewer"]
        self.assertEqual((me["consent"]["accepted_version"], me["consent"]["required"]), (VERSION, False))
        record = self.db.scalar(select(ConsentRecord).where(ConsentRecord.user_id == me["id"]))
        self.assertEqual((record.notice_version, record.adult_declared, record.language), (VERSION, True, "hi"))
        # The cookie now holds the account: a second call returns it, no new account.
        self.assertEqual(visitor.post("/api/users/bootstrap").json()["viewer"]["id"], me["id"])

    def test_an_account_from_before_the_notice_is_asked_once_and_the_answer_is_kept(self):
        older = User(anonymous_name="old_timer", created_at=utcnow() - timedelta(days=200)); self.db.add(older); self.db.commit()
        client = self.as_user(older)
        self.assertTrue(client.get("/api/users/me").json()["viewer"]["consent"]["required"])
        self.assertEqual(client.post("/api/users/me/consent", json={"notice_version": VERSION, "adult": False}).status_code, 403)
        accepted = client.post("/api/users/me/consent", json={"notice_version": VERSION, "adult": True})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertFalse(accepted.json()["viewer"]["consent"]["required"])
        # A new notice: asked again, and both acceptances stay on record.
        with patch.object(get_settings(), "privacy_notice_version", "2027-05"):
            self.assertTrue(client.get("/api/users/me").json()["viewer"]["consent"]["required"])
            client.post("/api/users/me/consent", json={"notice_version": "2027-05", "adult": True})
        self.assertEqual(self.count(ConsentRecord, ConsentRecord.user_id == older.id), 2)

    def test_reminders_come_back_every_year_and_every_three_months(self):
        # IT Rules 2021: rules and privacy policy at least once a year; since
        # 2026, the consequences of breaking the rules every three months.
        client = self.as_user(self.person)
        state = client.get("/api/users/me").json()["viewer"]["consent"]
        self.assertEqual((state["privacy_reminder_due"], state["rules_reminder_due"]), (False, False))
        stored = self.db.get(User, self.person.id)
        stored.rules_reminded_at = utcnow() - timedelta(days=91); stored.privacy_reminded_at = utcnow() - timedelta(days=366); self.db.commit()
        state = client.get("/api/users/me").json()["viewer"]["consent"]
        self.assertEqual((state["privacy_reminder_due"], state["rules_reminder_due"]), (True, True))
        self.assertFalse(client.post("/api/users/me/notices", json={"kind": "rules"}).json()["consent"]["rules_reminder_due"])
        self.assertEqual(client.post("/api/users/me/notices", json={"kind": "terms"}).status_code, 422)

    def test_a_profile_cannot_say_the_person_is_a_child(self):
        client = self.as_user(self.person)
        self.assertEqual(client.patch("/api/users/me", json={"age": 15}).status_code, 422)
        self.assertEqual(client.patch("/api/users/me", json={"age": 19}).status_code, 200)

    def test_a_first_google_sign_in_without_an_account_asks_for_consent_first(self):
        from app.routers.auth import _signed_in
        with Session(self.engine, expire_on_commit=False) as session:
            account, error = _signed_in(session, "google_sid", "google-subject-1", None)
            self.assertEqual((account, error), (None, "consent"))
            account, error = _signed_in(session, "google_sid", "google-subject-1", issue_token(self.person.id))
            self.assertEqual((account.id, error), (self.person.id, None))     # the account in use is linked, as before

    def test_settings_refuse_a_child_age_and_feed_history_shorter_than_moderation_needs(self):
        good = dict(session_secret="isolated-sheheri-regression-session-key", _env_file=None)
        for bad in (dict(minimum_age=16), dict(feed_history_days=3), dict(grievance_resolve_days=-1), dict(privacy_notice_version="")):
            with self.assertRaises(RuntimeError, msg=str(bad)):
                _check_deployment(Settings(**good, **bad))
        _check_deployment(Settings(**good, feed_history_days=0))         # 0 keeps it for good

    # ── grievances ──────────────────────────────────────────────────────────

    def test_anyone_can_complain_and_the_clock_follows_the_kind_of_complaint(self):
        # Before: no way to reach a grievance officer at all (IT Rules 2021, rule 3(2)).
        stranger = TestClient(self.app)
        body = {"category": "intimate_image", "description": "A morphed photo of me is posted in your app.", "target": "https://sheheri.app/post/pst_x"}
        self.assertEqual(stranger.post("/api/grievances", json=body).status_code, 422)      # no account: a contact is needed
        filed = stranger.post("/api/grievances", json={**body, "contact": "victim@example.com"})
        self.assertEqual(filed.status_code, 200, filed.text)
        ticket = filed.json()["grievance"]
        stored = self.db.get(Grievance, ticket["id"])
        self.assertAlmostEqual((stored.due_at - stored.created_at).total_seconds() / 3600, get_settings().grievance_urgent_hours, places=3)
        self.assertEqual(stranger.get(f"/api/grievances/{ticket['id']}", headers={"X-Ticket-Key": ticket["access_key"]}).json()["grievance"]["status"], "open")
        self.assertEqual(stranger.get(f"/api/grievances/{ticket['id']}", headers={"X-Ticket-Key": "guessed"}).status_code, 404)
        # The key is not read from the address: servers and proxies log addresses.
        self.assertEqual(stranger.get(f"/api/grievances/{ticket['id']}", params={"key": ticket["access_key"]}).status_code, 404)
        self.assertEqual(self.as_user(self.other).get(f"/api/grievances/{ticket['id']}").status_code, 404)     # not theirs
        # Every admin hears of it, marked urgent.
        alert = self.db.scalar(select(Notification).where(Notification.user_id == self.admin.id, Notification.kind == "grievance_new"))
        self.assertTrue(alert.summary.startswith("URGENT"))
        mine = self.as_user(self.person).post("/api/grievances", json={"category": "privacy", "description": "Please correct the place name on my old posts."},
                                              headers={"Idempotency-Key": "draft-grievance-1"}).json()["grievance"]
        self.assertNotIn("access_key", mine)
        # Sent again on a weak signal (the answer was lost): the same ticket, not a second one.
        again = self.as_user(self.person).post("/api/grievances", json={"category": "privacy", "description": "Please correct the place name on my old posts."},
                                               headers={"Idempotency-Key": "draft-grievance-1"})
        self.assertEqual((again.status_code, again.json()["grievance"]["id"]), (200, mine["id"]))
        self.assertEqual(self.db.scalar(select(func.count()).select_from(Grievance).where(Grievance.user_id == self.person.id)), 1)
        stored = self.db.get(Grievance, mine["id"])
        self.assertEqual((stored.due_at - stored.created_at).days, get_settings().grievance_resolve_days)
        removal = self.as_user(self.person).post("/api/grievances", json={"category": "content", "description": "This post shares my phone number."}).json()["grievance"]
        stored = self.db.get(Grievance, removal["id"])
        self.assertAlmostEqual((stored.due_at - stored.created_at).total_seconds() / 3600, get_settings().grievance_removal_hours, places=3)

    def test_the_officer_answers_from_the_queue_and_the_person_is_told(self):
        person = self.as_user(self.person)
        later = person.post("/api/grievances", json={"category": "other", "description": "The map does not load in my town."}).json()["grievance"]
        urgent = person.post("/api/grievances", json={"category": "impersonation", "description": "Someone uses my name and photo here."}).json()["grievance"]
        officer = self.as_user(self.admin)
        self.assertEqual(person.get("/api/admin/grievances").status_code, 403)
        queue = officer.get("/api/admin/grievances").json()["grievances"]
        self.assertEqual([g["id"] for g in queue], [urgent["id"], later["id"]])            # the earliest deadline first
        self.assertEqual(officer.post(f"/api/admin/grievances/{urgent['id']}", json={"status": "resolved"}).status_code, 422)
        done = officer.post(f"/api/admin/grievances/{urgent['id']}", json={"status": "resolved", "response": "Removed the posts and suspended the account."})
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(officer.post(f"/api/admin/grievances/{urgent['id']}", json={"status": "rejected", "response": "x"}).status_code, 409)
        told = self.db.scalar(select(Notification).where(Notification.user_id == self.person.id, Notification.kind == "grievance"))
        self.assertIn(urgent["id"], told.summary)
        tickets = {g["id"]: g for g in person.get("/api/grievances/mine").json()["grievances"]}
        self.assertEqual((tickets[urgent["id"]]["status"], tickets[urgent["id"]]["response"]), ("resolved", "Removed the posts and suspended the account."))

    def test_a_banned_account_keeps_its_rights_to_its_data_and_to_appeal(self):
        # Before: a ban answered 403 everywhere, also to "give me my data",
        # "delete my account" and "I want to appeal".
        banned = User(anonymous_name="banned_one", is_banned=True, moderation_status="banned", consent_version=VERSION); self.db.add(banned); self.db.commit()
        client = self.as_user(banned)
        self.assertEqual(client.get("/api/users/me").status_code, 403)                     # the app itself stays closed
        self.assertEqual(client.post("/api/posts", json={"title": "x", "content": "y", "place": "z", "category": "Help"}).status_code, 403)
        self.assertEqual(client.get("/api/users/me/account-status").json(), {"id": banned.id, "alias": "banned_one", "status": "banned", "banned": True})
        self.assertEqual(client.get("/api/users/me/export").status_code, 200)
        appeal = client.post("/api/grievances", json={"category": "account", "description": "I was banned by mistake, please review."})
        self.assertEqual(appeal.status_code, 200, appeal.text)
        self.assertEqual(client.request("DELETE", "/api/users/me", json={"confirm": "banned_one"}).status_code, 200)
        self.assertTrue(self.fresh(banned).is_deleted)

    def test_the_legal_pages_say_what_the_server_does(self):
        details = TestClient(self.app).get("/api/legal").json()
        self.assertEqual(details["notice_version"], VERSION)
        self.assertEqual(details["retention"]["feed_history_days"], get_settings().feed_history_days)
        with patch.object(get_settings(), "grievance_officer_name", None):
            self.assertIn("GRIEVANCE_OFFICER_NAME", TestClient(self.app).get("/api/legal").json()["missing"])
        # GRIEVANCE_OFFICER_NAME= (left empty in .env) is not a name: the pages
        # then say "not published yet" instead of showing a blank.
        with patch.object(get_settings(), "grievance_officer_name", "  "), patch.object(get_settings(), "grievance_email", "officer@example.in"), \
                patch.object(get_settings(), "privacy_contact_email", ""):
            details = TestClient(self.app).get("/api/legal").json()
        self.assertIsNone(details["grievance_officer"]["name"])
        self.assertIn("GRIEVANCE_OFFICER_NAME", details["missing"])
        self.assertEqual(details["privacy_contact"]["email"], "officer@example.in")

    # ── erasing what is no longer needed ────────────────────────────────────

    def post(self, author, **values):
        row = Post(user_id=author.id, title=values.pop("title", "Chai near the gate"), content=values.pop("content", "Who else is at the tea stall?"),
                   place="Main gate", category="Food", **values)
        self.db.add(row); self.db.commit()
        return row

    def test_old_feed_history_notifications_and_closed_tickets_are_erased_and_recent_ones_kept(self):
        now = utcnow()
        old_post, new_post = self.post(self.other), self.post(self.other)
        self.db.add_all([FeedExposure(post_id=old_post.id, viewer_id=self.person.id, created_at=now - timedelta(days=400)),
                         FeedExposure(post_id=new_post.id, viewer_id=self.person.id, created_at=now - timedelta(days=3)),
                         Notification(user_id=self.person.id, kind="vote", target_type="post", target_id=old_post.id, summary="old", created_at=now - timedelta(days=400)),
                         Notification(user_id=self.person.id, kind="vote", target_type="post", target_id=new_post.id, summary="new", created_at=now - timedelta(days=2)),
                         Grievance(category="other", description="old and closed", status="resolved", created_at=now - timedelta(days=500),
                                   due_at=now - timedelta(days=493), closed_at=now - timedelta(days=400)),
                         Grievance(category="other", description="still open", status="open", created_at=now - timedelta(days=500), due_at=now - timedelta(days=493))])
        self.db.commit()
        counts = retention.purge_expired(self.db, get_settings(), now)
        self.assertEqual((counts["feed_history"], counts["notifications"], counts["grievances"]), (1, 1, 1))
        self.assertEqual(self.count(FeedExposure), 1)
        self.assertEqual(self.count(Notification), 1)
        self.assertEqual(self.db.scalars(select(Grievance.description)).all(), ["still open"])

    def test_an_expired_24_hour_post_is_erased_later_unless_it_was_reported(self):
        # Before: hidden when it ran out, then kept for good with its place.
        now = utcnow()
        keep = get_settings().expired_post_keep_days
        gone = self.post(self.person, is_ephemeral=True, created_at=now - timedelta(days=keep + 2), expires_at=now - timedelta(days=keep + 1),
                         latitude=26.47, longitude=73.11, image_url="/uploads/expired.jpg")
        recent = self.post(self.person, is_ephemeral=True, created_at=now - timedelta(days=2), expires_at=now - timedelta(days=1))
        reported = self.post(self.person, is_ephemeral=True, created_at=now - timedelta(days=keep + 2), expires_at=now - timedelta(days=keep + 1))
        self.db.add(Report(target_type="post", target_id=reported.id, reporter_id=self.other.id, description="Threatening post", created_at=now - timedelta(days=keep + 1)))
        self.db.commit()
        self.assertEqual(retention.purge_expired(self.db, get_settings(), now)["expired_posts"], 1)
        erased = self.fresh(gone)
        self.assertEqual((erased.title, erased.content, erased.latitude, erased.image_url, erased.is_deleted), ("[expired]", "[expired]", None, None, True))
        self.assertEqual(self.fresh(recent).title, "Chai near the gate")
        self.assertEqual(self.fresh(reported).title, "Chai near the gate")
        self.assertIsNotNone(self.db.get(MediaDeletion, "/uploads/expired.jpg"))           # its photo goes from storage too

    def test_a_deleted_posts_photo_is_erased_from_storage_unless_something_else_uses_it(self):
        # Before: deleting a post cleared the link, and the photo stayed online
        # at its address for anyone who had it.
        with tempfile.TemporaryDirectory() as folder:
            files = {name: Path(folder) / name for name in ("mine.jpg", "shared.jpg", "reported.jpg")}
            for path in files.values():
                path.write_bytes(b"\xff\xd8 photo")
            mine = self.post(self.person, image_url="/uploads/mine.jpg")
            shared = self.post(self.person, image_url="/uploads/shared.jpg")
            self.post(self.other, image_url="/uploads/shared.jpg")                          # someone else's post shows the same file
            flagged = self.post(self.person, image_url="/uploads/reported.jpg")
            self.db.add(Report(target_type="post", target_id=flagged.id, reporter_id=self.other.id, description="Fake news here")); self.db.commit()
            client = self.as_user(self.person)
            for row in (mine, shared, flagged):
                self.assertEqual(client.request("DELETE", f"/api/posts/{row.id}").status_code, 200)
            self.db.expire_all()
            counts = retention.erase_queued_media(self.db, get_settings(), folder=Path(folder))
            self.assertEqual((counts["deleted"], counts["still_in_use"]), (1, 1))
            self.assertFalse(files["mine.jpg"].exists())
            self.assertTrue(files["shared.jpg"].exists())
            # A reported post's photo is evidence: it waits 180 days.
            self.assertTrue(files["reported.jpg"].exists())
            waiting = self.db.get(MediaDeletion, "/uploads/reported.jpg")
            self.assertGreater(waiting.delete_after, utcnow() + timedelta(days=179))
            retention.erase_queued_media(self.db, get_settings(), utcnow() + timedelta(days=181), folder=Path(folder))
            self.assertFalse(files["reported.jpg"].exists())

    def test_a_deleted_account_and_a_replaced_profile_photo_leave_no_photos_behind(self):
        self.post(self.person, image_url="/uploads/a.jpg")
        client = self.as_user(self.person)
        self.assertEqual(client.patch("/api/users/me", json={"profile_image": "/uploads/face1.jpg"}).status_code, 200)
        client.patch("/api/users/me", json={"profile_image": "/uploads/face2.jpg"})
        self.assertIsNotNone(self.db.get(MediaDeletion, "/uploads/face1.jpg"))
        self.assertEqual(client.request("DELETE", "/api/users/me", json={"confirm": "amber_lane"}).status_code, 200)
        self.db.expire_all()
        self.assertEqual({m.url for m in self.db.scalars(select(MediaDeletion))}, {"/uploads/face1.jpg", "/uploads/face2.jpg", "/uploads/a.jpg"})

    def test_media_outside_this_service_is_never_queued_and_a_path_cannot_escape_uploads(self):
        retention.queue_media(self.db, "https://elsewhere.example/a.jpg")
        retention.queue_media(self.db, "/uploads/../app/main.py")
        self.db.commit()
        self.assertEqual(self.count(MediaDeletion), 0)                                         # neither is ours to delete


if __name__ == "__main__":
    unittest.main()
