"""summarize_profile: summarizes only the saved curl profile answers, with a template fallback."""
import asyncio
import contextlib
import io
import unittest
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, TurnContext
from app.chat.tools.summarize_profile import tool as summarize_profile
from app.core import voice_check

PROFILE = ProfileState(texture_type="3A", texture_label="Loose curls", porosity="mixed", density="medium")
CTX = TurnContext(
    "guest-1",
    "chat-1",
    [{"role": "user", "content": "SECRET CHAT TEXT THAT MUST NEVER REACH THE SUMMARY"}],
    PROFILE,
    EnvironmentalContext(),
)

METADATA = {
    "texture": "Loose curls",
    "density": "Medium Density",
    "hair_length": "very_long",
    "moisture_behaviour": "Mixed Porosity",
    "humidity_response": "Frizz / Expansion",
    "scalp": "Dry",
    "damage": "Not Chemically Treated",
    "in_ac": "Yes, most of the day",
    "has_filtration": "No filtration",
    "hair_goals": ["scalp_health", "moisture"],
    "main_concern": "Scalp care / buildup",
    "current_products": "__skip__",
}


def _run(metadata, fake_json):
    seen = []

    async def call_json(prompt, model=None):
        seen.append((prompt, model))
        return await fake_json(prompt, model)

    with patch.object(summarize_profile, "generate_json", call_json), \
         contextlib.redirect_stdout(io.StringIO()):
        out = asyncio.run(summarize_profile.run(summarize_profile.Input(metadata=metadata), CTX))
    return out, seen


class SummarizeProfileToolTests(unittest.TestCase):
    def test_uses_the_fast_model_with_only_the_saved_answers(self):
        clean_summary = (
            "You have very long loose curls with mixed porosity, medium density, and a dry scalp. "
            "Your hair puffs up in humid weather, you spend most of the day in air conditioning without a water filter, "
            "and your main concern is scalp care and buildup."
        )

        async def ok(prompt, model):
            return {"summary": f"  {clean_summary}  "}

        out, [(prompt, model)] = _run(METADATA, ok)
        self.assertEqual(out.source, "model")
        self.assertEqual(out.summary, clean_summary)
        self.assertEqual(model, summarize_profile.PROFILE_SUMMARY_MODEL)
        self.assertIn("Curl pattern: Loose curls.", prompt)
        self.assertIn("Hair length: very long.", prompt)
        self.assertIn("Goals: scalp health, moisture.", prompt)
        self.assertIn("Main concern: Scalp care / buildup.", prompt)
        self.assertNotIn("__skip__", prompt)
        self.assertNotIn("SECRET CHAT TEXT", prompt)

    def test_falls_back_to_the_template_when_the_model_breaks_a_voice_rule(self):
        async def dashed(prompt, model):
            return {"summary": "You have loose curls—and they might need moisture."}

        out, _ = _run(METADATA, dashed)
        self.assertEqual(out.source, "template")
        self.assertTrue(out.summary.startswith("Here is what you told us about your curls. Curl pattern: Loose curls."))
        self.assertEqual(voice_check.check(out.summary), [])

    def test_falls_back_to_the_template_on_timeout_error_or_empty_json(self):
        async def slow(prompt, model):
            await asyncio.sleep(0.2)
            return {"summary": "Too late."}

        async def broken(prompt, model):
            raise RuntimeError("provider down")

        async def empty(prompt, model):
            return {"summary": "   "}

        with patch.object(summarize_profile, "PROFILE_SUMMARY_SECONDS", 0.02):
            timed_out, _ = _run(METADATA, slow)
        errored, _ = _run(METADATA, broken)
        blank, _ = _run(METADATA, empty)

        for out in (timed_out, errored, blank):
            self.assertEqual(out.source, "template")
            self.assertIn("Porosity: Mixed Porosity.", out.summary)
            self.assertEqual(voice_check.check(out.summary), [])

    def test_empty_profile_returns_no_summary_and_skips_the_model(self):
        async def never_called(prompt, model):
            raise AssertionError("generate_json should not be called when metadata has no answers")

        out, seen = _run({"first_name": "Sara"}, never_called)
        self.assertIsNone(out.summary)
        self.assertIsNone(out.source)
        self.assertEqual(seen, [])
