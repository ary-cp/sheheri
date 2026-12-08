"""Merchant authorization, ownership, expiry and additive upgrade regressions.

SQLite is isolated in memory. Optional PostgreSQL tests use a newly-created
private schema in a database ending in _test; existing schemas are untouched.
"""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-business-regression-key", AUTO_SEED_DEMO="false")

from datetime import timedelta
from pathlib import Path
import re
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.database import Base, get_db, init_db
from app.dependencies import issue_token
from app.models import Block, BusinessReview, FlashOffer, Place, Post, User, utcnow
from app.rate_limit import limiter
from app.routers import business, places, posts
from app.services.social import serialize_user
from app.spatial import distance_m, point_text

REGISTRATION = dict(business_name="Campus Cafe", business_category="Cafe & Food", business_phone="+919876543210", business_address="Campus market, Jodhpur")
DEAL = dict(title="Coffee break", description="20% off coffee. Minimum spend Rs 100.", discount_tag="20% OFF")
PG_URL = os.environ.get("SHEHERI_TEST_POSTGRES_URL", "")


class BusinessTests(unittest.TestCase):
    def make_engine(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        @event.listens_for(engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        return engine

    def setUp(self):
        self.engine = self.make_engine()
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        self.merchant = User(anonymous_name="shop_alias")
        self.citizen = User(anonymous_name="local_alias")
        self.admin = User(anonymous_name="reviewer", is_admin=True)
        self.db.add_all([self.merchant, self.citizen, self.admin]); self.db.commit()
        self.place = Place(name="Campus Cafe", category="cafe", status="approved", latitude=26.471, longitude=73.114, location=point_text(26.471, 73.114))
        self.other_place = Place(name="Other Cafe", category="cafe", status="approved", latitude=27.471, longitude=73.114, location=point_text(27.471, 73.114))
        self.db.add_all([self.place, self.other_place]); self.db.commit()
        api = FastAPI(); api.state.limiter = limiter
        self.previous_limiter_enabled = limiter.enabled; limiter.enabled = False
        for router in (business.router, places.router, posts.router):
            api.include_router(router)
        def dependency():
            with Session(self.engine, expire_on_commit=False, autoflush=False) as session:
                yield session
        api.dependency_overrides[get_db] = dependency
        self.client = TestClient(api)
        self.login(self.merchant)

    def tearDown(self):
        self.client.close(); self.db.close(); limiter.enabled = self.previous_limiter_enabled
        self.engine.dispose()

    def login(self, user):
        self.client.cookies.set("sheheri_session", issue_token(user.id))

    def register(self):
        response = self.client.post("/api/business/register", json=REGISTRATION)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def approve(self):
        self.register(); self.login(self.admin)
        response = self.client.post(f"/api/admin/businesses/{self.merchant.id}/verify", json=dict(action="approve", place_id=self.place.id, reason="Ownership checked with merchant"))
        self.assertEqual(response.status_code, 200, response.text)
        self.login(self.merchant)

    def offer(self, **changes):
        response = self.client.post("/api/business/offers", json={**DEAL, "place_id": self.place.id, **changes})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["offer"]

    def test_registration_is_pending_and_cannot_self_verify(self):
        self.assertEqual(self.register()["status"], "pending")
        self.assertEqual(self.client.post("/api/business/register", json={**REGISTRATION, "is_verified_business": True}).status_code, 422)
        self.assertEqual(self.client.post("/api/business/offers", json=DEAL).status_code, 403)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(f"/api/business/{self.merchant.id}").status_code, 404)
        self.assertEqual(self.client.post("/api/business/register", json=REGISTRATION).status_code, 401)

    def test_only_admin_can_verify_and_claim_places(self):
        self.register()
        payload = dict(action="approve", place_id=self.place.id, reason="Ownership checked with merchant")
        self.assertEqual(self.client.post(f"/api/admin/businesses/{self.merchant.id}/verify", json=payload).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/businesses").status_code, 403)
        self.login(self.admin)
        self.assertEqual(len(self.client.get("/api/admin/businesses").json()["businesses"]), 1)
        payload["place_id"] = self.other_place.id
        self.other_place.status = "pending"; self.db.commit()
        self.assertEqual(self.client.post(f"/api/admin/businesses/{self.merchant.id}/verify", json=payload).status_code, 422)

    def test_place_ownership_conflict_does_not_verify_second_shop(self):
        self.approve(); self.login(self.citizen); self.register(); self.login(self.admin)
        response = self.client.post(f"/api/admin/businesses/{self.citizen.id}/verify", json=dict(action="approve", place_id=self.place.id, reason="Checked duplicate ownership request"))
        self.assertEqual(response.status_code, 409)
        self.db.refresh(self.citizen); self.assertFalse(self.citizen.is_verified_business)

    def test_offer_requires_owned_approved_place_and_public_badges(self):
        self.approve()
        self.assertEqual(self.client.post("/api/business/offers", json={**DEAL, "place_id": self.other_place.id}).status_code, 422)
        offer = self.offer()
        self.assertTrue(offer["business"]["is_verified_business"])
        self.db.refresh(self.merchant)
        summary = serialize_user(self.merchant)
        self.assertTrue(summary["is_verified_business"])
        self.assertNotIn("business_phone", summary)
        self.assertNotIn("business_address", summary)
        self.assertTrue(self.client.get(f"/api/places/{self.place.id}").json()["place"]["business"]["is_verified_business"])
        self.db.add(Post(user_id=self.merchant.id, title="A cafe update", content="We are open for coffee this evening.", place=self.place.name, place_id=self.place.id, category="Local")); self.db.commit()
        self.assertTrue(self.client.get("/api/feed").json()["posts"][0]["author"]["is_verified_business"])
        self.assertEqual(self.db.scalar(select(func.count()).select_from(BusinessReview)), 1)

    def test_default_24_hours_and_expiry_validation(self):
        self.approve(); before = utcnow(); offer = self.offer()
        from datetime import datetime
        expiry = datetime.fromisoformat(offer["expires_at"].removesuffix("Z"))
        self.assertTrue(before + timedelta(hours=24) <= expiry <= utcnow() + timedelta(hours=24))
        for timestamp in ((utcnow() - timedelta(minutes=1)).isoformat() + "Z", (utcnow() + timedelta(hours=25)).isoformat() + "Z", (utcnow() + timedelta(hours=1)).isoformat()):
            self.assertEqual(self.client.post("/api/business/offers", json={**DEAL, "expires_at": timestamp}).status_code, 422)
        self.assertEqual(self.client.post("/api/business/offers", json={**DEAL, "title": "   "}).status_code, 422)

    def test_nearby_spatial_filter_and_invalid_coordinates(self):
        self.approve(); offer = self.offer()
        response = self.client.get("/api/business/offers/nearby", params=dict(lat=26.471, lng=73.114, radius_m=500))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["offers"][0]["id"], offer["id"])
        self.assertLess(response.json()["offers"][0]["distance_m"], 1)
        # Nonzero distances catch a query that merely returns a constant or
        # fails to apply radius filtering to the linked place's location.
        self.place.latitude += .001
        self.place.location = point_text(self.place.latitude, self.place.longitude)
        self.db.commit()
        moved = self.client.get("/api/business/offers/nearby?lat=26.471&lng=73.114&radius_m=500").json()["offers"][0]
        self.assertTrue(100 < moved["distance_m"] < 120)
        self.assertEqual(self.client.get("/api/business/offers/nearby?lat=26.471&lng=73.114&radius_m=50").json()["offers"], [])
        self.assertEqual(self.client.get("/api/business/offers/nearby?lat=27.471&lng=73.114&radius_m=500").json()["offers"], [])
        for query in ("lat=26.471", "lat=91&lng=0", "radius_m=-1", "limit=101"):
            self.assertEqual(self.client.get("/api/business/offers/nearby?" + query).status_code, 422)

    def test_expired_inactive_and_moderated_offers_hidden_on_all_reads(self):
        self.approve(); offer = self.offer(); row = self.db.get(FlashOffer, offer["id"])
        for reason in ("expired", "inactive", "unverified", "ghost", "banned", "deleted", "unapproved", "unlinked"):
            row.created_at = utcnow() - timedelta(days=2); row.expires_at = utcnow() + timedelta(hours=1); row.is_active = True
            self.merchant.is_verified_business = True; self.merchant.is_banned = False; self.merchant.is_deleted = False; self.merchant.moderation_status = "active"
            self.place.status = "approved"; self.place.business_id = self.merchant.id
            if reason == "expired": row.expires_at = utcnow() - timedelta(seconds=1)
            if reason == "inactive": row.is_active = False
            if reason == "unverified": self.merchant.is_verified_business = False
            if reason == "ghost": self.merchant.moderation_status = "ghost_mode"
            if reason == "banned": self.merchant.is_banned = True
            if reason == "deleted": self.merchant.is_deleted = True
            if reason == "unapproved": self.place.status = "pending"
            if reason == "unlinked": self.place.business_id = None
            self.db.commit()
            with self.subTest(reason=reason):
                self.assertEqual(self.client.get("/api/business/offers/nearby").json()["offers"], [])
                self.client.cookies.clear()
                profile = self.client.get(f"/api/business/{self.merchant.id}")
                self.assertTrue(profile.status_code == 404 or profile.json()["offers"] == [])
                self.login(self.merchant)

    def test_ghost_mode_is_not_revealed_to_the_merchant_and_its_offers_stay_hidden(self):
        # A shadowban is never shown to its owner. Registering and publishing used
        # to answer 403 in ghost mode, which told the merchant. They now answer as
        # for anyone, and the offer stays out of every public listing.
        self.approve()
        self.merchant.moderation_status = "ghost_mode"; self.db.commit()
        self.assertEqual(self.register()["status"], "verified")
        self.offer()
        self.login(self.citizen)
        self.assertEqual(self.client.get("/api/business/offers/nearby").json()["offers"], [])
        profile = self.client.get(f"/api/business/{self.merchant.id}")
        self.assertTrue(profile.status_code == 404 or profile.json()["offers"] == [])
        self.merchant.moderation_status = "banned"; self.merchant.is_banned = True; self.db.commit()
        self.login(self.merchant)
        self.assertEqual(self.client.post("/api/business/offers", json={**DEAL, "place_id": self.place.id}).status_code, 403)   # a ban is no secret

    def test_unchanged_registration_is_idempotent_changed_identity_ends_offers(self):
        self.approve(); self.offer(); self.assertEqual(self.register()["status"], "verified")
        self.assertEqual(len(self.client.get("/api/business/offers/nearby").json()["offers"]), 1)
        result = self.client.post("/api/business/register", json={**REGISTRATION, "business_name": "Different Cafe"})
        self.assertEqual(result.json()["status"], "pending")
        self.assertEqual(self.client.get("/api/business/offers/nearby").json()["offers"], [])
        self.assertFalse(self.db.scalar(select(FlashOffer.is_active)))

    def test_revoke_removes_badge_claim_and_offers(self):
        self.approve(); self.offer(); self.login(self.admin)
        response = self.client.post(f"/api/admin/businesses/{self.merchant.id}/verify", json=dict(action="revoke", reason="Merchant ownership no longer valid"))
        self.assertEqual(response.status_code, 200)
        self.db.refresh(self.place); self.db.refresh(self.merchant)
        self.assertIsNone(self.place.business_id); self.assertFalse(serialize_user(self.merchant)["is_verified_business"])
        self.assertEqual(self.client.get("/api/business/offers/nearby").json()["offers"], [])

    def test_active_limit_end_permissions_and_block_filter(self):
        self.approve(); offers = [self.offer() for _ in range(5)]
        self.assertEqual(self.client.post("/api/business/offers", json=DEAL).status_code, 409)
        limited = self.client.get("/api/business/offers/nearby?limit=2").json()
        self.assertEqual(len(limited["offers"]), 2); self.assertTrue(limited["has_more"])
        self.login(self.citizen)
        self.assertEqual(self.client.patch(f"/api/business/offers/{offers[0]['id']}/end").status_code, 404)
        self.db.add(Block(blocker_id=self.citizen.id, blocked_id=self.merchant.id)); self.db.commit()
        self.assertEqual(self.client.get("/api/business/offers/nearby").json()["offers"], [])
        self.login(self.merchant)
        for _ in range(2): self.assertEqual(self.client.patch(f"/api/business/offers/{offers[0]['id']}/end").status_code, 200)
        self.offer()

    def test_additive_upgrade_preserves_existing_user_and_is_repeatable(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE business_reviews"); conn.exec_driver_sql("DROP TABLE flash_offers")
            conn.exec_driver_sql("DROP INDEX ix_users_is_verified_business"); conn.exec_driver_sql("DROP INDEX ix_places_business_id")
            for column in ("is_verified_business", "business_name", "business_category", "business_phone", "business_address"):
                conn.exec_driver_sql("ALTER TABLE users DROP COLUMN " + column)
            if self.engine.dialect.name == "sqlite":
                # SQLite cannot DROP a column named by a table-level FK. Build
                # the legacy empty places table without that column/constraint.
                legacy = str(CreateTable(Place.__table__).compile(self.engine))
                legacy = re.sub(r"\n\tbusiness_id VARCHAR\(40\),", "", legacy)
                legacy = re.sub(r",\s*FOREIGN KEY\(business_id\) REFERENCES users \(id\)", "", legacy)
                conn.exec_driver_sql("DROP TABLE places")
                conn.exec_driver_sql(legacy)
            else:
                conn.exec_driver_sql("ALTER TABLE places DROP COLUMN business_id")
        if self.engine.dialect.name == "sqlite":
            with patch("app.database.engine", self.engine):
                init_db(); init_db()
        else:
            sql = (Path(__file__).resolve().parents[1] / "migrations/008_business_offers.sql").read_text()
            with self.engine.begin() as conn:
                conn.exec_driver_sql(sql); conn.exec_driver_sql(sql)
        inspector = inspect(self.engine)
        self.assertIn("flash_offers", inspector.get_table_names())
        self.assertIn("ix_users_is_verified_business", [i["name"] for i in inspector.get_indexes("users")])
        self.db.expire_all(); self.assertEqual(self.db.get(User, self.merchant.id).anonymous_name, "shop_alias")
        self.assertFalse(self.db.get(User, self.merchant.id).is_verified_business)
        if self.engine.dialect.name == "sqlite":
            self.db.expunge(self.place)
            self.place = Place(name="Upgraded Cafe", category="cafe", status="approved", latitude=26.471, longitude=73.114, location=point_text(26.471, 73.114))
            self.db.add(self.place); self.db.commit()
        self.approve(); self.offer()


@unittest.skipUnless(PG_URL, "No isolated PostgreSQL test URL configured")
class BusinessPostgresTests(BusinessTests):
    def make_engine(self):
        url = make_url(PG_URL)
        if not url.drivername.startswith("postgresql") or not (url.database or "").endswith("_test"):
            self.fail("Business PostgreSQL tests require a database ending in _test")
        self.schema = "sheheri_business_" + uuid4().hex
        admin_engine = create_engine(PG_URL)
        with admin_engine.begin() as conn:
            conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS postgis")
            conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            conn.exec_driver_sql('CREATE SCHEMA "' + self.schema + '"')
        admin_engine.dispose()
        # Explicit schema translation is essential: create_all's has_table
        # otherwise sees public tables through search_path and skips creating
        # isolated ones when the test database already has a public schema.
        test_engine = create_engine(PG_URL, connect_args={"options": f"-csearch_path={self.schema},public"},
                                    execution_options={"schema_translate_map": {None: self.schema}})
        def cleanup():
            test_engine.dispose()
            engine = create_engine(PG_URL)
            with engine.begin() as conn:
                conn.exec_driver_sql('DROP SCHEMA "' + self.schema + '" CASCADE')
            engine.dispose()
        self.addCleanup(cleanup)
        return test_engine
