from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections import Counter
from datetime import datetime, timedelta, timezone

import unicodedata

from fastapi import HTTPException
from sqlalchemy import and_, func, literal, literal_column, or_, select, text, tuple_
from sqlalchemy.orm import contains_eager, selectinload

from ..config import get_settings
from ..models import Bookmark, Place, Poll, PollVote, Post, User, Vote
from ..spatial import coarse_distance, distance_expression, within_expression


# Windows tried, in order, before the unbounded query (newest-first feeds in a circle).
FRESH_WINDOWS = (timedelta(days=1), timedelta(days=7))
# The first page says how many posts the feed holds. Counting reads every post in
# the circle joined to its author (50,000 posts within 10 km of Delhi at 300,000
# posts in all) and took longer than the page itself. Counting stops after
# COUNT_CAP posts, and stats.total_posts_capped says the real number is higher.
COUNT_CAP = 1000

# Search reads one text per post: title, content, place and tags joined by
# spaces, lower-cased. Migration 010 indexes exactly this expression with
# pg_trgm, so a search for a rare word no longer reads all 300,000 posts
# (1.6 s for "zzqqxx", 3.2 s for a Hindi word, per search, before).
_SPACE = literal_column("' '")
SEARCH_TEXT = func.lower(
    Post.title.op("||")(_SPACE).op("||")(Post.content).op("||")(_SPACE).op("||")(Post.place)
    .op("||")(_SPACE).op("||")(func.coalesce(Post.tags, literal_column("''")))
)
SEARCH_MAX = 100


