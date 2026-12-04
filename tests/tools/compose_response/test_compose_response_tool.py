"""compose_response streams the writer's events, and gives the writer the last 6 messages.

The writer model is replaced by a fake. test_product_exposure.py and
tests/test_tone.py check the prompt itself.
"""
import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SessionSignal, TurnContext
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload
from app.chat.tools.compose_response import response_composer, tool
from app.chat.tools.delivery_plan.jte import resolve_delivery_plan

PROFILE = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")
MESSAGES = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"message {i}"} for i in range(8)]


class ComposeResponseToolTests(unittest.TestCase):
    def test_streams_the_writer_events_with_the_recent_messages(self):
        prompts = []

        async def fake_stream(prompt, temperature=0.1):
            prompts.append(prompt)
            yield {"type": "content", "content": "Hello"}
            yield {"type": "token_usage", "model": "fake", "usage": {}}

        intent = SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                               friction_score="low", emotional_state="neutral")
        ctx = TurnContext(user_id="u1", session_id="s1", messages=MESSAGES, profile=PROFILE,
                          env=EnvironmentalContext())

        async def collect():
            return [chunk async for chunk in tool.run(tool.Input(strategy=strategy, delivery_plan=plan), ctx)]

        with patch.object(response_composer, "stream_text", fake_stream), redirect_stdout(io.StringIO()):
            strategy = build_strategy_payload(PROFILE, SessionSignal(coated_feel=True), EnvironmentalContext(), intent)
            plan = resolve_delivery_plan(strategy.jte_input, strategy.decision_state)
            chunks = asyncio.run(collect())

        self.assertEqual([c.type for c in chunks], ["content", "token_usage"])
        self.assertEqual(chunks[0].as_event(), {"type": "content", "content": "Hello"})
        self.assertIn("message 7", prompts[0])
        self.assertIn("message 2", prompts[0])
        self.assertNotIn("message 1", prompts[0])
