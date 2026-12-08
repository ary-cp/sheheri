-- 011: what a deleted account leaves for lawful requests, for a limited time.
-- Review, back up, then run from apps/backend: python -m app.migrate --apply
--
-- Deleting an account erases it at once from everything people can see. Its
-- sign-in details (alias, Google/GitHub/Twitter ids, business details, SMS
-- link) and its posts and comments that moderators removed or people reported
-- are kept here, encrypted with ENCRYPTION_KEY, until purge_after
-- (DELETED_ACCOUNT_HOLD_DAYS, 180 by default; India's IT Rules 2021 ask an
-- intermediary to keep registration details 180 days after an account ends
-- and removed content 180 days for investigations). The moderation sweep
-- erases a row once purge_after has passed. No route of the API reads it.
CREATE TABLE IF NOT EXISTS deleted_account_holds (
    user_id varchar(40) PRIMARY KEY,
    deleted_at timestamp without time zone NOT NULL,
    purge_after timestamp without time zone NOT NULL,
    sealed text NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_deleted_account_holds_purge ON deleted_account_holds (purge_after);
