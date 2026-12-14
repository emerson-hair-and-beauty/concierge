"""The options that app/core/llm.py sends to OpenAI.

A model that thinks takes an effort and the fast tier. A model that does not
think, such as gpt-4.1-mini, refuses an effort, so it gets temperature 0.
"""
import asyncio
import unittest
from unittest.mock import patch

from app.core import llm


class OptionsTests(unittest.TestCase):
    def test_a_call_with_an_effort_uses_the_fast_tier(self):
        with patch.object(llm, "SERVICE_TIER", "priority"):
            self.assertEqual(llm._options("none"), {"reasoning_effort": "none", "service_tier": "priority"})

    def test_an_empty_tier_turns_the_fast_tier_off(self):
        with patch.object(llm, "SERVICE_TIER", ""):
            self.assertEqual(llm._options("low"), {"reasoning_effort": "low"})

    def test_a_call_without_an_effort_uses_temperature_0_and_the_standard_tier(self):
        with patch.object(llm, "SERVICE_TIER", "priority"):
            self.assertEqual(llm._options(None), {"temperature": 0})
            self.assertEqual(llm._options(""), {"temperature": 0})


class GenerateJsonTests(unittest.TestCase):
    def _sent(self, **kwargs):
        sent = {}

        async def fake_json(prompt, model, effort):
            sent.update(model=model, effort=effort)
            return {}

        with patch.object(llm, "READER_PROVIDER", "openai"), \
                patch.object(llm, "DETECTOR_MODEL", "detector-model"), \
                patch.object(llm, "DETECTOR_EFFORT", "none"), \
                patch.object(llm, "_openai_json", fake_json):
            asyncio.run(llm.generate_json("prompt", **kwargs))
        return sent

    def test_without_a_model_the_call_uses_the_detector_model_and_effort(self):
        self.assertEqual(self._sent(), {"model": "detector-model", "effort": "none"})

    def test_a_model_of_the_caller_does_not_take_the_detector_effort(self):
        # The profile summary names gpt-4.1-mini, which refuses an effort.
        self.assertEqual(self._sent(model="gpt-4.1-mini"), {"model": "gpt-4.1-mini", "effort": None})


if __name__ == "__main__":
    unittest.main()
