"""Read-only integrity check of a Sheheri PostgreSQL database.

python -m app.db_check                    every check; prints counts only
python -m app.db_check --ids              also up to 5 ids for each failed check
python -m app.db_check --repair-counters  recount the stored counters that are
                                          wrong, in one transaction (this WRITES)

Safe to point at production: the checks run in one READ ONLY transaction with a
statement timeout, and print counts and row ids, never content, names or
locations. Each check is a statement about the data that the code keeps true;
a count above zero means rows where it is false.

--repair-counters recomputes vote, comment, save, report and poll counters from
the rows they count. It locks those tables against writes while it runs (a few
seconds at 100,000 people), so run it at a quiet moment, after a backup.
"""
import argparse
import sys
import time

from sqlalchemy import text

from .database import engine

# (name, severity, SQL returning the offending row ids)
# severity: "error" = the data contradicts itself; "warn" = allowed by the code
# but worth a look.
CHECKS = [
    # ── stored counters against the rows they count ───────────────────────
    ("posts.vote_score equals the sum of its votes", "error", """
        SELECT p.id FROM posts p
        LEFT JOIN (SELECT target_id, sum(net_addition) AS s FROM votes WHERE target_type = 'post' GROUP BY target_id) v ON v.target_id = p.id
        WHERE p.vote_score <> coalesce(v.s, 0)"""),
    ("comments.vote_score equals the sum of its votes", "error", """
        SELECT c.id FROM comments c
        LEFT JOIN (SELECT target_id, sum(net_addition) AS s FROM votes WHERE target_type = 'comment' GROUP BY target_id) v ON v.target_id = c.id
        WHERE c.vote_score <> coalesce(v.s, 0)"""),
    ("posts.comment_count equals its comments that are not deleted", "error", """
        SELECT p.id FROM posts p
        LEFT JOIN (SELECT post_id, count(*) AS n FROM comments WHERE NOT is_deleted GROUP BY post_id) c ON c.post_id = p.id
        WHERE p.comment_count <> coalesce(c.n, 0)"""),
    ("posts.bookmark_count equals its saves", "error", """
        SELECT p.id FROM posts p
        LEFT JOIN (SELECT post_id, count(*) AS n FROM bookmarks GROUP BY post_id) b ON b.post_id = p.id
        WHERE p.bookmark_count <> coalesce(b.n, 0)"""),
    ("posts.report_count equals its reports", "error", """
        SELECT p.id FROM posts p
        LEFT JOIN (SELECT target_id, count(*) AS n FROM reports WHERE target_type = 'post' GROUP BY target_id) r ON r.target_id = p.id
        WHERE p.report_count <> coalesce(r.n, 0)"""),
    ("comments.report_count equals its reports", "error", """
        SELECT c.id FROM comments c
        LEFT JOIN (SELECT target_id, count(*) AS n FROM reports WHERE target_type = 'comment' GROUP BY target_id) r ON r.target_id = c.id
        WHERE c.report_count <> coalesce(r.n, 0)"""),
    ("poll_options.vote_count equals its poll votes", "error", """
        SELECT o.id FROM poll_options o
        LEFT JOIN (SELECT option_id, count(*) AS n FROM poll_votes GROUP BY option_id) v ON v.option_id = o.id
        WHERE o.vote_count <> coalesce(v.n, 0)"""),
    ("no counter is negative", "error", """
        SELECT id FROM posts WHERE comment_count < 0 OR bookmark_count < 0 OR report_count < 0
        UNION ALL SELECT id FROM comments WHERE report_count < 0
        UNION ALL SELECT id FROM poll_options WHERE vote_count < 0"""),

    # ── references the database cannot enforce (one column, several tables) ──
    ("every vote points at an existing post or comment", "error", """
        SELECT v.id FROM votes v
        WHERE NOT (v.target_type = 'post' AND EXISTS (SELECT 1 FROM posts p WHERE p.id = v.target_id))
          AND NOT (v.target_type = 'comment' AND EXISTS (SELECT 1 FROM comments c WHERE c.id = v.target_id))"""),
    ("every report points at an existing post, comment or account", "error", """
        SELECT r.id FROM reports r
        WHERE NOT (r.target_type = 'post' AND EXISTS (SELECT 1 FROM posts p WHERE p.id = r.target_id))
          AND NOT (r.target_type = 'comment' AND EXISTS (SELECT 1 FROM comments c WHERE c.id = r.target_id))
          AND NOT (r.target_type = 'user' AND EXISTS (SELECT 1 FROM users u WHERE u.id = r.target_id))"""),
    ("every lifetime interaction points at an existing post or comment", "error", """
        SELECT l.id FROM lifetime_interactions l
        WHERE NOT (l.target_type = 'post' AND EXISTS (SELECT 1 FROM posts p WHERE p.id = l.target_id))
          AND NOT (l.target_type = 'comment' AND EXISTS (SELECT 1 FROM comments c WHERE c.id = l.target_id))"""),
    ("a lifetime interaction's recipient wrote the item", "error", """
        SELECT l.id FROM lifetime_interactions l
        LEFT JOIN posts p ON l.target_type = 'post' AND p.id = l.target_id
        LEFT JOIN comments c ON l.target_type = 'comment' AND c.id = l.target_id
        WHERE coalesce(p.user_id, c.user_id) IS DISTINCT FROM l.recipient_id"""),
    ("post and comment notifications point at an existing item", "warn", """
        SELECT n.id FROM notifications n
        WHERE (n.target_type = 'post' AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.id = n.target_id))
           OR (n.target_type = 'comment' AND NOT EXISTS (SELECT 1 FROM comments c WHERE c.id = n.target_id))
           OR (n.target_type = 'conversation' AND NOT EXISTS (SELECT 1 FROM conversations c WHERE c.id = n.target_id))"""),

    # ── rows that must agree with each other ───────────────────────────────
    ("a poll vote's option belongs to that poll", "error", """
        SELECT v.id FROM poll_votes v JOIN poll_options o ON o.id = v.option_id WHERE o.poll_id <> v.poll_id"""),
    ("a reply belongs to the same post as the comment it answers", "error", """
        SELECT c.id FROM comments c JOIN comments parent ON parent.id = c.reply_to_id WHERE parent.post_id <> c.post_id"""),
    ("nobody votes on their own post or comment", "error", """
        SELECT v.id FROM votes v
        LEFT JOIN posts p ON v.target_type = 'post' AND p.id = v.target_id
        LEFT JOIN comments c ON v.target_type = 'comment' AND c.id = v.target_id
        WHERE coalesce(p.user_id, c.user_id) = v.user_id"""),
    ("a conversation has two different people, stored in order", "error", """
        SELECT id FROM conversations WHERE user_a_id >= user_b_id"""),
    ("a message is sent by one of the conversation's two people", "error", """
        SELECT m.id FROM direct_messages m JOIN conversations c ON c.id = m.conversation_id
        WHERE m.sender_id NOT IN (c.user_a_id, c.user_b_id)"""),
    ("new messages are stored encrypted", "warn", """
        SELECT id FROM direct_messages WHERE encrypted_content IS NULL"""),
    ("nobody blocks themselves", "error", """
        SELECT id FROM blocks WHERE blocker_id = blocked_id"""),
    ("a ban is recorded the same way in both columns", "error", """
        SELECT id FROM users WHERE is_banned <> (moderation_status = 'banned')"""),
    ("a poll has at least two options", "error", """
        SELECT p.id FROM polls p LEFT JOIN poll_options o ON o.poll_id = p.id GROUP BY p.id HAVING count(o.id) < 2"""),
    ("a poll's options are all different", "error", """
        SELECT poll_id AS id FROM poll_options GROUP BY poll_id, lower(label) HAVING count(*) > 1"""),

    # ── locations ──────────────────────────────────────────────────────────
    ("a post's location column matches its coordinates", "error", """
        SELECT id FROM posts WHERE latitude IS NOT NULL AND location IS NOT NULL
          AND (abs(ST_Y(location::geometry) - latitude) > 1e-9 OR abs(ST_X(location::geometry) - longitude) > 1e-9)"""),
    ("a post without a listed place is stored on the ~250 m grid", "error", """
        SELECT id FROM posts WHERE place_id IS NULL AND latitude IS NOT NULL
          AND (abs(latitude / 0.0025 - round(latitude / 0.0025)) > 1e-6 OR abs(longitude / 0.0025 - round(longitude / 0.0025)) > 1e-6)"""),
    ("a place's location column matches its coordinates", "error", """
        SELECT id FROM places WHERE abs(ST_Y(location::geometry) - latitude) > 1e-9 OR abs(ST_X(location::geometry) - longitude) > 1e-9"""),

    # ── time ───────────────────────────────────────────────────────────────
    ("nothing was written in the future", "error", """
        SELECT id FROM posts WHERE created_at > (now() AT TIME ZONE 'utc') + interval '5 minutes'
        UNION ALL SELECT id FROM comments WHERE created_at > (now() AT TIME ZONE 'utc') + interval '5 minutes'
        UNION ALL SELECT id FROM direct_messages WHERE created_at > (now() AT TIME ZONE 'utc') + interval '5 minutes'
        UNION ALL SELECT id FROM users WHERE created_at > (now() AT TIME ZONE 'utc') + interval '5 minutes'"""),
    ("a 24-hour post has an expiry after its creation", "error", """
        SELECT id FROM posts WHERE is_ephemeral AND (expires_at IS NULL OR expires_at <= created_at)"""),
    ("an expired 24-hour post is hidden", "warn", """
        SELECT id FROM posts WHERE is_ephemeral AND NOT is_deleted AND expires_at < (now() AT TIME ZONE 'utc') - interval '1 hour'"""),
    ("a deleted account's sealed record is erased on time (the moderation sweep runs)", "warn", """
        SELECT user_id AS id FROM deleted_account_holds WHERE purge_after < (now() AT TIME ZONE 'utc') - interval '1 day'"""),

    # ── privacy and grievances (round 4) ────────────────────────────────────
    ("no account says it belongs to someone under 18", "warn", """
        SELECT id FROM users WHERE age IS NOT NULL AND age < 18 AND NOT is_deleted"""),
    ("every grievance is answered before its deadline", "warn", """
        SELECT id FROM grievances WHERE status IN ('open', 'in_progress') AND due_at < (now() AT TIME ZONE 'utc')"""),
    ("photos waiting to be erased are erased (the moderation sweep runs)", "warn", """
        SELECT url AS id FROM media_deletions WHERE delete_after < (now() AT TIME ZONE 'utc') - interval '1 day'"""),
]

