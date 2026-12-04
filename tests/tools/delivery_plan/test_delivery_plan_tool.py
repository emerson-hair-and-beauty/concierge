"""delivery_plan gives the JTE the strategy, and returns the delivery plan."""
import asyncio
import io
import unittest
from contextlib import redirect_stdout

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SessionSignal, TurnContext
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload
from app.chat.tools.delivery_plan import tool

PROFILE = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")
CTX = TurnContext(
    user_id="u1",
    session_id="s1",
    messages=[{"role": "user", "content": "I am exhausted. Just tell me one thing."}],
    profile=PROFILE,
    env=EnvironmentalContext(),
)


def _plan(intent: SessionIntent, signals: SessionSignal = SessionSignal()):
    with redirect_stdout(io.StringIO()):
        strategy = build_strategy_payload(PROFILE, signals, EnvironmentalContext(), intent)
        return strategy, asyncio.run(tool.run(tool.Input(strategy=strategy), CTX)).plan


class DeliveryPlanToolTests(unittest.TestCase):
    def test_an_overwhelmed_guest_sees_no_products(self):
        overwhelmed = SessionIntent(journey_state="reassurance", intent_clarity="low",
                                    confidence_level="overwhelmed", friction_score="high",
                                    emotional_state="fatigued")
        strategy, plan = _plan(overwhelmed)
        self.assertEqual(strategy.decision_state, "simplify_and_reduce_friction")
        self.assertEqual(plan.product_exposure, "hidden")

    def test_a_reset_is_explained_at_length(self):
        diagnosing = SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                                   friction_score="low", emotional_state="neutral")
        strategy, plan = _plan(diagnosing, SessionSignal(coated_feel=True))
        self.assertEqual(strategy.decision_state, "reset_first")
        self.assertEqual((plan.response_depth, plan.product_exposure), ("long", "selective"))
