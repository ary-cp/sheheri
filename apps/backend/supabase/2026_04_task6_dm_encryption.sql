-- Task 6 · DM at-rest encryption
--
-- Adds `encrypted_content` to direct_messages. Fernet tokens are base64-ish
-- strings (~100+ chars) so TEXT with no length cap. Nullable for back-compat:
-- rows predating this migration still rely on `content`, and the app falls
-- back to that when encrypted_content is NULL.

ALTER TABLE direct_messages
    ADD COLUMN IF NOT EXISTS encrypted_content TEXT;

-- No backfill — legacy plaintext rows stay in `content` and the reader path
-- handles both cases. New writes populate encrypted_content and set content
-- to the placeholder "[encrypted]".
