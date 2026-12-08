CREATE TABLE IF NOT EXISTS lifetime_interactions (
    id varchar(40) PRIMARY KEY,
    actor_id varchar(40) NOT NULL REFERENCES users(id),
    recipient_id varchar(40) NOT NULL REFERENCES users(id),
    target_type varchar(20) NOT NULL,
    target_id varchar(40) NOT NULL,
    channel varchar(10) NOT NULL,
    kind varchar(15) NOT NULL,
    created_at timestamp NOT NULL DEFAULT now(),
    CONSTRAINT uq_lifetime_actor_target_channel UNIQUE (actor_id, target_type, target_id, channel),
    CONSTRAINT ck_lifetime_kind CHECK ((channel = 'vote' AND kind IN ('likes','dislikes')) OR (channel = 'save' AND kind = 'bookmarks')),
    CONSTRAINT ck_lifetime_not_self CHECK (actor_id <> recipient_id)
);
CREATE INDEX IF NOT EXISTS ix_lifetime_interactions_recipient_id ON lifetime_interactions(recipient_id);
-- Backfill/recalculate in an explicit reviewed step: python -m app.migrate_lifetime_aura --apply
