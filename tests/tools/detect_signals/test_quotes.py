"""The signal detector asks for the guest's words behind each label, and for corrections.

app/chat/tools/detect_signals/signal_detector.py (docs/REBUILD_PLAN.md, section 5.6).
The model is replaced by a fake, so no model is called.
"""
import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app.chat.tools.detect_signals import signal_detector

MESSAGES = [{"role": "user", "content": "My hair feels waxy. I clarified last week."}]


def _detect(answer: dict, known: str = ""):
    prompts = []

    async def fake_generate_json(prompt, **model_options):
        prompts.append(prompt)
        return dict(answer)

    with patch.object(signal_detector, "generate_json", fake_generate_json), redirect_stdout(io.StringIO()):
        result = asyncio.run(signal_detector.detect_signals(MESSAGES, known=known))
    return result, prompts


class QuoteTests(unittest.TestCase):
    def test_keeps_one_quote_for_each_label_that_is_on(self):
        result, _ = _detect({
            "coated_feel": True, "clarified_recently": True, "confidence_score": 0.8,
            "quotes": {"coated_feel": "My hair feels waxy", "clarified_recently": "I clarified last week",
                       "buildup_present": "waxy"},
        })
        # buildup_present is false, so its quote contradicts it and is dropped.
        self.assertEqual(result["quotes"], {"coated_feel": "My hair feels waxy",
                                            "clarified_recently": "I clarified last week"})

    def test_a_quote_is_not_a_condition_for_a_label(self):
        # The fixed plan routes on the labels. A missing quote must not change them.
        result, _ = _detect({"coated_feel": True, "confidence_score": 0.8})
        self.assertTrue(result["coated_feel"])
        self.assertEqual(result["quotes"], {})

    def test_the_fixed_plan_prompt_adds_only_the_quote_request(self):
        _, prompts = _detect({"coated_feel": True})
        self.assertTrue(prompts[0].startswith(signal_detector.DETECTION_PROMPT.format(
            conversation="USER: My hair feels waxy. I clarified last week.")))
        self.assertTrue(prompts[0].endswith(signal_detector.QUOTES_FORMAT))
        self.assertNotIn("already knows", prompts[0])

    def test_what_the_concierge_knows_comes_with_the_correction_request(self):
        result, prompts = _detect(
            {"coated_feel": True, "corrections": {"clarified_recently": "I never clarified", "not_a_label": "x"}},
            known="- clarified_recently: true",
        )
        self.assertIn("What the concierge already knows about this customer:\n- clarified_recently: true", prompts[0])
        self.assertEqual(result["corrections"], {"clarified_recently": "I never clarified"})

    def test_a_failed_call_gives_no_quotes(self):
        async def failing(prompt, **model_options):
            raise RuntimeError("the model is down")

        with patch.object(signal_detector, "generate_json", failing), redirect_stdout(io.StringIO()):
            result = asyncio.run(signal_detector.detect_signals(MESSAGES))
        self.assertEqual((result["quotes"], result["corrections"]), ({}, {}))
