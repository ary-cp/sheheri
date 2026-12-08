ALTER TABLE users ADD COLUMN IF NOT EXISTS is_verified_business boolean NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS business_name varchar(120);
ALTER TABLE users ADD COLUMN IF NOT EXISTS business_category varchar(60);
ALTER TABLE users ADD COLUMN IF NOT EXISTS business_phone varchar(20);
ALTER TABLE users ADD COLUMN IF NOT EXISTS business_address varchar(255);
ALTER TABLE places ADD COLUMN IF NOT EXISTS business_id varchar(40) REFERENCES users(id);
CREATE INDEX IF NOT EXISTS ix_users_is_verified_business ON users(is_verified_business);
CREATE INDEX IF NOT EXISTS ix_places_business_id ON places(business_id);

CREATE TABLE IF NOT EXISTS flash_offers (
    id varchar(40) PRIMARY KEY,
    business_id varchar(40) NOT NULL REFERENCES users(id),
    place_id varchar(40) REFERENCES places(id),
    title varchar(120) NOT NULL,
    description text NOT NULL,
    discount_tag varchar(40) NOT NULL,
    expires_at timestamp NOT NULL DEFAULT (timezone('utc', now()) + interval '24 hours'),
    created_at timestamp NOT NULL DEFAULT timezone('utc', now()),
    is_active boolean NOT NULL DEFAULT true,
    CONSTRAINT ck_flash_offer_expiry CHECK (expires_at > created_at)
);
CREATE INDEX IF NOT EXISTS ix_flash_offers_business_id ON flash_offers(business_id);
CREATE INDEX IF NOT EXISTS ix_flash_offers_place_id ON flash_offers(place_id);
CREATE INDEX IF NOT EXISTS ix_flash_offers_is_active ON flash_offers(is_active);
CREATE INDEX IF NOT EXISTS ix_flash_offers_expires_at ON flash_offers(expires_at);
CREATE INDEX IF NOT EXISTS ix_flash_offers_business_active_expiry ON flash_offers(business_id, is_active, expires_at);

CREATE TABLE IF NOT EXISTS business_reviews (
    id varchar(40) PRIMARY KEY,
    business_id varchar(40) NOT NULL REFERENCES users(id),
    admin_id varchar(40) NOT NULL REFERENCES users(id),
    place_id varchar(40) REFERENCES places(id),
    action varchar(20) NOT NULL,
    reason text NOT NULL,
    created_at timestamp NOT NULL DEFAULT timezone('utc', now())
);
CREATE INDEX IF NOT EXISTS ix_business_reviews_business_id ON business_reviews(business_id);
