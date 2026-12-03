-- One row for each chat turn: what the pipeline decided, and how long it took.
-- app/services/decision_state/turn_record.py writes it. The name and the fields
-- follow the Execution entity of the design (docs/REBUILD_PLAN.md, section 5.2).
-- `actions` holds the steps of the turn, in order, each with its time in ms.
-- The row holds no message text; that is in chat_messages.

CREATE TABLE IF NOT EXISTS executions (
    id               UUID        DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id          TEXT        NOT NULL,
    session_id       TEXT        NOT NULL,
    execution_type   TEXT        NOT NULL DEFAULT 'chat_turn',
    engine           TEXT        NOT NULL DEFAULT 'fixed',
    status           TEXT        NOT NULL,
    started_at       TIMESTAMPTZ NOT NULL,
    completed_at     TIMESTAMPTZ NOT NULL,
    first_content_ms INTEGER,
    total_ms         INTEGER,
    actions          JSONB       NOT NULL DEFAULT '[]'::jsonb,
    created_at       TIMESTAMPTZ DEFAULT NOW() NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_executions_user_id    ON executions (user_id);
CREATE INDEX IF NOT EXISTS idx_executions_session_id ON executions (session_id);

-- The app uses the publishable key. It can add rows but cannot read them, the
-- same as thesis_answers. Read the rows in the Supabase dashboard.
ALTER TABLE executions ENABLE ROW LEVEL SECURITY;
CREATE POLICY executions_insert_only ON executions
    FOR INSERT TO anon, authenticated WITH CHECK (true);

-- Hide the table from the public API schema. Inserts with returning=minimal need no SELECT.
REVOKE SELECT, UPDATE, DELETE ON executions FROM anon, authenticated;
