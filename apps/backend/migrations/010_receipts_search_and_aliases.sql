-- 010: one post per draft on a retried request, an index for search, indexes
-- for alias look-alikes and for one person's feed history, comment counts that
-- match what people see, and one Unicode form for stored text.
-- Review, back up, then run from apps/backend: python -m app.migrate --apply

-- 1. A post, comment or message whose answer was lost on a weak signal was
--    stored twice when the person tapped again. The web app sends an
--    Idempotency-Key with each write; the API keeps the key 7 days.
CREATE TABLE IF NOT EXISTS request_receipts (
    user_id varchar(40) NOT NULL REFERENCES users(id),
    idempotency_key varchar(64) NOT NULL,
    kind varchar(20) NOT NULL,
    target_id varchar(40) NOT NULL,
    created_at timestamp without time zone NOT NULL,
    PRIMARY KEY (user_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_request_receipts_created ON request_receipts (created_at);

-- 2. Search read every post for a word that is rare (1.6 s, 3.2 s for a Hindi
--    word, at 300,000 posts): a trigram index on the exact text the feed
--    searches (services/feed.py, SEARCH_TEXT). Building it reads every post
--    once and blocks new posts while it runs (about a minute at 300,000).
CREATE INDEX IF NOT EXISTS ix_posts_search_trgm ON posts
    USING gin (lower(title || ' ' || content || ' ' || place || ' ' || coalesce(tags, '')) gin_trgm_ops);

-- 3. A new alias may not be an existing one with other capitals or
--    separators ("Amber_Lane" for "amber lane"); this is the compared form
--    (text_rules.ALIAS_SKELETON_SQL).
CREATE INDEX IF NOT EXISTS ix_users_alias_skeleton ON users
    (lower(replace(replace(replace(replace(anonymous_name, '_', ''), '.', ''), '-', ''), ' ', '')));

-- 4. Deleting an account removes what that person's feed showed them; at
--    3.8 million rows that read the whole table and ran past the 15 s
--    statement timeout. (Building it took 5 s at that size.)
CREATE INDEX IF NOT EXISTS ix_feed_exposures_viewer ON feed_exposures (viewer_id);

-- 5. comment_count now counts the comments people can see: a removed
--    comment used to stay in the count ("3 comments" over two).
UPDATE posts p SET comment_count = coalesce(c.n, 0)
FROM posts p2
LEFT JOIN (SELECT post_id, count(*) AS n FROM comments WHERE NOT is_deleted GROUP BY post_id) c ON c.post_id = p2.id
WHERE p.id = p2.id AND p.comment_count <> coalesce(c.n, 0);

-- 6. The same Hindi word can arrive in two Unicode forms (a nukta letter
--    precomposed or not); search compared them as different. New text is
--    stored in NFC; this converts what is stored already.
UPDATE posts SET title = normalize(title, NFC), content = normalize(content, NFC),
                 place = normalize(place, NFC), tags = normalize(tags, NFC)
WHERE title IS NOT NFC NORMALIZED OR content IS NOT NFC NORMALIZED OR place IS NOT NFC NORMALIZED
   OR (tags IS NOT NULL AND tags IS NOT NFC NORMALIZED);
UPDATE comments SET content = normalize(content, NFC) WHERE content IS NOT NFC NORMALIZED;
