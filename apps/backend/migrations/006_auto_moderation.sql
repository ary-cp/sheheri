-- 006: automatic 3-step moderation (warning -> ghost_mode -> banned).
-- Review, back up, then run from apps/backend: python -m app.migrate --apply

-- 1. One source of truth for the account state. The older admin ban / unban
--    buttons changed users.is_banned without touching moderation_status, so
--    line the two up before the constraint below is enforced.
UPDATE users SET moderation_status = 'banned' WHERE is_banned AND moderation_status <> 'banned';
UPDATE users SET moderation_status = 'active' WHERE NOT is_banned AND moderation_status = 'banned';

--    If a row holds any other status, this file fails as a whole and none of
--    its statements are kept. Fix that row by hand rather than letting a
--    migration guess what it meant, then run --apply again.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'ck_user_moderation_status' AND conrelid = 'users'::regclass
  ) THEN
    ALTER TABLE users ADD CONSTRAINT ck_user_moderation_status
      CHECK (moderation_status IN ('active','warning','ghost_mode','banned'));
  END IF;
END $$;

-- 2. Ledger of automatic moderation steps. penalty_id names the transition
--    (account, new status, the status change it follows), so a repeated or
--    concurrent evaluation cannot insert, and so cannot apply, a step twice.
CREATE TABLE IF NOT EXISTS moderation_auto_actions (
  penalty_id varchar(120) PRIMARY KEY,
  user_id varchar(40) NOT NULL REFERENCES users(id),
  from_status varchar(20) NOT NULL,
  to_status varchar(20) NOT NULL,
  reporters integer NOT NULL,
  audience integer NOT NULL,
  ratio double precision NOT NULL,
  policy_version varchar(40) NOT NULL,
  created_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
  CONSTRAINT ck_auto_action_step CHECK (to_status IN ('warning','ghost_mode','banned'))
);
CREATE INDEX IF NOT EXISTS ix_moderation_auto_actions_user_created ON moderation_auto_actions(user_id, created_at);

-- 3. Indexes behind the evidence queries: "when did this account last change
--    step", "which authors were reported lately", "who is restricted now".
CREATE INDEX IF NOT EXISTS ix_moderation_actions_user_created ON moderation_actions(user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_reports_created_at ON reports(created_at);
CREATE INDEX IF NOT EXISTS ix_users_restricted ON users(moderation_status) WHERE moderation_status <> 'active';
