-- Explicit PostgreSQL upgrade. Run via python -m app.migrate --apply.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
ALTER TABLE users ADD COLUMN IF NOT EXISTS moderation_status varchar(20) NOT NULL DEFAULT 'active';

CREATE TABLE IF NOT EXISTS places (
  id varchar(40) PRIMARY KEY,
  name varchar(120) NOT NULL,
  category varchar(30) NOT NULL,
  description text NOT NULL DEFAULT '',
  aliases text[] NOT NULL DEFAULT '{}',
  latitude double precision NOT NULL,
  longitude double precision NOT NULL,
  location geography(POINT,4326) NOT NULL,
  status varchar(20) NOT NULL DEFAULT 'pending',
  creator_id varchar(40) REFERENCES users(id),
  show_credit boolean NOT NULL DEFAULT true,
  reviewed_by varchar(40) REFERENCES users(id),
  review_note text NOT NULL DEFAULT '',
  created_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
  approved_at timestamp,
  CONSTRAINT ck_place_status CHECK (status IN ('pending','approved','rejected','withdrawn')),
  CONSTRAINT ck_place_coords CHECK (latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)
);
ALTER TABLE posts ADD COLUMN IF NOT EXISTS place_id varchar(40) REFERENCES places(id);
ALTER TABLE posts ADD COLUMN IF NOT EXISTS location geography(POINT,4326);

-- Existing numeric coordinates become geography, preserving historical data.
UPDATE posts SET location=ST_SetSRID(ST_Point(longitude,latitude),4326)::geography
WHERE location IS NULL AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180;

-- Legacy text places stay unlinked: importing them as approved businesses could
-- turn user GPS into a public venue coordinate. Curate/link these separately.
CREATE INDEX IF NOT EXISTS ix_posts_location_gist ON posts USING gist(location);
CREATE INDEX IF NOT EXISTS ix_places_location_gist ON places USING gist(location);
CREATE INDEX IF NOT EXISTS ix_places_name_trgm ON places USING gin(lower(name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS ix_places_aliases_gin ON places USING gin(aliases);
CREATE INDEX IF NOT EXISTS ix_places_status_creator ON places(status,creator_id);
CREATE INDEX IF NOT EXISTS ix_posts_created_id ON posts(created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS ix_posts_place_id ON posts(place_id);

CREATE TABLE IF NOT EXISTS aura_rewards (
  reward_id varchar(100) PRIMARY KEY,
  place_id varchar(40) NOT NULL UNIQUE REFERENCES places(id),
  user_id varchar(40) NOT NULL REFERENCES users(id),
  amount integer NOT NULL,
  created_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE TABLE IF NOT EXISTS place_edits (
  id varchar(40) PRIMARY KEY,
  place_id varchar(40) NOT NULL REFERENCES places(id),
  creator_id varchar(40) NOT NULL REFERENCES users(id),
  proposed json NOT NULL,
  status varchar(20) NOT NULL DEFAULT 'pending',
  review_note text NOT NULL DEFAULT '',
  reviewed_by varchar(40) REFERENCES users(id),
  created_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE TABLE IF NOT EXISTS feed_exposures (
  id varchar(40) PRIMARY KEY,
  post_id varchar(40) NOT NULL REFERENCES posts(id),
  viewer_id varchar(40) NOT NULL REFERENCES users(id),
  created_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
  CONSTRAINT uq_exposure_viewer_post UNIQUE(post_id,viewer_id)
);
-- Fail rather than silently deleting previous reports. Deduplicate legacy
-- report rows with an audited migration if this guard reports a conflict.
CREATE UNIQUE INDEX IF NOT EXISTS uq_report_actor_target ON reports(reporter_id,target_type,target_id);