# Unique keys the race fixes rely on. A database created by an older version
# of the code can miss one of them: then a double tap can store two votes.
REQUIRED_UNIQUE = [
    ("votes", ("user_id", "target_type", "target_id")),
    ("bookmarks", ("user_id", "post_id")),
    ("reports", ("reporter_id", "target_type", "target_id")),
    ("poll_votes", ("poll_id", "user_id")),
    ("blocks", ("blocker_id", "blocked_id")),
    ("conversations", ("user_a_id", "user_b_id")),
    ("polls", ("post_id",)),
    ("feed_exposures", ("post_id", "viewer_id")),
    ("lifetime_interactions", ("actor_id", "target_type", "target_id", "channel")),
    ("aura_snapshots", ("user_id", "policy_version", "bucket", "slot")),
    ("aura_rewards", ("place_id",)),
    ("users", ("anonymous_name",)),
    ("users", ("google_sid",)),
    ("users", ("github_sid",)),
]

UNIQUE_KEYS_SQL = """
SELECT t.relname, array_agg(a.attname ORDER BY k.ord)
FROM pg_index i
JOIN pg_class t ON t.oid = i.indrelid
JOIN pg_namespace n ON n.oid = t.relnamespace AND n.nspname = current_schema()
CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
WHERE i.indisunique AND i.indisvalid AND i.indpred IS NULL
GROUP BY i.indexrelid, t.relname
"""

