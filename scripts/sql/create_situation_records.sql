-- The situation model: what the concierge remembers about a guest, across chats
-- (docs/REBUILD_PLAN.md, section 5). app/chat/situation/write.py adds the rows,
-- and app/chat/situation/read.py reads them. The fields follow the
-- SituationRecord of the design (app/chat/models.py).
--
-- Rows are only added. A correction adds a new row that supersedes the old one,
-- and the code changes only the status of the old row. No row is deleted, so
-- each error can be traced.

CREATE TABLE IF NOT EXISTS situation_records (
    id            UUID        DEFAULT gen_random_uuid() PRIMARY KEY,
    customer_id   TEXT        NOT NULL,
    session_id    TEXT,
    execution_id  UUID,
    category      TEXT        NOT NULL CHECK (category IN (
                      'user_reported_fact', 'observation', 'hypothesis', 'advice',
                      'expert_confirmed_assessment', 'outcome')),
    field         TEXT,
    value         JSONB,
    content       TEXT        NOT NULL,
    quote         TEXT,
    source        TEXT        NOT NULL CHECK (source IN ('detect_signals', 'get_history', 'loop_model', 'harness')),
    based_on      TEXT[]      NOT NULL DEFAULT '{}',
    status        TEXT        NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'superseded')),
    supersedes_id UUID        REFERENCES situation_records (id),
    created_at    TIMESTAMPTZ DEFAULT NOW() NOT NULL,

    -- A fact from the guest, and a label from the chat, keep the guest's own words.
    CONSTRAINT situation_records_quote CHECK (
        quote IS NOT NULL OR NOT (category = 'user_reported_fact' OR source = 'detect_signals')
    )
);

CREATE INDEX IF NOT EXISTS idx_situation_records_customer ON situation_records (customer_id, status);

-- The rows hold the guests' own words. The publishable key is visible to anyone
-- who opens the website, so it must not read them. Row level security is on, and
-- no policy lets anon or authenticated in. Only a server-side secret key
-- (service_role) can read and write the table.
ALTER TABLE situation_records ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON situation_records FROM anon, authenticated;
