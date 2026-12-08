-- Adds the columns of the guest profile builder (concierge-web-demo, 8 December
-- 2026) to user_metadata. The website saves them with the core profile
-- (web/src/app/actions/advisorProfile.js). `location` stays the country, for
-- the hard-water check, and `emirate` holds the emirate. Each value is the text
-- that the website saves, for example "yes" or "no" for in_ac and
-- has_filtration. Idempotent; safe to run more than once.

BEGIN;

ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS emirate           TEXT;
ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS main_concern      TEXT;
ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS current_products  TEXT;
ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS gender            TEXT;
ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS hair_length       TEXT;
ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS in_ac             TEXT;
ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS has_filtration    TEXT;
ALTER TABLE user_metadata ADD COLUMN IF NOT EXISTS hair_photo_url    TEXT;

COMMIT;
