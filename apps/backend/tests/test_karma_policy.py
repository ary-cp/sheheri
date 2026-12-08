"""Pure karma-policy tests: no database, network, or live balance changes."""
import unittest
from datetime import datetime, timedelta, timezone
from app.services.karma import Account, Content, Discovery, Interaction, account_weight, calculate_aura, content_score


class KarmaPolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 6, 12, tzinfo=timezone.utc)
        self.owner = Account('author', self.now - timedelta(days=30))
        self.people = [Account(f'a{i}', self.now - timedelta(days=14)) for i in range(10)]
        self.post = Content('p1', 'author')

    def score(self, events, **values):
        inputs = dict(owner=self.owner, accounts=self.people, contents=[self.post], interactions=events, discoveries=[], now=self.now)
        inputs.update(values)
        return calculate_aura(**inputs)

    def event(self, i, vote=1, saved=False, content='p1'):
        return Interaction(self.people[i].id, content, vote, saved, self.now - timedelta(hours=1))

    def test_reference_example(self):
        events = [self.event(i, 1 if i < 8 else -1, i < 3) for i in range(10)]
        result = self.score(events)
        self.assertAlmostEqual(result['discussion_aura'], 10 * __import__('math').log2(2.5))
        self.assertEqual(result['display_aura'], 10)

    def test_diminishing_returns_and_bounds(self):
        self.assertGreater(content_score(20, 0, 0, 20) - content_score(10, 0, 0, 10), content_score(110, 0, 0, 110) - content_score(100, 0, 0, 100))
        self.assertEqual(content_score(1e100, 0, 1e100, 100), 100)
        self.assertEqual(content_score(0, 1e100, 0, 100), -30)

    def test_toggling_returns_same_score_not_cumulative_rewards(self):
        base = [self.event(i) for i in range(5)]
        initial = self.score(base)['raw_aura']
        for _ in range(10):
            self.score([*base[:-1], self.event(4, -1)])
            self.score([*base[:-1], self.event(4, 0)])
            self.assertEqual(self.score(base)['raw_aura'], initial)

    def test_duplicate_latest_states_rejected(self):
        with self.assertRaises(ValueError): self.score([self.event(0), self.event(0)])

    def test_quorum_and_no_bookmark_only_farming(self):
        self.assertEqual(self.score([self.event(0), self.event(1)])['display_aura'], 0)
        self.assertEqual(self.score([self.event(i, 0, True) for i in range(10)])['display_aura'], 0)
        self.assertLess(content_score(2, 5, 100, 7), 0)

    def test_account_age_and_ban(self):
        self.assertEqual(account_weight(Account('new', self.now - timedelta(hours=23)), self.now), 0)
        self.assertEqual(account_weight(Account('young', self.now - timedelta(days=2)), self.now), .25)
        self.assertEqual(account_weight(Account('old', self.now - timedelta(days=10), banned=True), self.now), 0)
        self.assertEqual(account_weight(Account('deleted', self.now - timedelta(days=10), deleted=True), self.now), 0)

    def test_self_foreign_and_invalidated_content_excluded(self):
        events = [self.event(i) for i in range(5)]
        self.assertEqual(self.score(events, contents=[Content('p1', 'author', invalidated=True)])['display_aura'], 0)
        self.assertEqual(self.score(events, contents=[Content('p1', 'someone_else')])['display_aura'], 0)
        self.assertEqual(self.score([Interaction('author', 'p1', 1, True, self.now)], accounts=[self.owner])['display_aura'], 0)

    def test_daily_pair_cap_stable_under_input_order_and_vote_removal(self):
        posts = [Content(f'p{i}', 'author') for i in range(7)]
        events = [self.event(i, content=p.id) for p in posts for i in range(3)]
        original = self.score(events, contents=posts)
        reversed_result = self.score(list(reversed(events)), contents=posts)
        self.assertEqual(original['display_aura'], reversed_result['display_aura'])
        self.assertEqual(len(original['breakdown']), 5)
        removed = [Interaction(e.actor_id, e.content_id, 0 if e.content_id == 'p0' else e.vote, False, e.first_seen_at) for e in events]
        updated = self.score(removed, contents=posts)
        self.assertEqual({r['content_id'] for r in updated['breakdown']}, {f'p{i}' for i in range(5)})

    def test_peer_can_help_again_on_a_later_day(self):
        posts = [Content(f'p{i}', 'author') for i in range(6)]
        events = [Interaction(self.people[i].id, p.id, 1, False, self.now - timedelta(days=2 if p.id != 'p5' else 1)) for p in posts for i in range(3)]
        self.assertEqual(len(self.score(events, contents=posts)['breakdown']), 6)

    def test_discovery_unique_owner_filtered_and_zero_floor(self):
        rewards = [Discovery('place1', 'author'), Discovery('place1', 'author'), Discovery('place2', 'other'), Discovery('place3', 'author', False)]
        self.assertEqual(self.score([], discoveries=rewards)['display_aura'], 100)
        self.assertEqual(self.score([], moderation_penalty=100)['display_aura'], 0)
        banned = Account('author', self.owner.created_at, banned=True)
        self.assertEqual(self.score([], owner=banned, discoveries=rewards)['display_aura'], 0)

    def test_save_bonus_cannot_exceed_quarter_of_vote_contribution(self):
        base = content_score(8, 2, 0, 10)
        self.assertLessEqual(content_score(8, 2, 10000, 10), base * 1.25)

    def test_young_account_quorum_needs_sufficient_weight(self):
        self.assertEqual(content_score(.75, 0, .75, 3), 0)
        held = Account('held', self.now - timedelta(days=14), vote_eligible=False)
        self.assertEqual(account_weight(held, self.now), 0)

    def test_author_creation_day_cap_and_negative_content_retained(self):
        people = [Account(f'x{i}', self.now - timedelta(days=14)) for i in range(20)]
        posts = [Content(f'p{i}', 'author', created_at=self.now-timedelta(days=1)) for i in range(5)]
        events = [Interaction(a.id, p.id, 1, True, self.now-timedelta(hours=1)) for a in people for p in posts]
        result = self.score(events, accounts=people, contents=posts)
        self.assertEqual(result['discussion_aura'], 50)

    def test_moderator_removed_content_keeps_negative_but_loses_positive(self):
        removed = Content('p1', 'author', moderated_removed=True)
        self.assertEqual(self.score([self.event(i) for i in range(5)], contents=[removed])['raw_aura'], 0)
        negative = self.score([self.event(i, -1) for i in range(5)], contents=[removed])
        self.assertLess(negative['discussion_aura'], 0)

    def test_audited_discovery_amount_preserved_and_conflicts_rejected(self):
        self.assertEqual(self.score([], discoveries=[Discovery('legacy','author',amount=50)])['discovery_aura'],50)
        with self.assertRaises(ValueError): self.score([],discoveries=[Discovery('same','author'),Discovery('same','author',amount=50)])

    def test_publish_bucket_and_invalid_server_inputs(self):
        result = self.score([])
        self.assertEqual(result['snapshot_bucket'] % 900, 0)
        self.assertEqual(result['next_publish_at'], '2026-10-06T12:15:00+00:00')
        with self.assertRaises(ValueError): self.score([Interaction('a0', 'p1', 1, False, None)])
        with self.assertRaises(ValueError): self.score([Interaction('a0', 'p1', 1, False, self.now + timedelta(days=1))])
        with self.assertRaises(ValueError): self.score([], now=self.now.replace(tzinfo=None))
        with self.assertRaises(ValueError): self.score([], moderation_penalty=-1)