def like_pattern(term: str) -> str:
    """'%term%' with the term's own % and _ matched literally: searching "50%"
    used to match every post."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + escaped + "%"


def _word_run(term: str) -> int:
    """The longest run of letters, digits and combining marks (Hindi vowel signs
    are marks: "चाय" is three in a row)."""
    best = run = 0
    for ch in term:
        run = run + 1 if unicodedata.category(ch)[0] in "LNM" else 0
        best = max(best, run)
    return best


def search_term(search: str | None) -> str | None:
    """The form a search is compared in: one Unicode form, lower case.

    A search needs three letters or digits in a row. The trigram index cannot
    help with less ("qz", or only punctuation), and such a search read all
    300,000 posts (1.7 s each, any number of times a minute)."""
    if search is None:
        return None
    from ..text_rules import clean_line
    try:
        term = clean_line(search).lower()
    except ValueError:          # only characters that draw nothing: no search
        return None
    if not term:
        return None
    if _word_run(term) < 3:
        raise HTTPException(422, "Type at least 3 letters or numbers to search.")
    return term


def encode_cursor(payload):
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    signature = hmac.new(get_settings().session_secret.encode(), raw, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(signature + raw).decode().rstrip("=")


def decode_cursor(value):
    try:
        if len(value) > 3000:
            raise ValueError()
        data = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        signature, raw = data[:32], data[32:]
        expected = hmac.new(get_settings().session_secret.encode(), raw, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        payload = json.loads(raw)
        if payload["v"] != 1:
            raise ValueError()
        return payload
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(400, "Invalid feed cursor.")


def build_feed(session, viewer_id, search, category, place, sort, limit, cursor, user_lat, user_lng, radius_m=None, place_id=None):
    from .social import get_blocked_ids, serialize_post, serialize_user, split_tags
    if (user_lat is None) != (user_lng is None):
        raise HTTPException(422, "Supply both coordinates.")
    if radius_m is not None and user_lat is None:
        raise HTTPException(422, "Choose a location before selecting a radius.")
    if sort not in ("fresh", "trending", "aura", "controversial"):
        raise HTTPException(422, "Unknown feed order.")
    term = search_term(search)      # refused before any database work if it cannot use the index
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    scope = hashlib.sha256(json.dumps([viewer_id, search, category, place, place_id, sort, user_lat, user_lng, radius_m], separators=(",", ":")).encode()).hexdigest()
    boundary = decode_cursor(cursor) if cursor else None
    if boundary and boundary.get("scope") != scope:
        raise HTTPException(400, "Cursor belongs to another feed. Refresh the feed.")
    try:
        asof = datetime.fromisoformat(boundary["asof"]) if boundary else now
        if asof > now + timedelta(seconds=5) or now - asof > timedelta(hours=24):
            raise HTTPException(400, "Feed cursor expired. Refresh the feed.")
        last_time = datetime.fromisoformat(boundary["time"]) if boundary else None
        last_id = boundary["id"] if boundary else None
        last_rank = float(boundary["rank"]) if boundary else None
        # The first page counted the feed; later pages reuse that number.
        total = int(boundary["total"]) if boundary and "total" in boundary else None
        capped = bool(boundary.get("capped")) if boundary else False
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Invalid feed cursor.")

    # Hide unavailable authors, expired posts, and other users' moderated content.
    stmt = select(Post).join(User, Post.user_id == User.id).where(
        Post.is_deleted.is_(False), User.is_deleted.is_(False), User.is_banned.is_(False),
        or_(Post.expires_at.is_(None), Post.expires_at > now),
        or_(User.moderation_status != "ghost_mode", Post.user_id == viewer_id) if viewer_id else User.moderation_status != "ghost_mode",
        Post.created_at <= asof,
    )
    blocked = get_blocked_ids(session, viewer_id)
    if blocked:
        stmt = stmt.where(Post.user_id.not_in(blocked))
    # Linked pending places may never leak through a public feed.
    stmt = stmt.where(or_(Post.place_id.is_(None), Post.place_id.in_(select(Place.id).where(Place.status == "approved"))))
    if term:
        stmt = stmt.where(SEARCH_TEXT.like(like_pattern(term), escape="\\"))
    if category and category.lower() != "all":
        stmt = stmt.where(Post.category == category)
    if place_id:
        stmt = stmt.where(Post.place_id == place_id)
    elif place and place.lower() != "all":
        stmt = stmt.where(Post.place == place)
    distance = None
    if user_lat is not None:
        distance = distance_expression(session, Post, user_lat, user_lng)
        if radius_m is not None:
            stmt = stmt.where(within_expression(session, Post, user_lat, user_lng, radius_m))

    if sort == "aura":
        rank = User.aura
    elif sort == "trending":
        rank = Post.vote_score * 4 + Post.comment_count * 2.5 + Post.bookmark_count * 3
    elif sort == "controversial":
        engagement = func.abs(Post.vote_score) + Post.comment_count
        stmt = stmt.where(engagement >= 5)
        rank = engagement * 1.0 / (func.abs(Post.vote_score) + 1)
    else:
        rank = None  # chronological: (created_at, id) is the whole sort key

    if total is None:
        # A bitmap scan reads every index entry in the circle before its first
        # row, so the cap saved little (50-70 ms for a dense 5-50 km circle); a
        # plain index scan stops at the cap (13-20 ms). Not with a search: the
        # trigram index (GIN) can only be read through a bitmap scan, and
        # without it every search counted by reading all posts (0.37 s at
        # 300,000 posts for a word that is in none of them, 0.5 ms with it).
        no_bitmap = session.get_bind().dialect.name == "postgresql" and not term
        if no_bitmap:
            session.execute(text("SET LOCAL enable_bitmapscan = off"))
        counted = session.scalar(select(func.count()).select_from(stmt.limit(COUNT_CAP + 1).subquery())) or 0
        if no_bitmap:
            session.execute(text("SET LOCAL enable_bitmapscan TO DEFAULT"))
        total, capped = min(counted, COUNT_CAP), counted > COUNT_CAP
    ordering = [Post.created_at.desc(), Post.id.desc()]
    if rank is not None:
        ordering.insert(0, rank.desc())
    if boundary:
        # Keyset, not OFFSET. The row comparison is one range condition, so the
        # (created_at DESC, id DESC) index can start reading exactly at the cursor.
        older = tuple_(Post.created_at, Post.id) < tuple_(last_time, last_id)
        stmt = stmt.where(older if rank is None else or_(rank < last_rank, and_(rank == last_rank, older)))
    # The author is read from the join the filters already need, instead of
    # joining users a second time for every candidate post.
    # Polls are read for the page afterwards (one IN query), not joined here: a
    # join is applied to every post in the circle before the LIMIT, and with a
    # search term the planner turned it into a scan of all polls per post
    # (13 s for a 20 km search in a dense city at 300,000 posts).
    def page(statement):
        query = statement.add_columns((rank if rank is not None else literal(0)).label("feed_rank"), (distance if distance is not None else literal(None)).label("distance_m")).options(
            contains_eager(Post.user), selectinload(Post.poll).selectinload(Poll.options)
        ).order_by(*ordering).limit(limit + 1)
        return session.execute(query).unique().all()

    if rank is None and radius_m is not None:
        # Newest first inside a circle. The spatial index finds every post in
        # the circle, and all of them are joined and sorted to keep the newest
        # few: 50,000 posts for 10 km of Delhi at 300,000 posts in all. Asking
        # for the last day first, then the last week, reads a fraction of that.
        # If a window holds more than a page, its rows are exactly the first
        # rows of the unbounded query (everything outside it is older), so the
        # page is the same; otherwise the next window, and finally no window.
        newest = last_time if boundary else asof
        for window in FRESH_WINDOWS:
            rows = page(stmt.where(Post.created_at > newest - window))
            if len(rows) > limit:
                break
        else:
            rows = page(stmt)
    else:
        rows = page(stmt)
    has_more = len(rows) > limit
    rows = rows[:limit]
    posts = [row[0] for row in rows]
    ids = [p.id for p in posts]
    votes = dict(session.execute(select(Vote.target_id, Vote.net_addition).where(Vote.user_id == viewer_id, Vote.target_type == "post", Vote.target_id.in_(ids))).all()) if viewer_id and ids else {}
    saved = set(session.scalars(select(Bookmark.post_id).where(Bookmark.user_id == viewer_id, Bookmark.post_id.in_(ids))).all()) if viewer_id and ids else set()
    polls = [p.poll.id for p in posts if p.poll]
    poll_votes = dict(session.execute(select(PollVote.poll_id, PollVote.option_id).where(PollVote.user_id == viewer_id, PollVote.poll_id.in_(polls))).all()) if viewer_id and polls else {}
    payloads = []
    for post, _rank, meters in rows:
        payload = serialize_post(session, post, viewer_id, viewer_vote=votes.get(post.id), viewer_bookmarked=post.id in saved, viewer_poll_votes=poll_votes)
        # A listed place is public, so is the distance to it. A post without one
        # is stored on a grid (spatial.coarse_point), and its distance is given
        # in 50 m steps on top of that.
        payload["distance_m"] = (round(meters, 1) if post.place_id else coarse_distance(meters)) if meters is not None else None
        payloads.append(payload)
    places = Counter(p.place for p in posts)
    tags = Counter(t for p in posts for t in split_tags(p.tags))
    next_cursor = None
    if has_more and rows:
        post, last_rank, _ = rows[-1]
        next_cursor = encode_cursor({"v": 1, "scope": scope, "asof": asof.isoformat(), "time": post.created_at.isoformat(), "id": post.id, "rank": float(last_rank), "total": total, "capped": capped})
    spotlight = max((p.user for p in posts), key=lambda u: u.aura, default=None)
    return {
        "posts": payloads, "next_cursor": next_cursor,
        "filters": {"categories": sorted({p.category for p in posts}), "places": list(places), "places_meta": [], "top_tags": [{"name": name, "count": count} for name, count in tags.most_common(8)]},
        "spotlight": serialize_user(spotlight) if spotlight else None,
        "stats": {"total_posts": total, "total_posts_capped": capped, "total_places": len(places), "total_tags": len(tags)},
    }

