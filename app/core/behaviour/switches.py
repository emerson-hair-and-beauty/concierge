"""The settings that change what the concierge does.

Each setting keeps the name of its environment variable, so a value on Render
still works.
"""
import os

# The engine of a chat turn: "fixed" (the fixed plan) or "loop" (the model
# calls the tools). A request can also ask for an engine. docs/REBUILD_PLAN.md,
# phases 4b and 5. The loop is the default since 8 December 2026: the owner
# took it live for the January pop-up before the phase 5 test. Set "fixed" on
# Render to go back.
CONCIERGE_ENGINE = os.getenv("CONCIERGE_ENGINE", "loop")

# The country of a guest who saved no location. Emerson serves the UAE today.
# When it serves more countries, the guest's own location decides, and no
# prompt names a country (5 December 2026).
DEFAULT_COUNTRY = os.getenv("DEFAULT_COUNTRY", "UAE")

# The thesis step of the fixed plan. On ("1"), the concierge can ask one question
# that tests the engine's path. Off ("0"), the old clarification gate runs.
THESIS_CLARIFY = os.getenv("THESIS_CLARIFY", "1") == "1"

# Post-turn conversation telemetry tagging and server-side product_shown logging
# on live advisor chat turns (app/tracking/telemetry/).
TELEMETRY_ENABLED = os.getenv("TELEMETRY_ENABLED", "1") == "1"

# Live Klaviyo event sync for consented profiles (app/tracking/telemetry/klaviyo_sync.py).
# Off ("0") by default until enabled on Render, so local runs never push to live profiles.
TELEMETRY_KLAVIYO_SYNC = os.getenv("TELEMETRY_KLAVIYO_SYNC", "0") == "1"

# Team usage email alerts (app/tracking/telemetry/team_alerts.py). Sends an email
# via Resend or SMTP when TEAM_ALERT_EMAIL_TO and a mail transport are configured.
TEAM_ALERTS_ENABLED = os.getenv("TEAM_ALERTS_ENABLED", "1") == "1"

# Direct customer routine email delivery via Resend (app/routine/email/).
ROUTINE_EMAIL_ENABLED = os.getenv("ROUTINE_EMAIL_ENABLED", "1") == "1"
