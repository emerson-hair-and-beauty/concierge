-- Telemetry & Ecosystem Tracking Schema
-- Covers conversation usage themes/jobs-to-be-done, app-wide product view/click/cart
-- events, deduplicated Shopify paid orders, and read-only analytical views.
--
-- Server code accesses these tables with SUPABASE_SECRET_KEY (service_role).
-- No raw customer quotes, emails, or payment details are stored here.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Conversation usage telemetry (one row per tagged turn)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS conversation_telemetry (
    id               UUID        DEFAULT gen_random_uuid() PRIMARY KEY,
    execution_id     UUID        NULL,
    user_id          TEXT        NOT NULL,
    session_id       TEXT        NOT NULL,
    turn_index       INTEGER     NULL,
    surface          TEXT        NOT NULL DEFAULT 'advisor_chat',
    primary_job      TEXT        NOT NULL,
    secondary_jobs   TEXT[]      NOT NULL DEFAULT '{}',
    context_tags     TEXT[]      NOT NULL DEFAULT '{}',
    emergent_themes  TEXT[]      NOT NULL DEFAULT '{}',
    topic_summary    TEXT        NOT NULL DEFAULT '',
    decision_state   TEXT        NULL,
    active_signals   TEXT[]      NOT NULL DEFAULT '{}',
    products_shown   TEXT[]      NOT NULL DEFAULT '{}',
    turn_status      TEXT        NOT NULL DEFAULT 'completed',
    unmet_need       BOOLEAN     NOT NULL DEFAULT FALSE,
    gap_type         TEXT        NOT NULL DEFAULT 'none',
    gap_detail       TEXT        NULL,
    source           TEXT        NOT NULL DEFAULT 'live' CHECK (source IN ('live', 'backfill')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_conv_telemetry_execution
    ON conversation_telemetry (execution_id)
    WHERE execution_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_conv_telemetry_session_turn
    ON conversation_telemetry (session_id, turn_index)
    WHERE turn_index IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_conv_telemetry_created
    ON conversation_telemetry (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_conv_telemetry_primary_job
    ON conversation_telemetry (primary_job, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_conv_telemetry_user
    ON conversation_telemetry (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_conv_telemetry_session
    ON conversation_telemetry (session_id);
CREATE INDEX IF NOT EXISTS idx_conv_telemetry_context_tags
    ON conversation_telemetry USING GIN (context_tags);
CREATE INDEX IF NOT EXISTS idx_conv_telemetry_emergent_themes
    ON conversation_telemetry USING GIN (emergent_themes);
CREATE INDEX IF NOT EXISTS idx_conv_telemetry_gaps
    ON conversation_telemetry (gap_type, created_at DESC)
    WHERE unmet_need = TRUE;


-- ---------------------------------------------------------------------------
-- 2. Unified product & commerce interaction events across all surfaces
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS commerce_events (
    id             UUID           PRIMARY KEY,
    event_name     TEXT           NOT NULL CHECK (event_name IN (
                       'product_shown',
                       'product_viewed',
                       'product_clicked',
                       'product_added_to_cart',
                       'checkout_started',
                       'order_paid',
                       'routine_viewed',
                       'routine_saved'
                   )),
    surface        TEXT           NOT NULL DEFAULT 'app' CHECK (surface IN (
                       'advisor_chat',
                       'quiz',
                       'phase1_plan',
                       'recommendations',
                       'alert_nudge',
                       'shop',
                       'app'
                   )),
    user_id        TEXT           NULL,
    session_id     TEXT           NULL,
    execution_id   UUID           NULL,
    plan_id        UUID           NULL,
    product_id     TEXT           NULL,
    shopify_id     TEXT           NULL,
    variant_id     TEXT           NULL,
    product_name   TEXT           NULL,
    category       TEXT           NULL,
    routine_step   TEXT           NULL,
    order_id       TEXT           NULL,
    quantity       INTEGER        NULL,
    price          NUMERIC(12, 2) NULL,
    currency       TEXT           NULL,
    props          JSONB          NOT NULL DEFAULT '{}'::jsonb,
    occurred_at    TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    received_at    TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_commerce_events_name_time
    ON commerce_events (event_name, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_commerce_events_product
    ON commerce_events (product_id, event_name)
    WHERE product_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_commerce_events_shopify
    ON commerce_events (shopify_id, event_name)
    WHERE shopify_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_commerce_events_user
    ON commerce_events (user_id, occurred_at DESC)
    WHERE user_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_commerce_events_session
    ON commerce_events (session_id, occurred_at DESC)
    WHERE session_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_commerce_events_execution
    ON commerce_events (execution_id)
    WHERE execution_id IS NOT NULL;


-- ---------------------------------------------------------------------------
-- 3. Deduplicated Shopify orders/paid attribution ledger
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS commerce_orders (
    order_id     TEXT           PRIMARY KEY,
    webhook_id   TEXT           NOT NULL,
    user_id      TEXT           NULL,
    session_id   TEXT           NULL,
    execution_id UUID           NULL,
    plan_id      UUID           NULL,
    surface      TEXT           NOT NULL DEFAULT 'shop',
    total_price  NUMERIC(12, 2) NULL,
    currency     TEXT           NULL,
    line_items   JSONB          NOT NULL DEFAULT '[]'::jsonb,
    received_at  TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_commerce_orders_received
    ON commerce_orders (received_at DESC);
CREATE INDEX IF NOT EXISTS idx_commerce_orders_user
    ON commerce_orders (user_id, received_at DESC)
    WHERE user_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_commerce_orders_session
    ON commerce_orders (session_id)
    WHERE session_id IS NOT NULL;


-- ---------------------------------------------------------------------------
-- 4. Row-Level Security (service_role only)
-- ---------------------------------------------------------------------------

ALTER TABLE conversation_telemetry ENABLE ROW LEVEL SECURITY;
ALTER TABLE commerce_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE commerce_orders ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON conversation_telemetry, commerce_events, commerce_orders FROM anon, authenticated;
GRANT ALL ON conversation_telemetry, commerce_events, commerce_orders TO service_role;


-- ---------------------------------------------------------------------------
-- 5. Read-only analytical views for Supabase dashboard & internal reporting
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW telemetry_job_summary WITH (security_invoker = true) AS
SELECT
    primary_job,
    COUNT(*) AS turns,
    COUNT(DISTINCT session_id) AS unique_sessions,
    COUNT(DISTINCT user_id) AS unique_users,
    COUNT(*) FILTER (WHERE unmet_need) AS unmet_turns,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE unmet_need) / NULLIF(COUNT(*), 0),
        1
    ) AS unmet_pct,
    COUNT(*) FILTER (WHERE cardinality(products_shown) > 0) AS turns_with_products
FROM conversation_telemetry
GROUP BY primary_job
ORDER BY turns DESC;


CREATE OR REPLACE VIEW telemetry_theme_rollup WITH (security_invoker = true) AS
WITH all_tags AS (
    SELECT 'context' AS tag_kind, UNNEST(context_tags) AS tag, session_id, user_id, created_at
    FROM conversation_telemetry
    UNION ALL
    SELECT 'emergent' AS tag_kind, UNNEST(emergent_themes) AS tag, session_id, user_id, created_at
    FROM conversation_telemetry
)
SELECT
    tag_kind,
    tag,
    COUNT(*) AS mentions,
    COUNT(DISTINCT session_id) AS unique_sessions,
    COUNT(DISTINCT user_id) AS unique_users,
    MAX(created_at) AS last_seen_at
FROM all_tags
GROUP BY tag_kind, tag
ORDER BY mentions DESC;


CREATE OR REPLACE VIEW telemetry_unmet_gaps WITH (security_invoker = true) AS
SELECT
    gap_type,
    primary_job,
    COALESCE(NULLIF(gap_detail, ''), '(unspecified)') AS gap_detail,
    COUNT(*) AS occurrences,
    COUNT(DISTINCT user_id) AS unique_users,
    MAX(created_at) AS last_seen_at
FROM conversation_telemetry
WHERE unmet_need = TRUE
GROUP BY gap_type, primary_job, COALESCE(NULLIF(gap_detail, ''), '(unspecified)')
ORDER BY occurrences DESC;


CREATE OR REPLACE VIEW telemetry_product_funnel WITH (security_invoker = true) AS
SELECT
    COALESCE(product_id, shopify_id, 'unknown') AS product_key,
    MAX(product_name) AS product_name,
    MAX(category) AS category,
    COUNT(*) FILTER (WHERE event_name = 'product_shown') AS shown_count,
    COUNT(*) FILTER (WHERE event_name = 'product_viewed') AS viewed_count,
    COUNT(*) FILTER (WHERE event_name = 'product_clicked') AS clicked_count,
    COUNT(*) FILTER (WHERE event_name = 'product_added_to_cart') AS add_to_cart_count,
    COUNT(*) FILTER (WHERE event_name = 'order_paid') AS purchased_count,
    COALESCE(SUM(COALESCE(quantity, 1)) FILTER (WHERE event_name = 'order_paid'), 0) AS units_sold
FROM commerce_events
WHERE COALESCE(product_id, shopify_id) IS NOT NULL
GROUP BY COALESCE(product_id, shopify_id, 'unknown')
ORDER BY purchased_count DESC, clicked_count DESC, viewed_count DESC, shown_count DESC;


CREATE OR REPLACE VIEW telemetry_theme_to_purchase WITH (security_invoker = true) AS
WITH session_themes AS (
    SELECT DISTINCT session_id, primary_job, UNNEST(
        CASE
            WHEN cardinality(context_tags) + cardinality(emergent_themes) > 0
            THEN context_tags || emergent_themes
            ELSE ARRAY['(no_tag)']
        END
    ) AS theme
    FROM conversation_telemetry
),
session_funnel AS (
    SELECT
        session_id,
        BOOL_OR(event_name IN ('product_viewed', 'product_clicked')) AS engaged_product,
        BOOL_OR(event_name = 'product_added_to_cart') AS added_to_cart,
        BOOL_OR(event_name = 'order_paid') AS purchased
    FROM commerce_events
    WHERE session_id IS NOT NULL
    GROUP BY session_id
)
SELECT
    st.primary_job,
    st.theme,
    COUNT(DISTINCT st.session_id) AS sessions,
    COUNT(DISTINCT st.session_id) FILTER (WHERE COALESCE(sf.engaged_product, FALSE)) AS sessions_viewed_or_clicked,
    COUNT(DISTINCT st.session_id) FILTER (WHERE COALESCE(sf.added_to_cart, FALSE)) AS sessions_added_to_cart,
    COUNT(DISTINCT st.session_id) FILTER (WHERE COALESCE(sf.purchased, FALSE)) AS sessions_purchased
FROM session_themes st
LEFT JOIN session_funnel sf USING (session_id)
GROUP BY st.primary_job, st.theme
ORDER BY sessions_purchased DESC, sessions_viewed_or_clicked DESC, sessions DESC;

REVOKE ALL ON
    telemetry_job_summary,
    telemetry_theme_rollup,
    telemetry_unmet_gaps,
    telemetry_product_funnel,
    telemetry_theme_to_purchase
FROM anon, authenticated;

GRANT SELECT ON
    telemetry_job_summary,
    telemetry_theme_rollup,
    telemetry_unmet_gaps,
    telemetry_product_funnel,
    telemetry_theme_to_purchase
TO service_role;

COMMIT;
