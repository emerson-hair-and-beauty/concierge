-- Lock the tables that were open to everyone with the publishable key
-- (29 December 2026). They hold the guests' chats, profiles and routines.
--
-- Row level security is on, and no policy lets anon or authenticated in, so
-- only the secret key (service_role) can read and write.
--
-- Caution: run this only after the server (app/core/supabase.py) and the
-- website (web/src/lib/supabase.js in concierge-web-demo) use the secret key.
-- Before that, chats lose their memory and the profile builder cannot save.
--
-- To go back for one table: ALTER TABLE <name> DISABLE ROW LEVEL SECURITY;
-- GRANT SELECT, INSERT, UPDATE, DELETE ON <name> TO anon, authenticated;

BEGIN;

DO $$
DECLARE
    table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'chat_messages', 'user_metadata', 'user_routines', 'hair_events', 'wash_logs',
        'signal_events', 'decision_state_events', 'alert_log',
        'routine_recommendations', 'push_subscriptions',
        -- These two let the publishable key add rows. The server now adds them with the secret key.
        'executions', 'thesis_answers'
    ] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('REVOKE ALL ON public.%I FROM anon, authenticated', table_name);
    END LOOP;
END $$;

DROP POLICY IF EXISTS executions_insert_only ON public.executions;
DROP POLICY IF EXISTS thesis_answers_insert_only ON public.thesis_answers;

COMMIT;
