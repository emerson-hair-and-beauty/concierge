"""detect_signals runs both detectors on the last 10 messages and returns typed results.

The detectors are replaced by fakes, so no model is called.
"""
import asyncio
import unittest
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, TurnContext
from app.chat.tools.detect_signals import intent_detector, signal_detector, tool

MESSAGES = [{"role": "user", "content": f"message {i}"} for i in range(12)]
INTENT = SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                       friction_score="low", emotional_state="neutral")


class DetectSignalsToolTests(unittest.TestCase):
    def setUp(self):
        self.ctx = TurnContext(
            user_id="u1",
            session_id="s1",
            messages=MESSAGES,
            profile=ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium"),
            env=EnvironmentalContext(),
        )
        self.seen = {}

    def _run(self, detected, known=""):
        async def fake_signals(messages, known=""):
            self.seen["signals"] = messages
            self.seen["known"] = known
            return detected

        async def fake_intent(messages, window_size=10):
            self.seen["intent"] = (messages, window_size)
            return INTENT

        with patch.object(signal_detector, "detect_signals", fake_signals), \
             patch.object(intent_detector, "process_session_intent", fake_intent):
            return asyncio.run(tool.run(tool.Input(known=known), self.ctx))

    def test_both_detectors_read_the_last_ten_messages(self):
        self._run({"hold_loss": True})
        self.assertEqual(self.seen["signals"], MESSAGES[-10:])
        self.assertEqual(self.seen["intent"], (MESSAGES, 10))

    def test_returns_the_labels_as_typed_fields(self):
        out = self._run({"hold_loss": True, "confidence_score": 1, "evidence_quote": "drop by noon"})
        self.assertTrue(out.signals.hold_loss)
        self.assertFalse(out.signals.breakage_active)
        self.assertEqual(out.signals.confidence_score, 1.0)
        self.assertIs(type(out.signals.confidence_score), float)
        self.assertEqual(out.signals.evidence_quote, "drop by noon")
        self.assertEqual(out.intent, INTENT)

    def test_passes_on_the_quotes_corrections_and_what_is_known(self):
        out = self._run({"hold_loss": True, "quotes": {"hold_loss": "drop by noon"},
                         "corrections": {"clarified_recently": "I never clarified"}},
                        known="- clarified_recently: true")
        self.assertEqual(self.seen["known"], "- clarified_recently: true")
        self.assertEqual(out.quotes, {"hold_loss": "drop by noon"})
        self.assertEqual(out.corrections, {"clarified_recently": "I never clarified"})
