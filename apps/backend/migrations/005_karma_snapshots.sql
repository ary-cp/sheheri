-- Review/back up, pause traffic, apply schema and initialize snapshots before rollout.
ALTER TABLE users ADD COLUMN IF NOT EXISTS aura_vote_eligible boolean NOT NULL DEFAULT true;
CREATE TABLE IF NOT EXISTS aura_snapshots (
    id varchar(40) PRIMARY KEY,
    user_id varchar(40) NOT NULL REFERENCES users(id),
    policy_version varchar(40) NOT NULL,
    bucket bigint NOT NULL,
    slot varchar(120) NOT NULL DEFAULT 'batch',
    raw_aura double precision NOT NULL,
    display_aura integer NOT NULL,
    payload json NOT NULL,
    created_at timestamp NOT NULL DEFAULT now(),
    CONSTRAINT uq_aura_snapshot_slot UNIQUE(user_id, policy_version, bucket, slot),
    CONSTRAINT ck_aura_snapshot_nonnegative CHECK(raw_aura >= 0 AND display_aura >= 0)
);
CREATE INDEX IF NOT EXISTS ix_aura_snapshots_user_id ON aura_snapshots(user_id);
CREATE TABLE IF NOT EXISTS aura_penalties (
    penalty_id varchar(100) PRIMARY KEY,
    user_id varchar(40) NOT NULL REFERENCES users(id),
    admin_id varchar(40) REFERENCES users(id),
    target_type varchar(20) NOT NULL,
    target_id varchar(40) NOT NULL,
    amount integer NOT NULL CHECK(amount > 0),
    reason text NOT NULL,
    created_at timestamp NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_aura_penalties_user_id ON aura_penalties(user_id);
