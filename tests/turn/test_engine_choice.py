"""The route picks the engine of each turn: CONCIERGE_ENGINE, or the engine that a request asks for.

app/chat/route.py. Nothing runs a turn here.
"""
import importlib
import os
import unittest
from unittest.mock import patch

from app.chat import route
from app.core.behaviour import switches


class EngineChoiceTests(unittest.TestCase):
    def test_the_loop_is_the_default(self):
        # The owner took the loop live on 8 December 2026. Without a value on Render, the loop runs.
        with patch.dict(os.environ):
            os.environ.pop("CONCIERGE_ENGINE", None)
            self.assertEqual(importlib.reload(switches).CONCIERGE_ENGINE, "loop")
        importlib.reload(switches)

    def test_the_setting_can_switch_every_turn_to_the_fixed_plan(self):
        with patch.object(route, "CONCIERGE_ENGINE", "fixed"):
            self.assertEqual(route.pick_engine(None), "fixed")

    def test_a_request_can_ask_for_the_loop(self):
        with patch.object(route, "CONCIERGE_ENGINE", "fixed"):
            self.assertEqual(route.pick_engine("loop"), "loop")

    def test_the_setting_can_switch_every_turn_to_the_loop(self):
        with patch.object(route, "CONCIERGE_ENGINE", "loop"):
            self.assertEqual(route.pick_engine(None), "loop")

    def test_a_request_can_carry_the_intake(self):
        request = route.AdvisorChatRequest(
            user_id="guest_1", session_id="chat-1", message="Here is my curl profile.",
            intake={"hair_type": "Spring curls", "concern": "frizz", "current_products": None},
        )
        self.assertEqual(request.intake.concern, "frizz")
        self.assertIsNone(route.AdvisorChatRequest(user_id="g", session_id="c", message="Hi").intake)

    def test_an_unknown_setting_gives_the_fixed_plan(self):
        with patch.object(route, "CONCIERGE_ENGINE", "react"):
            self.assertEqual(route.pick_engine(None), "fixed")
