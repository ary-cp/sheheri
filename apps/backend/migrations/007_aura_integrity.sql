-- 007: Aura ledger constraints and the "latest snapshot" index.
-- Review, back up, then run from apps/backend: python -m app.migrate --apply
--
-- The application runs correctly before and after this file. It adds nothing
-- the code depends on; it stops rows that must never exist from being stored.
--
-- It needs short exclusive locks on votes and aura_rewards and blocks writes
-- to aura_snapshots while the index is built. Run it with the API and the
-- Aura worker stopped, or at least at a quiet moment.

-- If something else is using those tables, give up after five seconds instead
-- of queueing: a queued exclusive lock makes every later read of the table
-- queue behind it. When that happens the whole file is rolled back, nothing
-- is kept, and it can simply be run again.
SET LOCAL lock_timeout = '5s';

-- 1. Look before changing anything. If rows that break a rule are already
--    there, stop with a readable message and keep none of this file. A
--    migration must not guess what such a row was meant to be, and it never
--    deletes or rewrites a vote or a reward.
DO $$
DECLARE
  bad_votes bigint;
  bad_rewards bigint;
BEGIN
  SELECT count(*) INTO bad_votes FROM votes WHERE net_addition NOT IN (-1, 1);
  SELECT count(*) INTO bad_rewards FROM aura_rewards WHERE amount < 0;
  IF bad_votes > 0 OR bad_rewards > 0 THEN
    RAISE EXCEPTION USING MESSAGE =
      '007 stopped and changed nothing: ' || bad_votes || ' vote row(s) hold a value other than -1 or +1, and '
      || bad_rewards || ' reward row(s) hold a negative amount. Inspect them with'
      || ' "SELECT * FROM votes WHERE net_addition NOT IN (-1, 1)" and'
      || ' "SELECT * FROM aura_rewards WHERE amount < 0", decide by hand what each should be, then run --apply again.';
  END IF;
END $$;

-- 2. One current vote is -1 or +1 (a cleared vote is no row), and a reward
--    is never negative. The API already enforces both; now the database does.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'ck_vote_value' AND conrelid = 'votes'::regclass
  ) THEN
    ALTER TABLE votes ADD CONSTRAINT ck_vote_value CHECK (net_addition IN (-1, 1));
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'ck_aura_reward_nonnegative' AND conrelid = 'aura_rewards'::regclass
  ) THEN
    ALTER TABLE aura_rewards ADD CONSTRAINT ck_aura_reward_nonnegative CHECK (amount >= 0);
  END IF;
END $$;

-- 3. "The latest snapshot of this profile" is read on every profile view and
--    by every publication. Without this index it sorts the profile's history.
CREATE INDEX IF NOT EXISTS ix_aura_snapshots_user_latest ON aura_snapshots(user_id, policy_version, created_at, id);
