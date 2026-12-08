"""Isolated regressions: never connect to .env's remote database."""
import os
os.environ.update(DATABASE_URL="sqlite://", ACTIVE_DB_TARGET="local", SESSION_SECRET="isolated-sheheri-regression-session-key", AUTO_SEED_DEMO="false", SOS_SMS_ENABLED="false")

import unittest
from datetime import timedelta
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.dependencies import issue_token
from app.models import AuraHistory, AuraReward, Bookmark, Comment, FeedExposure, Place, PlaceEdit, Post, Report, User, Vote, LifetimeInteraction, AuraSnapshot, AuraPenalty, ModerationAction, utcnow
from app.models_sos import EmergencyPresence, PushOutbox, PushSubscription, SmsBinding
from app.rate_limit import limiter
from app.routers import moderation, places, posts, sos, users
from app.services.feed import build_feed
from app.services.social import build_trending, create_report, toggle_bookmark, toggle_vote, handle_report_action
from app.reconcile_aura import reconcile
from app.services.aura import lifetime_summary, refresh_aura, publish_aura, reputation_inputs
from app.migrate_lifetime_aura import migrate
from app.aura_worker import run_batch
from app.spatial import distance_m, point_text, within_expression


class ExploreRegressionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False, autoflush=False)
        self.author = User(anonymous_name="amber_lane", aura=0)
        self.viewer = User(anonymous_name="paper_plane")
        self.admin = User(anonymous_name="reviewer", is_admin=True)
        self.db.add_all([self.author, self.viewer, self.admin]); self.db.commit()
        app = FastAPI(); app.state.limiter = limiter
        limiter.enabled = False
        for router in (posts.router, places.router, moderation.router, sos.router, users.router):
            app.include_router(router)
        def dependency():
            with Session(self.engine, expire_on_commit=False, autoflush=False) as session:
                yield session
        app.dependency_overrides[get_db] = dependency
        self.client = TestClient(app)
        self.login(self.viewer)

    def tearDown(self):
        self.client.close(); self.db.close(); self.engine.dispose()

    def login(self, user):
        self.client.cookies.set("sheheri_session", issue_token(user.id))

    def post(self, **values):
        defaults = dict(user_id=self.author.id, title="A local question", content="Anyone know what is happening around here?", place="Campus", category="Campus", latitude=0, longitude=0, location=point_text(0, 0))
        defaults.update(values)
        row = Post(**defaults); self.db.add(row); self.db.commit(); return row

    def place(self, **values):
        defaults = dict(name="Campus Food Court", category="restaurant", aliases=["fc", "foodcourt"], latitude=0, longitude=0, location=point_text(0, 0), creator_id=self.author.id, status="pending")
        defaults.update(values); row = Place(**defaults); self.db.add(row); self.db.commit(); return row

    def feed(self, **kwargs):
        args = dict(session=self.db, viewer_id=self.viewer.id, search=None, category=None, place=None, sort="fresh", limit=3, cursor=None, user_lat=None, user_lng=None)
        args.update(kwargs); return build_feed(**args)

    def test_cursor_ties_no_skips_or_duplicates(self):
        stamp = utcnow() - timedelta(hours=1)
        expected = {self.post(created_at=stamp).id for _ in range(9)}
        found = []; cursor = None
        while True:
            page = self.feed(cursor=cursor); found.extend(p["id"] for p in page["posts"])
            cursor = page["next_cursor"]
            if not cursor: break
        self.assertEqual(set(found), expected); self.assertEqual(len(found), 9)

    def test_new_post_does_not_move_existing_cursor(self):
        for i in range(7): self.post(created_at=utcnow() - timedelta(minutes=i + 1))
        first = self.feed(); newest = self.post()
        second = self.feed(cursor=first["next_cursor"])
        self.assertNotIn(newest.id, {p["id"] for p in second["posts"]})
        self.assertFalse({p["id"] for p in first["posts"]} & {p["id"] for p in second["posts"]})

    def test_radius_applies_before_pagination_including_old_posts(self):
        near = self.post(created_at=utcnow() - timedelta(days=10), longitude=.002)
        for _ in range(65): self.post(longitude=.1)
        page = self.feed(user_lat=0, user_lng=0, radius_m=500)
        self.assertEqual([p["id"] for p in page["posts"]], [near.id])
        # 222.4 m, given in 50 m steps: the post has no listed place.
        self.assertEqual(page["posts"][0]["distance_m"], 200.0)
        self.assertIsNone(page["posts"][0]["latitude"])

    def test_expired_deleted_blocked_and_banned_posts_hidden(self):
        self.post(expires_at=utcnow() - timedelta(seconds=1)); self.post(is_deleted=True)
        keep = self.post()
        self.assertEqual([p["id"] for p in self.feed()["posts"]], [keep.id])
        self.author.is_banned = True; self.db.commit()
        self.assertEqual(self.feed()["posts"], [])

    def test_cursor_bound_to_radius_and_signature(self):
        for _ in range(4): self.post()
        page = self.feed(user_lat=0, user_lng=0, radius_m=500)
        with self.assertRaises(HTTPException): self.feed(cursor=page["next_cursor"], user_lat=0, user_lng=0, radius_m=1000)
        with self.assertRaises(HTTPException): self.feed(cursor="not-a-valid-cursor")

    def test_coordinate_validation(self):
        self.assertEqual(self.client.get("/api/feed?user_lat=91&user_lng=0").status_code, 422)
        self.assertEqual(self.client.get("/api/feed?radius_m=500").status_code, 422)
        self.assertEqual(self.client.get("/api/feed?user_lat=0").status_code, 422)

    def test_pending_place_private_in_list_and_direct_read(self):
        place = self.place()
        self.assertEqual(self.client.get("/api/places/" + place.id).status_code, 404)
        self.assertEqual(self.client.get("/api/places?lat=0&lng=0").json()["places"], [])
        self.login(self.author)
        self.assertEqual(self.client.get("/api/places/" + place.id).status_code, 200)
        self.assertEqual(len(self.client.get("/api/places?lat=0&lng=0").json()["places"]), 1)
        self.login(self.admin)
        self.assertEqual(len(self.client.get("/api/admin/places").json()["places"]), 1)

    def test_short_alias_duplicate_match_and_radius(self):
        self.place(status="approved")
        payload = dict(name="FC", category="restaurant", latitude=0, longitude=.0002)
        self.assertEqual(len(self.client.post("/api/places/check", json=payload).json()["candidates"]), 1)
        payload["longitude"] = .001
        self.assertEqual(self.client.post("/api/places/check", json=payload).json()["candidates"], [])

    def test_approval_reward_exactly_once(self):
        place = self.place(); self.login(self.admin)
        first = self.client.post(f"/api/admin/places/{place.id}/review", json={"action": "approve"})
        second = self.client.post(f"/api/admin/places/{place.id}/review", json={"action": "approve"})
        self.assertEqual(first.status_code, 200, first.text); self.assertTrue(first.json()["rewarded"]); self.assertFalse(second.json()["rewarded"])
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 100)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraReward)), 1)

    def test_duplicate_approval_blocked_and_non_admin_forbidden(self):
        self.place(status="approved"); duplicate = self.place(name="Foodcourt")
        self.assertEqual(self.client.post(f"/api/admin/places/{duplicate.id}/review", json={"action": "approve"}).status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/places/{duplicate.id}/review", json={"action": "approve"}).status_code, 409)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraReward)), 0)

    def test_pending_place_cannot_receive_public_posts(self):
        place = self.place()
        r = self.client.post("/api/posts", json={"title": "A local question", "content": "Can anyone help with this place?", "place": place.name, "place_id": place.id, "category": "Campus"})
        self.assertEqual(r.status_code, 404)

    def test_similar_distinct_place_requires_admin_explanation(self):
        self.place(status="approved"); nearby = self.place(name="Foodcourt")
        self.login(self.admin)
        url = f"/api/admin/places/{nearby.id}/review"
        self.assertEqual(self.client.post(url, json={"action": "approve", "confirmed_distinct": True}).status_code, 422)
        r = self.client.post(url, json={"action": "approve", "confirmed_distinct": True, "reason": "Separate counter on the opposite floor"})
        self.assertEqual(r.status_code, 200, r.text)

    def test_suggested_edit_does_not_overwrite_until_review(self):
        place = self.place(status="approved")
        payload = dict(name="Corrected Food Court", category="restaurant", latitude=0, longitude=0)
        response = self.client.post(f"/api/places/{place.id}/edits", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        self.db.refresh(place); self.assertEqual(place.name, "Campus Food Court")
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/place-edits/{response.json()['edit_id']}/review", json={"action": "approve"}).status_code, 200)
        self.db.refresh(place); self.assertEqual(place.name, "Corrected Food Court")
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraReward)), 0)

    def test_discoverer_credit_can_be_hidden(self):
        place = self.place(status="approved"); self.login(self.author)
        r = self.client.patch(f"/api/places/{place.id}/credit", json={"show_credit": False})
        self.assertEqual(r.status_code, 200); self.assertIsNone(r.json()["place"]["discoverer"])

    def test_clear_vote_keeps_lifetime_aura(self):
        post = self.post()
        toggle_vote(self.db, self.viewer.id, "post", post.id, 1)
        toggle_vote(self.db, self.viewer.id, "post", post.id, 0)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)
        self.db.refresh(post); self.assertEqual(post.vote_score, 0)

    def test_vote_set_retry_and_every_transition(self):
        post = self.post()
        states = [(v, 0, v) for v in (1, 1, -1, -1, 0, 0, -1, 1, 0)]
        for state, aura, score in states:
            r = self.client.post('/api/votes', json={'target_type': 'post', 'target_id': post.id, 'value': state})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()['target']['viewer_vote'], state or None)
            self.db.refresh(self.author); self.db.refresh(self.viewer); self.db.refresh(post)
            self.assertEqual(self.author.aura, aura); self.assertEqual(post.vote_score, score)
            self.assertEqual(self.viewer.aura, 0)

    def test_own_vote_forbidden_and_single_save_earns_no_aura(self):
        post = self.post(); self.login(self.author)
        self.assertEqual(self.client.post('/api/votes', json={'target_type': 'post', 'target_id': post.id, 'value': 1}).status_code, 400)
        for _ in range(4): toggle_bookmark(self.db, self.author.id, post.id)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)
        for _ in range(4): toggle_bookmark(self.db, self.viewer.id, post.id)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)

    def test_vote_save_state_persists_in_detail_and_profile(self):
        post = self.post()
        toggle_vote(self.db, self.viewer.id, 'post', post.id, 1)
        saved = toggle_bookmark(self.db, self.viewer.id, post.id)
        self.assertTrue(saved['post']['viewer_bookmarked']); self.assertEqual(saved['post']['viewer_vote'], 1)
        detail = self.client.get('/api/posts/' + post.id).json()['post']
        self.assertTrue(detail['viewer_bookmarked']); self.assertEqual(detail['viewer_vote'], 1)
        profile = self.client.get(f'/api/users/{self.viewer.id}/profile').json()
        self.assertTrue(profile['bookmarks'][0]['viewer_bookmarked'])
        self.assertEqual(profile['bookmarks'][0]['viewer_vote'], 1)
    def test_single_dislike_does_not_change_aura(self):
        post = self.post(); self.author.aura = 0; self.db.commit()
        toggle_vote(self.db, self.viewer.id, 'post', post.id, -1)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)
        toggle_vote(self.db, self.viewer.id, 'post', post.id, 0)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)

    def test_comment_vote_author_only_and_idempotent(self):
        post = self.post(); reply = Comment(post_id=post.id, user_id=self.author.id, content='A useful reply'); self.db.add(reply); self.db.commit()
        for _ in range(3): toggle_vote(self.db, self.viewer.id, 'comment', reply.id, 1)
        self.db.refresh(self.author); self.db.refresh(self.viewer)
        self.assertEqual(self.author.aura, 0); self.assertEqual(self.viewer.aura, 0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraHistory)), 0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(LifetimeInteraction)), 1)

    def actors(self, count):
        rows = [User(anonymous_name=f"actor_{i}_{utcnow().timestamp()}", created_at=utcnow()-timedelta(days=14)) for i in range(count)]
        self.db.add_all(rows); self.db.commit(); return rows

    def test_votes_wait_for_batch_and_first_activity_survives_toggles(self):
        post = self.post(); actors = self.actors(5)
        for actor in actors[:4]: toggle_vote(self.db, actor.id, 'post', post.id, 1)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)
        result, _ = toggle_vote(self.db, actors[4].id, 'post', post.id, 1)
        self.assertEqual(result['author']['aura'], 0)
        publish_aura(self.db, self.author.id); self.db.commit()
        for state in (0, -1, 1, 0, 1): toggle_vote(self.db, actors[4].id, 'post', post.id, state)
        summary = lifetime_summary(self.db, self.author.id)
        self.assertEqual(summary['totals'], dict(likes=5, dislikes=0, bookmarks=0))
        self.assertEqual(self.author.aura, 5)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraHistory)), 1)

    def test_same_person_many_posts_replies_only_one_profile_contribution(self):
        for _ in range(8):
            post = self.post(); toggle_vote(self.db, self.viewer.id, 'post', post.id, 1)
            toggle_bookmark(self.db, self.viewer.id, post.id)
        reply = Comment(post_id=post.id, user_id=self.author.id, content='A reply')
        self.db.add(reply); self.db.commit()
        toggle_vote(self.db, self.viewer.id, 'comment', reply.id, 1)
        summary = lifetime_summary(self.db, self.author.id)
        self.assertEqual(summary['totals'], dict(likes=9, dislikes=0, bookmarks=8))
        self.assertEqual(summary['unique_people'], dict(likes=1, dislikes=0, bookmarks=1))
        self.assertEqual(self.author.aura, 0)

    def test_bookmarks_alone_and_resaving_cannot_farm(self):
        post = self.post(); actors = self.actors(3)
        for actor in actors: toggle_bookmark(self.db, actor.id, post.id)
        publish_aura(self.db, self.author.id); self.db.commit()
        self.assertEqual(self.author.aura, 0)
        for _ in range(10): toggle_bookmark(self.db, actors[0].id, post.id)
        toggle_bookmark(self.db, self.author.id, post.id)
        self.assertEqual(lifetime_summary(self.db, self.author.id)['totals']['bookmarks'], 3)
        self.assertEqual(self.author.aura, 0)

    def test_dislike_milestone_and_zero_floor_not_reversal_bonus(self):
        post = self.post(); actors = self.actors(10)
        for actor in actors[:5]: toggle_vote(self.db, actor.id, 'post', post.id, -1)
        self.assertEqual(self.author.aura, 0)
        for actor in actors[:5]: toggle_vote(self.db, actor.id, 'post', post.id, 0)
        for actor in actors[5:]: toggle_vote(self.db, actor.id, 'post', post.id, 1)
        publish_aura(self.db, self.author.id); self.db.commit()
        self.assertEqual(self.author.aura, 5)
        self.assertEqual(lifetime_summary(self.db, self.author.id)['unique_people']['dislikes'], 5)

    def test_discovery_and_batch_recalculate_without_double_rewards(self):
        place = self.place(); post = self.post(); self.login(self.admin)
        self.client.post(f'/api/admin/places/{place.id}/review', json={'action': 'approve'})
        for actor in self.actors(5): toggle_vote(self.db, actor.id, 'post', post.id, 1)
        for _ in range(3): refresh_aura(self.db, self.author.id)
        self.db.commit(); self.assertEqual(self.author.aura, 105)
        self.assertEqual(lifetime_summary(self.db, self.author.id)['discovery_aura'], 100)

    def test_snapshot_same_bucket_retry_and_next_bucket_latest_vote(self):
        post = self.post(); actors = self.actors(5)
        for a in actors: toggle_vote(self.db, a.id, 'post', post.id, 1)
        now = utcnow()
        first = publish_aura(self.db, self.author.id, now=now); self.db.commit()
        self.assertEqual(self.author.aura, 5)
        for a in actors: toggle_vote(self.db, a.id, 'post', post.id, -1)
        retry = publish_aura(self.db, self.author.id, now=now); self.db.commit()
        self.assertEqual(first.id, retry.id); self.assertEqual(self.author.aura, 5)
        next_snapshot = publish_aura(self.db, self.author.id, now=now+timedelta(minutes=15)); self.db.commit()
        self.assertEqual(self.author.aura, 0); self.assertNotEqual(first.id, next_snapshot.id)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraSnapshot)), 2)
        self.assertEqual(self.db.scalar(select(func.sum(AuraHistory.change)).where(AuraHistory.user_id == self.author.id)), 0)

    def test_snapshot_transaction_rolls_back_score_history_and_receipt_publication(self):
        post = self.post()
        for actor in self.actors(5): toggle_vote(self.db, actor.id, 'post', post.id, 1)
        with self.assertRaises(RuntimeError):
            with self.db.begin_nested():
                publish_aura(self.db, self.author.id)
                raise RuntimeError('simulated interruption before commit')
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraSnapshot)), 0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraHistory)), 0)

    def test_current_state_loader_combines_vote_save_and_stable_receipt(self):
        post = self.post(); actors = self.actors(5)
        for a in actors:
            toggle_vote(self.db, a.id, 'post', post.id, 1)
            toggle_bookmark(self.db, a.id, post.id)
        result = reputation_inputs(self.db, self.author, utcnow())
        self.assertEqual(len(result['breakdown']), 1)
        self.assertEqual(result['breakdown'][0]['voters'], 5)
        self.assertEqual(result['breakdown'][0]['bookmarks'], 5)
        self.assertEqual(result['display_aura'], 10)
        for a in actors: toggle_vote(self.db, a.id, 'post', post.id, 0)
        self.assertEqual(reputation_inputs(self.db, self.author, utcnow())['display_aura'], 0)
        self.assertEqual(lifetime_summary(self.db, self.author.id)['totals']['likes'], 5)

    def test_author_soft_deletion_does_not_erase_negative_reputation(self):
        positive = self.post(created_at=utcnow()-timedelta(days=2)); negative = self.post()
        actors = self.actors(10)
        for a in actors: toggle_vote(self.db, a.id, 'post', positive.id, 1)
        for a in actors[:5]: toggle_vote(self.db, a.id, 'post', negative.id, -1)
        before = reputation_inputs(self.db, self.author, utcnow())['raw_aura']
        negative.is_deleted = True; self.db.commit()
        self.assertEqual(reputation_inputs(self.db, self.author, utcnow())['raw_aura'], before)

    def test_age_weighting_and_admin_hold_release_are_audited(self):
        post = self.post(); actors = self.actors(5)
        for a in actors: toggle_vote(self.db, a.id, 'post', post.id, 1)
        url = f'/api/admin/aura/users/{actors[0].id}/eligibility'
        self.assertEqual(self.client.post(url,json={'eligible':False,'reason':'Suspected coordinated voting'}).status_code,403)
        self.login(self.admin)
        first=self.client.post(url,json={'eligible':False,'reason':'Suspected coordinated voting'})
        retry=self.client.post(url,json={'eligible':False,'reason':'Suspected coordinated voting'})
        self.assertEqual(first.status_code,200); self.assertTrue(first.json()['changed']); self.assertFalse(retry.json()['changed'])
        self.db.expire_all()
        held=reputation_inputs(self.db,self.db.get(User,self.author.id),utcnow())
        self.assertEqual(held['breakdown'][0]['voters'],4)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(ModerationAction)),1)
        self.client.post(url,json={'eligible':True,'reason':'Reviewed activity is legitimate'})
        self.db.expire_all()
        self.assertEqual(reputation_inputs(self.db,self.db.get(User,self.author.id),utcnow())['breakdown'][0]['voters'],5)

    def test_moderator_content_penalty_once_across_multiple_reports(self):
        post = self.post(); actors = self.actors(5)
        for a in actors: toggle_vote(self.db, a.id, 'post', post.id, 1)
        publish_aura(self.db,self.author.id); self.db.commit()
        create_report(self.db,self.viewer.id,'post',post.id,'Needs moderator review')
        create_report(self.db,self.admin.id,'post',post.id,'Another valid report')
        reports=self.db.scalars(select(Report).where(Report.target_id==post.id)).all()
        for report in reports: handle_report_action(self.db,self.admin.id,report.id,'delete_content','Reviewed community policy violation')
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraPenalty)),1)
        self.db.refresh(self.author); self.assertEqual(self.author.aura,0)
        self.assertEqual(reputation_inputs(self.db,self.author,utcnow())['moderation_penalty'],10)

    def test_worker_restart_and_profile_status_share_published_score(self):
        post=self.post()
        for a in self.actors(5): toggle_vote(self.db,a.id,'post',post.id,1)
        factory=lambda: Session(self.engine,expire_on_commit=False,autoflush=False)
        first=run_batch(factory); count=self.db.scalar(select(func.count()).select_from(AuraSnapshot))
        second=run_batch(factory)
        self.assertEqual(first['failed'],0); self.assertEqual(second['failed'],0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraSnapshot)),count)
        self.login(self.author)
        data=self.client.get(f'/api/users/{self.author.id}/profile').json()
        self.assertEqual(data['stats']['aura'],5)
        self.assertEqual(data['viewer']['aura'],5)
        self.assertEqual(data['posts'][0]['author']['aura'],5)
        self.assertEqual(data['aura_status']['policy_version'],'karma-v2.1')
        self.assertFalse(data['aura_status']['delayed'])
        self.assertEqual(data['lifetime_interactions']['totals']['likes'],5)

    def test_failed_profile_does_not_block_worker_and_retries_safely(self):
        from unittest.mock import patch
        import app.aura_worker as worker
        factory=lambda: Session(self.engine,expire_on_commit=False,autoflush=False)
        original=worker.publish_aura
        def broken(session,user_id,**kwargs):
            if user_id==self.author.id: raise RuntimeError('simulated worker failure')
            return original(session,user_id,**kwargs)
        with patch.object(worker,'publish_aura',broken), self.assertLogs('sheheri.aura',level='ERROR'):
            result=worker.run_batch(factory)
        self.assertEqual(result['failed'],1)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraSnapshot)),2)
        self.assertEqual(worker.run_batch(factory)['failed'],0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(AuraSnapshot)),3)

    def test_migration_preview_rolls_back_then_imports_once(self):
        post = self.post(); self.author.aura = 500
        self.db.add(Vote(user_id=self.viewer.id, target_type='post', target_id=post.id, net_addition=1))
        self.db.add(Bookmark(user_id=self.viewer.id, post_id=post.id)); self.db.commit()
        changes = migrate(self.db)
        self.assertEqual(next(r for r in changes if r['user_id'] == self.author.id)['after'], 0)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 500)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(LifetimeInteraction)), 0)
        migrate(self.db, apply=True); migrate(self.db, apply=True)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(LifetimeInteraction)), 2)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)

    def test_profile_returns_received_lifetime_not_own_saved_totals(self):
        post = self.post(); toggle_vote(self.db, self.viewer.id, 'post', post.id, 1)
        toggle_bookmark(self.db, self.viewer.id, post.id)
        self.login(self.author)
        data = self.client.get(f'/api/users/{self.author.id}/profile').json()
        self.assertEqual(data['lifetime_interactions']['totals'], dict(likes=1, dislikes=0, bookmarks=1))
        self.assertEqual(data['stats']['bookmarks'], 0)
        self.assertEqual(data['stats']['aura'], 0)

    def test_backfill_preserves_first_vote_when_current_stance_changed(self):
        post = self.post()
        toggle_vote(self.db, self.viewer.id, 'post', post.id, -1)
        toggle_vote(self.db, self.viewer.id, 'post', post.id, 1)
        migrate(self.db, apply=True)
        self.assertEqual(lifetime_summary(self.db, self.author.id)['totals'], dict(likes=0, dislikes=1, bookmarks=0))

    def test_legacy_cleanup_cannot_change_lifetime_balance(self):
        post = self.post()
        toggle_vote(self.db, self.viewer.id, 'post', post.id, 1)
        self.db.add(AuraHistory(user_id=self.author.id, target_id=post.id, target_type='post', change=10, reason='story bookmarked'))
        self.db.commit(); self.assertEqual(reconcile(self.db, apply=True), [])
        self.assertEqual(self.author.aura, 0)

    def test_moderator_adjustment_and_ban_override_lifetime_score(self):
        post = self.post()
        for actor in self.actors(5): toggle_vote(self.db, actor.id, 'post', post.id, 1)
        self.db.add(AuraHistory(user_id=self.author.id, target_id=post.id, target_type='post', change=-10, reason='content removed by moderator: policy violation'))
        refresh_aura(self.db, self.author.id); self.assertEqual(self.author.aura, 0)
        self.author.is_banned = True; self.db.commit()
        refresh_aura(self.db, self.author.id); self.assertEqual(self.author.aura, 0)

    def test_legacy_bonus_correction_is_read_only_then_once(self):
        self.author.aura = 140
        for change, reason in [(10, 'story bookmarked'), (1, 'community participation (upvote)'), (100, 'First discoverer: approved place')]:
            self.db.add(AuraHistory(user_id=self.author.id, target_id=self.author.id, target_type='user', change=change, reason=reason))
        self.db.commit()
        self.assertEqual(reconcile(self.db)[0]['change'], -11)
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 140)
        reconcile(self.db, apply=True); self.db.refresh(self.author); self.assertEqual(self.author.aura, 129)
        self.assertEqual(reconcile(self.db, apply=True), [])

    def test_profile_includes_only_own_places_and_rules(self):
        self.place(status='approved'); self.place(); self.place(creator_id=self.viewer.id, name='My place')
        self.login(self.author)
        data = self.client.get(f'/api/users/{self.author.id}/profile').json()
        self.assertEqual(data['stats']['discoveries'], 1); self.assertEqual(data['stats']['pending_places'], 1)
        self.assertEqual(len(data['discoveries']), 2)
        self.assertEqual(data['aura_rules']['casting_votes'], 0); self.assertEqual(data['aura_rules']['publish_minutes'], 15)

    def test_alias_conflict_does_not_silently_change_identity(self):
        r = self.client.patch('/api/users/me', json={'anonymous_name': self.author.anonymous_name})
        self.assertEqual(r.status_code, 409)
        self.db.refresh(self.viewer); self.assertEqual(self.viewer.anonymous_name, 'paper_plane')

    def test_approval_does_not_restore_banned_contributor_aura(self):
        place = self.place(); self.author.is_banned = True; self.author.aura = 0; self.db.commit(); self.login(self.admin)
        r = self.client.post(f'/api/admin/places/{place.id}/review', json={'action': 'approve'})
        self.assertEqual(r.status_code, 200); self.assertFalse(r.json()['rewarded'])
        self.db.refresh(self.author); self.assertEqual(self.author.aura, 0)

    def test_duplicate_reports_and_views_do_not_increment(self):
        post = self.post()
        for _ in range(5): create_report(self.db, self.viewer.id, "post", post.id, "This needs moderator review")
        self.db.refresh(post); self.assertEqual(post.report_count, 1); self.assertFalse(post.is_deleted)
        for _ in range(3): self.assertEqual(self.client.post(f"/api/posts/{post.id}/view").status_code, 200)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(FeedExposure)), 1)

    def test_ghost_posts_private_even_with_direct_url(self):
        post = self.post(); self.author.moderation_status = "ghost_mode"; self.db.commit()
        self.assertEqual(self.feed()["posts"], [])
        self.assertEqual(self.client.get("/api/posts/" + post.id).status_code, 404)
        self.login(self.author)
        self.assertEqual(self.client.get("/api/posts/" + post.id).status_code, 200)
        self.assertEqual(len(self.feed(viewer_id=self.author.id)["posts"]), 1)

    def test_moderated_content_hidden_from_other_public_surfaces(self):
        ghost_post = self.post(place="Hidden place")
        visible_post = self.post(user_id=self.viewer.id)
        self.db.add(Comment(post_id=visible_post.id, user_id=self.author.id, content="Hidden reply"))
        self.db.add(Bookmark(user_id=self.viewer.id, post_id=ghost_post.id))
        self.author.moderation_status = "ghost_mode"; self.db.commit()
        detail = self.client.get("/api/posts/" + visible_post.id).json()
        self.assertEqual(detail["comments"], [])
        self.assertEqual(self.client.get(f"/api/users/{self.viewer.id}/profile").json()["bookmarks"], [])
        self.assertNotIn("Hidden place", {p["name"] for p in build_trending(self.db)["top_places"]})
        self.assertEqual(self.client.post("/api/votes", json={"target_type": "post", "target_id": ghost_post.id, "value": 1}).status_code, 404)
        self.assertEqual(self.client.post(f"/api/posts/{ghost_post.id}/comments", json={"content": "This should be hidden"}).status_code, 404)

    def test_detailed_profile_is_private(self):
        self.assertEqual(self.client.get(f"/api/users/{self.author.id}/profile").status_code, 403)
        self.login(self.author)
        self.assertEqual(self.client.get(f"/api/users/{self.author.id}/profile").status_code, 200)

    def test_moderation_ratio_requires_sample_and_admin_ban_resets_aura(self):
        post = self.post(); create_report(self.db, self.viewer.id, "post", post.id, "Moderator review requested")
        self.assertEqual(moderation.moderation_evidence(self.db)[0]["suggested_tier"], 0)
        self.db.refresh(self.author); self.assertFalse(self.author.is_banned)
        self.login(self.admin)
        r = self.client.post(f"/api/admin/users/{self.author.id}/moderation", json={"action": "banned", "reason": "Confirmed repeated abuse"})
        self.assertEqual(r.status_code, 200); self.db.refresh(self.author); self.assertEqual(self.author.aura, 0); self.assertTrue(self.author.is_banned)

    def test_sos_disabled_without_gateway(self):
        self.assertEqual(self.client.post("/api/sos/sms", json={"text": "SOS"}).status_code, 503)

    def test_sos_verified_sender_radius_opt_in_and_idempotence(self):
        self.db.add(SmsBinding(sender_digest=sos.sender_digest("+919999999999"), user_id=self.author.id))
        self.db.add(EmergencyPresence(user_id=self.viewer.id, latitude=0, longitude=.002, location=point_text(0, .002), opt_in=True))
        self.db.add(PushSubscription(endpoint_hash="a" * 64, user_id=self.viewer.id, subscription={}))
        self.db.commit()
        payload = sos.SmsPayload(provider_message_id="gateway-test-1", sender="+919999999999", text=f"SOS {self.author.id} 0 0")
        event1, first = sos.ingest_sms(self.db, payload); event2, second = sos.ingest_sms(self.db, payload)
        self.assertTrue(first); self.assertFalse(second); self.assertEqual(event1.id, event2.id)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PushOutbox)), 1)
        payload.text = f"SOS {self.viewer.id} 0 0"
        with self.assertRaises(HTTPException): sos.ingest_sms(self.db, payload)

    def test_postgis_query_compiles_with_geography_and_meters(self):
        class PostgresSession:
            def get_bind(self):
                class Bind:
                    dialect = postgresql.dialect()
                return Bind()
        sql = str(select(Post.id).where(within_expression(PostgresSession(), Post, 26.47, 73.11, 500)).compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("ST_DWithin", sql); self.assertIn("ST_Point(73.11, 26.47)", sql); self.assertIn("geography(POINT,4326)", sql)


if __name__ == "__main__":
    unittest.main()
