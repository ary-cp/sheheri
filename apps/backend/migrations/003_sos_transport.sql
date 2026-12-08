CREATE TABLE IF NOT EXISTS sms_bindings (
  sender_digest varchar(64) PRIMARY KEY,
  user_id varchar(40) NOT NULL UNIQUE REFERENCES users(id),
  verified_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE TABLE IF NOT EXISTS emergency_presence (
  user_id varchar(40) PRIMARY KEY REFERENCES users(id),
  latitude double precision,
  longitude double precision,
  location geography(POINT,4326),
  opt_in boolean NOT NULL DEFAULT false,
  last_seen timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE INDEX IF NOT EXISTS ix_emergency_presence_location ON emergency_presence USING gist(location);
CREATE TABLE IF NOT EXISTS push_subscriptions (
  endpoint_hash varchar(64) PRIMARY KEY,
  user_id varchar(40) NOT NULL REFERENCES users(id),
  subscription json NOT NULL
);
CREATE TABLE IF NOT EXISTS emergency_events (
  id varchar(40) PRIMARY KEY,
  provider_message_id varchar(120) NOT NULL UNIQUE,
  user_id varchar(40) NOT NULL REFERENCES users(id),
  latitude double precision NOT NULL,
  longitude double precision NOT NULL,
  created_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE TABLE IF NOT EXISTS push_outbox (
  id varchar(40) PRIMARY KEY,
  event_id varchar(40) NOT NULL REFERENCES emergency_events(id),
  endpoint_hash varchar(64) NOT NULL REFERENCES push_subscriptions(endpoint_hash),
  status varchar(20) NOT NULL DEFAULT 'queued',
  attempts integer NOT NULL DEFAULT 0,
  retry_at timestamp,
  delivered_at timestamp,
  CONSTRAINT uq_sos_event_endpoint UNIQUE(event_id,endpoint_hash)
);
CREATE INDEX IF NOT EXISTS ix_push_outbox_queue ON push_outbox(status,retry_at);
