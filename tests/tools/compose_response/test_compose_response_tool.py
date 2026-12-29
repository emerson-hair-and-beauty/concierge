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
from app.core.behaviour.prompts.writer import WRITER_DEPTH_INSTRUCTIONS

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


def _advice_parts(handover=None):
    intent = SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                           friction_score="low", emotional_state="neutral")
    with redirect_stdout(io.StringIO()):
        strategy = build_strategy_payload(PROFILE, SessionSignal(coated_feel=True), EnvironmentalContext(), intent)
        plan = resolve_delivery_plan(strategy.jte_input, strategy.decision_state)
    return tool.Input(strategy=strategy, delivery_plan=plan, handover=handover)


def _collect(inp):
    prompts = []

    async def fake_stream(prompt, temperature=0.1):
        prompts.append(prompt)
        yield {"type": "content", "content": "Hello"}

    async def collect():
        ctx = TurnContext(user_id="u1", session_id="s1", messages=MESSAGES, profile=PROFILE,
                          env=EnvironmentalContext())
        return [chunk async for chunk in tool.run(inp, ctx)]

    with patch.object(response_composer, "stream_text", fake_stream), redirect_stdout(io.StringIO()):
        return asyncio.run(collect()), prompts


class AskModeTests(unittest.TestCase):
    def test_ask_sends_one_question_without_a_model(self):
        chunks, prompts = _collect(tool.Input(mode="ask", question="Do you clarify?", options=["Yes", "No"]))
        self.assertEqual(prompts, [])
        self.assertEqual([c.as_event() for c in chunks], [{"type": "clarification", "content": {
            "question": "Do you clarify?",
            "options": [{"label": "Yes", "signal_hint": None}, {"label": "No", "signal_hint": None}],
        }}])

    def test_ask_sends_the_lead_in_and_the_question_as_one_message(self):
        chunks, _ = _collect(tool.Input(
            mode="ask", lead_in="Your profile says your scalp gets oily. ", question="How fast does the oil come back?",
        ))
        self.assertEqual(chunks[0].clarification.question,
                         "Your profile says your scalp gets oily. How fast does the oil come back?")

    def test_ask_needs_two_to_four_options(self):
        with self.assertRaises(ValueError):
            tool.Input(mode="ask", question="Do you clarify?", options=["Yes"])
        with self.assertRaises(ValueError):
            tool.Input(mode="ask", question="Do you clarify?", options=["A", "B", "C", "D", "E"])

    def test_advise_needs_the_strategy(self):
        with self.assertRaises(ValueError):
            tool.Input(mode="advise")


class LengthTests(unittest.TestCase):
    def test_every_length_has_a_hard_limit(self):
        # "long" had no limit, a live reply had 453 words, and guests found the replies
        # too long (9 December 2026).
        for depth, text in WRITER_DEPTH_INSTRUCTIONS.items():
            with self.subTest(depth=depth):
                self.assertIn("A hard limit", text)


class HandoverTests(unittest.TestCase):
    def test_the_writer_gets_the_handover_after_the_notes(self):
        handover = tool.Handover(situation="Waxy hair.", acting_on="buildup from heavy butters",
                                 limits=["porosity is not known"])
        _, prompts = _collect(_advice_parts(handover))
        self.assertIn("THE CONCIERGE'S REASONING FOR THIS TURN", prompts[0])
        self.assertIn("The advice acts on: buildup from heavy butters", prompts[0])
        self.assertIn("- porosity is not known", prompts[0])
        self.assertIn("Do not add a cause that is not in these notes.", prompts[0])

    def test_without_a_handover_the_prompt_does_not_change(self):
        # The fixed plan has no handover. tests/turn/test_fixed_plan.py checks its prompts too.
        _, prompts = _collect(_advice_parts())
        self.assertNotIn("THE CONCIERGE'S REASONING", prompts[0])


class BreakTests(unittest.TestCase):
    def test_the_writer_sees_a_break_in_the_chat(self):
        # 29 December 2026: the reply treated an itchy scalp from 14 days before as today's fact.
        block = response_composer._build_conversation_block([
            {"role": "assistant", "content": "What do you like most about his hair?", "at": "2026-12-14T11:20:30+00:00"},
            {"role": "user", "content": "The size and the bounce.", "at": "2026-12-29T07:31:13+00:00"},
        ])
        self.assertEqual(block, "Assistant: What do you like most about his hair?\n(14 days later)\n"
                                "User: The size and the bounce.")
        # Messages without a time give the same block as before.
        self.assertEqual(response_composer._build_conversation_block(MESSAGES[:2]),
                         "User: message 0\nAssistant: message 1")
