"""End-to-end test of the alerts pipeline, against the real Supabase and weather API.

Live test: it runs only with --live. It writes rows for a random test user to
alert_log and user_metadata, and deletes them at the end.

It drives process_alerts with fixed signal snapshots, so no model is called.
It checks:
  - the climate lookup (location -> weather -> temperature and humidity)
  - that sent alerts are saved to alert_log
  - that a cooldown stops an alert from firing again
  - that a new signal still fires while other alerts are on cooldown
  - the cron alerts (long gap, performance review, day-3 pulse, weather defense)
  - the banner shape of db.get_pending_alerts

Prereqs: SUPABASE_URL, SUPABASE_KEY and WEATHER_API_KEY in app/.env, and the
alert_log, signal_events and user_metadata tables in Supabase.

Run from the project root: python -m pytest tests/test_alerts_e2e.py --live
"""

import asyncio
import unittest
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.database import get_db
from app.core.environment import get_city_environmental_data
from app.core.supabase import get_supabase
from app.tracking.alerts.alert_service import process_alerts

LOCATION = "Dubai"

EMPTY_SNAPSHOT = {
    "absorption_blocked": False,
    "hold_loss": False,
    "breakage_active": False,
    "buildup_present": False,
    "coated_feel": False,
}


def delete_test_rows(user_id: str) -> None:
    supabase = get_supabase()
    for table in ("alert_log", "signal_events", "user_metadata"):
        supabase.table(table).delete().eq("user_id", user_id).execute()


async def fetch_env(location: str) -> dict:
    """Build the climate the same way the chat alerts do."""
    env = {"country": location}
    weather = await get_city_environmental_data(location, attribute="all")
    if weather:
        env["temp_c"] = weather.get("peak_heat")
        env["humidity"] = weather.get("peak_humidity")
    return env


def alert_types(alerts) -> list:
    return [a.alert_type for a in alerts]


@pytest.mark.live
class AlertsEndToEndTests(unittest.TestCase):
    def new_user(self, prefix: str) -> str:
        user_id = f"{prefix}-{uuid.uuid4().hex[:8]}"
        self.addCleanup(delete_test_rows, user_id)
        return user_id

    def test_chat_alerts_and_cooldowns(self):
        user_id = self.new_user("e2e-alerts")
        db = get_db()
        self.assertTrue(db.update_user_location(user_id, LOCATION), "could not save the location")
        env = asyncio.run(fetch_env(LOCATION))
        self.assertIn("temp_c", env, f"the weather did not resolve: {env}")

        # Turn 1: a buildup signal in Dubai.
        types1 = alert_types(process_alerts(user_id, {**EMPTY_SNAPSHOT, "buildup_present": True}, **env))
        with self.subTest("signal alert fires"):
            self.assertIn("buildup_filtration_check", types1)
        with self.subTest("hard water alert fires for Dubai"):
            self.assertIn("hard_water_cleansing", types1)

        # Turn 2: the same inputs. The cooldown must hold every alert of turn 1.
        types2 = alert_types(process_alerts(user_id, {**EMPTY_SNAPSHOT, "buildup_present": True}, **env))
        with self.subTest("cooldown holds"):
            self.assertFalse(set(types2) & set(types1), f"these fired again: {types2}")

        # Turn 3: a new signal fires; the alerts of turn 1 stay on cooldown.
        types3 = alert_types(process_alerts(user_id, {**EMPTY_SNAPSHOT, "breakage_active": True}, **env))
        with self.subTest("new signal fires"):
            self.assertIn("breakage_protein_check", types3)
        with self.subTest("turn-1 alerts stay on cooldown"):
            self.assertFalse(set(types3) & set(types1))

        # Turn 4: the cron path, 35 days after the last of 3 washes.
        now = datetime.now(timezone.utc)
        wash_logs = [{"created_at": (now - timedelta(days=d)).isoformat()} for d in (35, 42, 49)]
        types4 = alert_types(process_alerts(
            user_id, snapshot=EMPTY_SNAPSHOT, wash_logs=wash_logs,
            user_meta={"primary_goal": "strength"}, current_date=now,
        ))
        with self.subTest("long gap"):
            self.assertIn("long_gap_clarify", types4)
        with self.subTest("performance review after exactly 3 washes"):
            self.assertIn("performance_review_3_washes", types4)

        # The banner inbox keeps its old response shape.
        banner = db.get_pending_alerts(user_id, limit=10)
        self.assertTrue(banner, "expected at least one banner row")
        self.assertTrue({"scenario", "prompt", "created_at"} <= set(banner[0]), f"got {sorted(banner[0])}")

    def test_cron_day_3_pulse_and_weather_defense(self):
        user_id = self.new_user("e2e-cron")
        get_db().update_user_location(user_id, LOCATION)
        now = datetime.now(timezone.utc)
        types = alert_types(process_alerts(
            user_id,
            snapshot=EMPTY_SNAPSHOT,
            wash_logs=[{"created_at": (now - timedelta(days=3)).isoformat()}],
            routine={"shampoo": {"ingredients": ["Water", "Polyquaternium-69"]}},
            user_meta={"primary_goal": "strength"},
            humidity=80,  # fixed: forces the weather defense rule
            current_date=now,
        ))
        with self.subTest("day-3 pulse for a strength goal"):
            self.assertIn("day_3_pulse_strength", types)
        with self.subTest("weather defense: humidity >= 70% and a humectant"):
            self.assertIn("weather_defense_humectants", types)
