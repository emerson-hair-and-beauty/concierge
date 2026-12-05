"""The route picks the engine of each turn: CONCIERGE_ENGINE, or the engine that a request asks for.

app/chat/route.py. Nothing runs a turn here.
"""
import unittest
from unittest.mock import patch

from app.chat import route


class EngineChoiceTests(unittest.TestCase):
    def test_the_fixed_plan_is_the_default(self):
        with patch.object(route, "CONCIERGE_ENGINE", "fixed"):
            self.assertEqual(route.pick_engine(None), "fixed")

    def test_a_request_can_ask_for_the_loop(self):
        with patch.object(route, "CONCIERGE_ENGINE", "fixed"):
            self.assertEqual(route.pick_engine("loop"), "loop")

    def test_the_setting_can_switch_every_turn_to_the_loop(self):
        with patch.object(route, "CONCIERGE_ENGINE", "loop"):
            self.assertEqual(route.pick_engine(None), "loop")

    def test_an_unknown_setting_gives_the_fixed_plan(self):
        with patch.object(route, "CONCIERGE_ENGINE", "react"):
            self.assertEqual(route.pick_engine(None), "fixed")
