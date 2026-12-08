-- 009: location privacy for posts without a place, hidden ghost-mode messages,
-- and two indexes for rankings and notifications.
-- Review, back up, then run from apps/backend: python -m app.migrate --apply

-- 1. Posts that are not attached to a listed place kept the exact GPS fix of
--    the phone they were written on, and the feed's distance from any point a
--    stranger chose let three requests find it to within a few metres (often a
--    home). New posts are stored on a grid of 0.0025 degrees, about 250-280 m
--    (app/spatial.py, coarse_point); this rounds the existing ones the same way.
--    IRREVERSIBLE by design: the exact positions are not kept anywhere.
UPDATE posts
SET latitude = round((latitude / 0.0025)::numeric) * 0.0025,
    longitude = round((longitude / 0.0025)::numeric) * 0.0025,
    location = ST_SetSRID(ST_MakePoint(
        (round((longitude / 0.0025)::numeric) * 0.0025)::double precision,
        (round((latitude / 0.0025)::numeric) * 0.0025)::double precision), 4326)::geography
WHERE place_id IS NULL
  AND latitude IS NOT NULL
  AND longitude IS NOT NULL
  AND (latitude <> round((latitude / 0.0025)::numeric) * 0.0025
       OR longitude <> round((longitude / 0.0025)::numeric) * 0.0025);

-- 2. A message sent from ghost mode (shadowban) is kept for its sender and
--    never shown to the recipient. Existing messages stay visible.
ALTER TABLE direct_messages ADD COLUMN IF NOT EXISTS hidden_from_recipient boolean NOT NULL DEFAULT false;

-- 3. Rankings sorted every account by Aura on each call (0.85 s at 100,000
--    people), and a person's notifications were sorted per call.
CREATE INDEX IF NOT EXISTS ix_users_aura ON users (aura);
CREATE INDEX IF NOT EXISTS ix_notifications_user_created ON notifications (user_id, created_at);
