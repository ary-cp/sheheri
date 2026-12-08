-- 012: consent before an account exists, grievances, and erasing what is no
-- longer needed. Review, back up, then run from apps/backend:
-- python -m app.migrate --apply

-- 1. Which privacy notice an account accepted and when, and when the
--    reminders the IT Rules ask for (rules and privacy policy once a year,
--    consequences of breaking the rules every three months) were last shown.
--    Accounts made before this update have none: the web app asks them once.
ALTER TABLE users ADD COLUMN IF NOT EXISTS consent_version varchar(20);
ALTER TABLE users ADD COLUMN IF NOT EXISTS consent_at timestamp without time zone;
ALTER TABLE users ADD COLUMN IF NOT EXISTS privacy_reminded_at timestamp without time zone;
ALTER TABLE users ADD COLUMN IF NOT EXISTS rules_reminded_at timestamp without time zone;

-- 2. Every acceptance, kept as proof (DPDP Act section 6(10)); never updated.
CREATE TABLE IF NOT EXISTS consent_records (
    id varchar(40) PRIMARY KEY,
    user_id varchar(40) NOT NULL REFERENCES users(id),
    notice_version varchar(20) NOT NULL,
    language varchar(10) NOT NULL,
    adult_declared boolean NOT NULL,
    source varchar(20) NOT NULL,
    given_at timestamp without time zone NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_consent_records_user ON consent_records (user_id, given_at);

-- 3. Complaints to the grievance officer and requests about personal data,
--    from people with or without an account.
CREATE TABLE IF NOT EXISTS grievances (
    id varchar(40) PRIMARY KEY,
    user_id varchar(40) REFERENCES users(id),
    category varchar(30) NOT NULL,
    target varchar(300),
    description text NOT NULL,
    contact varchar(200),
    language varchar(10) NOT NULL,
    status varchar(20) NOT NULL,
    created_at timestamp without time zone NOT NULL,
    due_at timestamp without time zone NOT NULL,
    response text,
    responded_at timestamp without time zone,
    closed_at timestamp without time zone,
    handled_by varchar(40),
    access_key_hash varchar(64),
    CONSTRAINT ck_grievance_status CHECK (status IN ('open','in_progress','resolved','rejected'))
);
CREATE INDEX IF NOT EXISTS ix_grievances_status_due ON grievances (status, due_at);
CREATE INDEX IF NOT EXISTS ix_grievances_user ON grievances (user_id, created_at);

-- 4. Photos to erase from storage (uploads/ or Cloudinary) once nothing uses
--    them: a deleted post's photo stayed reachable by its address before.
CREATE TABLE IF NOT EXISTS media_deletions (
    url varchar(255) PRIMARY KEY,
    queued_at timestamp without time zone NOT NULL,
    delete_after timestamp without time zone NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    last_error varchar(200)
);
CREATE INDEX IF NOT EXISTS ix_media_deletions_due ON media_deletions (delete_after);

-- 5. Erasing feed history and notifications older than their retention
--    period reads them by age (FEED_HISTORY_DAYS, NOTIFICATION_RETENTION_DAYS).
--    About 5 s at 3.8 million feed_exposures rows; writes to that table wait.
CREATE INDEX IF NOT EXISTS ix_feed_exposures_created ON feed_exposures (created_at);
CREATE INDEX IF NOT EXISTS ix_notifications_created_at ON notifications (created_at);
