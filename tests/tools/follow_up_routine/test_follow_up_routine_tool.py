"""follow_up_routine: reloads Mrs Eve's strategy rules for past advice without repeating searches or bypassing guards."""
import asyncio
import unittest

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SessionSignal, SituationRecord, TurnContext
from app.chat.tools.follow_up_routine import tool as follow_up_routine

PROFILE = ProfileState(texture_type="3C", texture_label="Spring curls", porosity="low", density="medium")
INTENT = SessionIntent(
    journey_state="post_purchase",
    intent_clarity="high",
    confidence_level="certain",
    friction_score="low",
    emotional_state="neutral",
)
CTX = TurnContext(
    "guest-1",
    "chat-1",
    [{"role": "user", "content": "How do I apply & layer these?"}],
    PROFILE,
    EnvironmentalContext(country="United Arab Emirates", hard_water=True),
)


def _advice(session_id: str, state: str, products: list[str], text: str) -> SituationRecord:
    return SituationRecord(
        id=f"adv-{session_id}-{state}",
        customer_id="guest-1",
        session_id=session_id,
        category="advice",
        field="decision_state",
        value={"decision_state": state, "product_ids": products},
        content=text,
        source="harness",
    )


class FollowUpRoutineToolTests(unittest.TestCase):
    def test_reloads_latest_session_advice_even_when_reset_was_already_delivered(self):
        older = _advice("chat-0", "climate_control_first", ["p-old"], "The concierge advised climate_control_first.")
        latest = _advice(
            "chat-1",
            "reset_first",
            ["p-detox", "p-cond", "p-gel"],
            "The concierge advised reset_first, and named Curl Detox Clarifying Shampoo.",
        )
        out = asyncio.run(follow_up_routine.run(follow_up_routine.Input(
            records=[older, latest],
            signals=SessionSignal(coated_feel=True),
            intent=INTENT,
            prior_decision_states=["reset_first"],
        ), CTX))

        self.assertIsNone(out.error)
        self.assertEqual(out.strategy.decision_state, "reset_first")
        self.assertEqual(out.routine_step_titles, ["Clarify", "Condition", "Light styling"])
        self.assertEqual(out.recommended_product_ids, ["p-detox", "p-cond", "p-gel"])
        self.assertIn("Curl Detox Clarifying Shampoo", out.advice_summary)

    def test_refuses_when_no_advice_exists_or_when_state_was_never_advised(self):
        no_advice = asyncio.run(follow_up_routine.run(follow_up_routine.Input(
            records=[],
            signals=SessionSignal(),
            intent=INTENT,
        ), CTX))
        self.assertIsNone(no_advice.strategy)
        self.assertIn("No earlier recommendation", no_advice.error)

        latest = _advice("chat-1", "balanced_routine_first", ["p-1"], "The concierge advised balanced_routine_first.")
        unguarded_new = asyncio.run(follow_up_routine.run(follow_up_routine.Input(
            records=[latest],
            signals=SessionSignal(),
            intent=INTENT,
            decision_state="reset_first",
        ), CTX))
        self.assertIsNone(unguarded_new.strategy)
        self.assertIn("has not been advised yet", unguarded_new.error)