REPAIRS = [
    ("posts.vote_score", """
        UPDATE posts p SET vote_score = coalesce(v.s, 0)
        FROM posts p2 LEFT JOIN (SELECT target_id, sum(net_addition) AS s FROM votes WHERE target_type = 'post' GROUP BY target_id) v ON v.target_id = p2.id
        WHERE p.id = p2.id AND p.vote_score <> coalesce(v.s, 0)"""),
    ("comments.vote_score", """
        UPDATE comments c SET vote_score = coalesce(v.s, 0)
        FROM comments c2 LEFT JOIN (SELECT target_id, sum(net_addition) AS s FROM votes WHERE target_type = 'comment' GROUP BY target_id) v ON v.target_id = c2.id
        WHERE c.id = c2.id AND c.vote_score <> coalesce(v.s, 0)"""),
    ("posts.comment_count", """
        UPDATE posts p SET comment_count = coalesce(x.n, 0)
        FROM posts p2 LEFT JOIN (SELECT post_id, count(*) AS n FROM comments WHERE NOT is_deleted GROUP BY post_id) x ON x.post_id = p2.id
        WHERE p.id = p2.id AND p.comment_count <> coalesce(x.n, 0)"""),
    ("posts.bookmark_count", """
        UPDATE posts p SET bookmark_count = coalesce(x.n, 0)
        FROM posts p2 LEFT JOIN (SELECT post_id, count(*) AS n FROM bookmarks GROUP BY post_id) x ON x.post_id = p2.id
        WHERE p.id = p2.id AND p.bookmark_count <> coalesce(x.n, 0)"""),
    ("posts.report_count", """
        UPDATE posts p SET report_count = coalesce(x.n, 0)
        FROM posts p2 LEFT JOIN (SELECT target_id, count(*) AS n FROM reports WHERE target_type = 'post' GROUP BY target_id) x ON x.target_id = p2.id
        WHERE p.id = p2.id AND p.report_count <> coalesce(x.n, 0)"""),
    ("comments.report_count", """
        UPDATE comments c SET report_count = coalesce(x.n, 0)
        FROM comments c2 LEFT JOIN (SELECT target_id, count(*) AS n FROM reports WHERE target_type = 'comment' GROUP BY target_id) x ON x.target_id = c2.id
        WHERE c.id = c2.id AND c.report_count <> coalesce(x.n, 0)"""),
    ("poll_options.vote_count", """
        UPDATE poll_options o SET vote_count = coalesce(x.n, 0)
        FROM poll_options o2 LEFT JOIN (SELECT option_id, count(*) AS n FROM poll_votes GROUP BY option_id) x ON x.option_id = o2.id
        WHERE o.id = o2.id AND o.vote_count <> coalesce(x.n, 0)"""),
]


