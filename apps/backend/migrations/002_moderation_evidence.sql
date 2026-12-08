CREATE TABLE IF NOT EXISTS moderation_actions (
  id varchar(40) PRIMARY KEY,
  user_id varchar(40) NOT NULL REFERENCES users(id),
  admin_id varchar(40) NOT NULL REFERENCES users(id),
  action varchar(20) NOT NULL,
  reason text NOT NULL,
  created_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE INDEX IF NOT EXISTS ix_feed_exposures_post_created ON feed_exposures(post_id,created_at);
CREATE INDEX IF NOT EXISTS ix_reports_target_created ON reports(target_type,target_id,created_at);
