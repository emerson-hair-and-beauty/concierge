"""get_history returns the memory of the guest, read through app/chat/situation/read.py.

The reads are replaced by fakes, so no database is called.
"""
import asyncio
import unittest
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, SituationRecord, TurnContext
from app.chat.situation import read
from app.chat.tools.get_history import tool
from app.chat.tools.get_history.profile import (
    build_environment_context,
    build_profile,
    unknown_profile_fields,
)

CTX = TurnContext(
    user_id="guest-1",
    session_id="s1",
    messages=[{"role": "user", "content": "My curls drop by noon."}],
    profile=ProfileState(texture_type="3B", texture_label="Unspecified", porosity="medium", density="medium"),
    env=EnvironmentalContext(),
    unknown_profile_fields={"porosity"},
)
RECORD = SituationRecord(customer_id="guest-1", category="observation", field="hold_loss", value=True,
                         content="The signal detector set hold_loss to true.", quote="drop by noon",
                         source="detect_signals")


def _run(signals=(), states=(), records=()):
    with patch.object(read, "get_logged_signals", return_value=list(signals)) as read_signals, \
         patch.object(read, "get_session_decision_states", return_value=set(states)) as read_states, \
         patch.object(read, "get_active_records", return_value=list(records)) as read_records:
        out = asyncio.run(tool.run(tool.Input(), CTX))
    return out, (read_signals, read_states, read_records)


class GetHistoryToolTests(unittest.TestCase):
    def test_returns_the_earlier_signals_and_states(self):
        out, _ = _run(signals=["hold_loss"], states={"reset_first", "climate_control_first"})
        self.assertEqual(out.prior_signals, ["hold_loss"])
        self.assertEqual(out.prior_decision_states, ["climate_control_first", "reset_first"])

    def test_reads_this_chat_and_this_guest(self):
        _, (read_signals, read_states, read_records) = _run()
        read_signals.assert_called_once_with("s1")
        read_states.assert_called_once_with("s1")
        read_records.assert_called_once_with("guest-1")

    def test_returns_the_situation_and_its_text(self):
        out, _ = _run(records=[RECORD])
        self.assertEqual(out.situation, [RECORD])
        self.assertIn('the guest: "drop by noon"', out.situation_text)
        self.assertIn("- porosity: unknown", out.situation_text)


class UnknownProfileFieldsTests(unittest.TestCase):
    def test_a_field_the_guest_never_gave_is_unknown(self):
        metadata = {"texture": "Type 3C", "density": "High density"}
        self.assertEqual(unknown_profile_fields(metadata), {"porosity"})
        # The profile still holds a default, so the engine has a value.
        self.assertEqual(build_profile(metadata).porosity, "medium")

    def test_an_empty_profile_is_all_unknown(self):
        self.assertEqual(unknown_profile_fields({}), {"texture_type", "porosity", "density"})


class WeatherHistoryTests(unittest.TestCase):
    def _run_with_env(self, env, weather_fn):
        ctx = TurnContext(
            user_id="guest-1",
            session_id="s1",
            messages=CTX.messages,
            profile=CTX.profile,
            env=env,
        )
        with patch.object(read, "get_logged_signals", return_value=[]), \
             patch.object(read, "get_session_decision_states", return_value=set()), \
             patch.object(read, "get_active_records", return_value=[]), \
             patch.object(tool, "get_city_environmental_data", weather_fn):
            return asyncio.run(tool.run(tool.Input(), ctx))

    def test_country_only_location_skips_weather_lookup(self):
        calls = []

        async def fake_weather(city, attribute="all"):
            calls.append(city)
            return {"peak_humidity": 80, "peak_heat": 40}

        env = build_environment_context({"location": "United Arab Emirates"})
        self.assertIsNone(env.city)
        self.assertTrue(env.hard_water)
        out = self._run_with_env(env, fake_weather)
        self.assertEqual(calls, [])
        self.assertIsNone(out.env.humidity_level)

    def test_city_location_fetches_weather_and_sets_humidity_and_heat_bands(self):
        calls = []

        async def fake_weather(city, attribute="all"):
            calls.append(city)
            return {"peak_humidity": 78, "peak_heat": 38.0}

        env = build_environment_context({"location": "Dubai, UAE"})
        self.assertEqual(env.city, "Dubai")
        self.assertTrue(env.hard_water)
        out = self._run_with_env(env, fake_weather)
        self.assertEqual(calls, ["Dubai"])
        self.assertEqual(out.env.humidity_level, "high")
        self.assertEqual(out.env.heat_stress, "high")
        self.assertIn("- humidity: high", out.situation_text)
        self.assertIn("- heat: high", out.situation_text)

    def test_weather_failure_keeps_turn_running_with_existing_env(self):
        async def broken_weather(city, attribute="all"):
            raise RuntimeError("OpenWeather down")

        env = build_environment_context({"location": "Dubai, UAE"})
        out = self._run_with_env(env, broken_weather)
        self.assertEqual(out.env.city, "Dubai")
        self.assertTrue(out.env.hard_water)
        self.assertIsNone(out.env.humidity_level)