def missing_unique_keys(conn) -> list[str]:
    present = {(table, tuple(columns)) for table, columns in conn.execute(text(UNIQUE_KEYS_SQL))}
    present_sets = {(table, frozenset(columns)) for table, columns in present}
    return [f"{table} ({', '.join(columns)})" for table, columns in REQUIRED_UNIQUE
            if (table, frozenset(columns)) not in present_sets]


def run_checks(conn, *, show_ids: bool = False, timeout_s: int = 120, out=print) -> dict:
    """Run every check in the caller's transaction. Returns {name: count}."""
    conn.execute(text(f"SET LOCAL statement_timeout = '{int(timeout_s)}s'"))
    results = {}
    for name, severity, sql in CHECKS:
        started = time.perf_counter()
        try:
            ids = [row[0] for row in conn.execute(text(f"SELECT id FROM ({sql}) AS bad LIMIT 1000001"))] if show_ids else None
            count = len(ids) if ids is not None else conn.execute(text(f"SELECT count(*) FROM ({sql}) AS bad")).scalar_one()
        except Exception as error:  # a timeout or a missing table: report it and carry on
            conn.rollback()
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = '{int(timeout_s)}s'"))
            results[name] = None
            out(f"  ??  {name}: could not run ({type(error).__name__}: {str(getattr(error, 'orig', error)).splitlines()[0]})")
            continue
        results[name] = count
        mark = "ok  " if count == 0 else ("FAIL" if severity == "error" else "note")
        out(f"  {mark} {name}: {count}" + (f"  ({time.perf_counter() - started:.1f} s)" if time.perf_counter() - started > 2 else ""))
        if show_ids and count:
            out("        " + ", ".join(str(i) for i in ids[:5]))
    missing = missing_unique_keys(conn)
    results["unique keys present"] = len(missing)
    out(f"  {'ok  ' if not missing else 'FAIL'} unique keys the code relies on are present: {len(missing)} missing")
    for item in missing:
        out("        missing: " + item)
    return results


def repair_counters(conn, out=print) -> dict:
    """Recount every stored counter from its rows. Locks the counted tables
    against writes for the duration, so no concurrent change is lost."""
    conn.execute(text("SET LOCAL lock_timeout = '10s'"))
    conn.execute(text("LOCK TABLE votes, comments, bookmarks, reports, poll_votes IN SHARE MODE"))
    fixed = {}
    for name, sql in REPAIRS:
        fixed[name] = conn.execute(text(sql)).rowcount
        out(f"  {name}: {fixed[name]} rows recounted")
    return fixed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ids", action="store_true", help="print up to 5 ids for each failed check")
    parser.add_argument("--timeout", type=int, default=120, help="seconds per check (default 120)")
    parser.add_argument("--repair-counters", action="store_true", help="recount wrong counters (writes)")
    args = parser.parse_args(argv)
    if engine.dialect.name != "postgresql":
        print("The integrity check runs against PostgreSQL.")
        return 2
    if args.repair_counters:
        with engine.begin() as conn:
            repair_counters(conn)
        print("Counters recounted.")
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        print("Read-only integrity check")
        results = run_checks(conn, show_ids=args.ids, timeout_s=args.timeout)
        conn.rollback()
    errors = [name for (name, severity, _sql) in CHECKS if severity == "error" and results.get(name)]
    if results.get("unique keys present"):
        errors.append("unique keys")
    skipped = [name for name, count in results.items() if count is None]
    print(f"{len(errors)} failed, {len(skipped)} could not run, {len(CHECKS) + 1 - len(errors) - len(skipped)} passed.")
    return 1 if errors or skipped else 0


if __name__ == "__main__":
    sys.exit(main())
