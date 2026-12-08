"""The profile of the website's profile builder, as user_metadata saves it.

app/chat/tools/get_history/profile.py. The builder saves labels, for example
"Spring curls" and "Mixed Porosity", and the rules need a curl type and a
porosity that they know.
"""
import io
import unittest
from contextlib import redirect_stdout

from app.chat.tools.build_strategy.decision_engine import build_strategy_payload
from app.chat.tools.get_history.profile import (
    build_environment_context, build_profile, curl_type_code, unknown_profile_fields,
)
from app.chat.models import SIGNAL_NAMES, SessionSignal
from tests.routing_cases import ENV_HW, ENV_MED, P3C, P4A, P4B, intent

# A profile as the builder saved it in the test of 8 December 2026.
SAVED = {
    "location": "United Arab Emirates", "emirate": "Dubai", "texture": "Spring curls",
    "density": "Medium", "moisture_behaviour": "Mixed Porosity", "has_filtration": "No filtration",
}


class CurlPatternTests(unittest.TestCase):
    def test_each_builder_pattern_gets_its_own_curl_type(self):
        codes = {label: curl_type_code(label) for label in ("Soft waves", "Loose curls", "Spring curls", "Tight coils")}
        self.assertEqual(codes, {"Soft waves": "2B", "Loose curls": "3A", "Spring curls": "3C", "Tight coils": "4B"})

    def test_the_value_of_a_chip_and_an_older_saved_code_also_work(self):
        self.assertEqual([curl_type_code(t) for t in ("spring_curls", "Type 4A", "3b")], ["3C", "4A", "3B"])

    def test_the_profile_uses_the_code_and_keeps_the_label(self):
        profile = build_profile(SAVED)
        self.assertEqual((profile.texture_type, profile.texture_label), ("3C", "Spring curls"))

    def test_words_with_no_curl_type_leave_the_texture_unknown(self):
        metadata = dict(SAVED, texture="not sure")
        self.assertEqual(build_profile(metadata).texture_type, "3B")
        self.assertEqual(unknown_profile_fields(metadata), {"texture_type"})


class MixedPorosityTests(unittest.TestCase):
    def test_mixed_porosity_is_kept(self):
        self.assertEqual(build_profile(SAVED).porosity, "mixed")
        self.assertEqual(unknown_profile_fields(SAVED), set())

    def test_mixed_porosity_gets_the_medium_rules(self):
        # The same decision and routine as medium: each signal alone, and none,
        # on three profiles, with and without hard water.
        signals = [SessionSignal()] + [SessionSignal(**{name: True}) for name in SIGNAL_NAMES]
        for base in (P3C, P4A, P4B):
            for env in (ENV_MED, ENV_HW):
                for signal in signals:
                    with self.subTest(texture=base.texture_type, hard_water=env.hard_water, signal=signal):
                        self.assertEqual(self._payload(base, "mixed", signal, env),
                                         self._payload(base, "medium", signal, env))

    @staticmethod
    def _payload(base, porosity, signal, env) -> dict:
        profile = base.model_copy(update={"porosity": porosity})
        with redirect_stdout(io.StringIO()):
            payload = build_strategy_payload(profile, signal, env, intent(journey_state="diagnosing")).model_dump()
        payload["product_filters"].pop("porosity_match")   # the search reads mixed as medium
        return payload

    def test_a_porosity_that_names_no_level_is_unknown(self):
        self.assertEqual(unknown_profile_fields(dict(SAVED, moisture_behaviour="Unknown")), {"porosity"})


class WaterFilterTests(unittest.TestCase):
    def test_a_water_filter_means_no_hard_water(self):
        # The exact answers that the builder saves (a live guest, 8 December 2026).
        self.assertTrue(build_environment_context(SAVED).hard_water)
        self.assertFalse(build_environment_context(dict(SAVED, has_filtration="Yes, I have filtration")).hard_water)

    def test_no_answer_about_a_filter_keeps_the_hard_water(self):
        self.assertTrue(build_environment_context(dict(SAVED, has_filtration=None)).hard_water)
