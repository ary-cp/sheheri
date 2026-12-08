"""Deterministic Sheheri reputation policy; canonical current states only.

Lifetime receipts supply stable first-seen timestamps, not frozen vote values.
Publication and audit storage live in aura.py. Inputs must be server-owned.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import copysign, floor, isfinite, log2
from typing import Literal

POLICY_VERSION = 'karma-v2.1'
PUBLISH_SECONDS = 15 * 60
DISPLAY_STEP = 5
PAIR_DAILY_TARGET_CAP = 5
MIN_DISTINCT_VOTERS = 3
MIN_EFFECTIVE_VOTES = 2
AUTHOR_DAILY_POSITIVE_CAP = 50


@dataclass(frozen=True)
class Account:
    id: str
    created_at: datetime
    banned: bool = False
    deleted: bool = False
    vote_eligible: bool = True


@dataclass(frozen=True)
class Content:
    id: str
    author_id: str
    kind: Literal['post', 'comment'] = 'post'
    # Invalidated engagement is excluded only by an audited moderation decision.
    # Author soft-deletion alone must not erase negative reputation.
    invalidated: bool = False
    created_at: datetime | None = None
    moderated_removed: bool = False


@dataclass(frozen=True)
class Interaction:
    actor_id: str
    content_id: str
    vote: Literal[-1, 0, 1] = 0
    bookmarked: bool = False
    # Stable first-ever actor/content timestamp from the receipt ledger, NOT the
    # timestamp of the latest toggle. Prevents moving between daily caps.
    first_seen_at: datetime | None = None


@dataclass(frozen=True)
class Discovery:
    reward_id: str
    user_id: str
    approved: bool = True
    amount: int = 100


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('Use timezone-aware server timestamps.')
    return value.astimezone(timezone.utc)


def account_weight(account: Account, now: datetime) -> float:
    if account.banned or account.deleted or not account.vote_eligible:
        return 0.0
    age = _utc(now) - _utc(account.created_at)
    if age < timedelta(days=1):
        return 0.0
    return 0.25 if age < timedelta(days=7) else 1.0


def content_score(upvotes: float, downvotes: float, bookmarks: float, voters: int) -> float:
    if any(not isfinite(v) or v < 0 for v in (upvotes, downvotes, bookmarks)) or voters < 0:
        raise ValueError('Invalid engagement totals.')
    if voters < MIN_DISTINCT_VOTERS or upvotes + downvotes < MIN_EFFECTIVE_VOTES:
        return 0.0
    net = upvotes - downvotes
    vote_points = copysign(8 * log2(1 + abs(net) / 4), net) if net else 0.0
    # Bookmarks signal utility, but cannot turn net-disliked content positive.
    save_points = min(3 * log2(1 + min(bookmarks, upvotes)), vote_points * 0.25) if net > 0 else 0.0
    return max(-30.0, min(100.0, vote_points + save_points))


def calculate_aura(owner: Account, accounts: list[Account], contents: list[Content], interactions: list[Interaction], discoveries: list[Discovery], *, now: datetime, moderation_penalty: int = 0) -> dict:
    now = _utc(now)
    if moderation_penalty < 0:
        raise ValueError('Moderation penalty is a nonnegative audited deduction.')
    people = {a.id: a for a in accounts}
    if len(people) != len(accounts):
        raise ValueError('Duplicate account IDs.')
    targets = {c.id: c for c in contents}
    if len(targets) != len(contents) or any(c.kind not in ('post', 'comment') for c in contents):
        raise ValueError('Invalid canonical content.')
    pairs = set()
    candidates = []
    for event in interactions:
        key = (event.actor_id, event.content_id)
        if key in pairs:
            # Upstream must resolve latest state once, not silently add duplicate
            # events or pick a winner based on arbitrary request order.
            raise ValueError('Expected one latest state per actor/content.')
        pairs.add(key)
        if event.vote not in (-1, 0, 1):
            raise ValueError('Invalid vote state.')
        actor, content = people.get(event.actor_id), targets.get(event.content_id)
        if not actor or not content or content.author_id != owner.id or content.invalidated or actor.id == owner.id:
            continue
        weight = account_weight(actor, now)
        if not weight:
            continue
        if event.first_seen_at is None:
            raise ValueError('Stable first-seen receipt timestamp required.')
        stamp = _utc(event.first_seen_at)
        if stamp > now or stamp < _utc(actor.created_at):
            raise ValueError('Invalid first-seen receipt timestamp.')
        # Keep neutral/unsaved records in the cap ordering. Unvoting/revoting
        # therefore cannot move a lower-priority target into a credited slot.
        candidates.append((stamp, event.content_id, event.actor_id, event, content, weight))
    candidates.sort(key=lambda row: row[:3])
    usage = {}
    aggregates = {}
    for stamp, _, actor_id, event, content, weight in candidates:
        pair_day = (actor_id, stamp.date())
        count = usage.get(pair_day, 0)
        usage[pair_day] = count + 1
        if count >= PAIR_DAILY_TARGET_CAP:
            continue
        bucket = aggregates.setdefault(content.id, {'upvotes': 0.0, 'downvotes': 0.0, 'bookmarks': 0.0, 'voters': set()})
        if event.vote:
            bucket['voters'].add(actor_id)
            bucket['upvotes' if event.vote == 1 else 'downvotes'] += weight
        if event.bookmarked and event.vote == 1 and content.kind == 'post':
            bucket['bookmarks'] += weight
    breakdown = []
    for content_id, totals in sorted(aggregates.items()):
        voters = len(totals['voters'])
        points = content_score(totals['upvotes'], totals['downvotes'], totals['bookmarks'], voters)
        if targets[content_id].moderated_removed and points > 0:
            points = 0.0
        birth = targets[content_id].created_at
        day = _utc(birth).date().isoformat() if birth else now.date().isoformat()
        breakdown.append({'day': day, 'content_id': content_id, 'kind': targets[content_id].kind, 'upvotes': totals['upvotes'], 'downvotes': totals['downvotes'], 'bookmarks': totals['bookmarks'], 'voters': voters, 'points': points})
    reward_amounts = {}
    for reward in discoveries:
        if reward.approved and reward.user_id == owner.id:
            if not isinstance(reward.amount, int) or reward.amount < 0:
                raise ValueError('Invalid audited discovery amount.')
            if reward.reward_id in reward_amounts and reward_amounts[reward.reward_id] != reward.amount:
                raise ValueError('Conflicting discovery ledger entries.')
            reward_amounts[reward.reward_id] = reward.amount
    daily_positive = {}
    negative = 0.0
    for row in breakdown:
        if row['points'] > 0:
            daily_positive[row['day']] = daily_positive.get(row['day'], 0.0) + row['points']
        else:
            negative += row['points']
    # Cap the lifetime positive contribution from content created on each UTC
    # day. Negative content remains counted; deleting it cannot open new slots.
    discussion = sum(min(AUTHOR_DAILY_POSITIVE_CAP, points) for points in daily_positive.values()) + negative
    discovery_points = sum(reward_amounts.values())
    raw = 0.0 if owner.banned or owner.deleted else max(0.0, discussion + discovery_points - moderation_penalty)
    published = DISPLAY_STEP * floor(round(raw, 9) / DISPLAY_STEP)
    bucket_start = int(now.timestamp()) // PUBLISH_SECONDS * PUBLISH_SECONDS
    return {'policy_version': POLICY_VERSION, 'profile_id': owner.id, 'discussion_aura': discussion, 'discovery_aura': discovery_points, 'moderation_penalty': moderation_penalty, 'raw_aura': raw, 'display_aura': published, 'daily_positive_cap': AUTHOR_DAILY_POSITIVE_CAP, 'breakdown': breakdown, 'snapshot_bucket': bucket_start, 'next_publish_at': datetime.fromtimestamp(bucket_start + PUBLISH_SECONDS, timezone.utc).isoformat()}
