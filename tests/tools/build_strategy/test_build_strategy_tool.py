"""build_strategy gives the engine the signals, the intent, the profile and the earlier states.

tests/tools/build_strategy/test_decision_routing.py checks the rules themselves.
"""
import asyncio
import io
import unittest
from contextlib import redirect_stdout

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SessionSignal, TurnContext
from app.chat.tools.build_strategy import tool

INTENT = SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                       friction_score="low", emotional_state="neutral")
CTX = TurnContext(
    user_id="u1",
    session_id="s1",
    messages=[{"role": "user", "content": "My hair feels coated."}],
    profile=ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium"),
    env=EnvironmentalContext(),
)


def _decision(signals: SessionSignal, prior=()) -> str:
    inp = tool.Input(signals=signals, intent=INTENT, prior_decision_states=list(prior))
    with redirect_stdout(io.StringIO()):
        return asyncio.run(tool.run(inp, CTX)).strategy.decision_state


class BuildStrategyToolTests(unittest.TestCase):
    def test_breakage_gives_repair(self):
        self.assertEqual(_decision(SessionSignal(breakage_active=True)), "repair_first")

    def test_a_coating_gives_a_reset(self):
        self.assertEqual(_decision(SessionSignal(coated_feel=True)), "reset_first")

    def test_the_earlier_states_reach_the_rules(self):
        # The rules do not advise a second reset in the same chat.
        self.assertNotEqual(_decision(SessionSignal(coated_feel=True), prior=["reset_first"]), "reset_first")


class LoopModeTests(unittest.TestCase):
    """The loop gives the decision state of the model's guess. The guards check it."""

    def _run(self, decision_state: str, signals: SessionSignal, prior=()):
        inp = tool.Input(signals=signals, intent=INTENT, prior_decision_states=list(prior),
                         decision_state=decision_state)
        with redirect_stdout(io.StringIO()):
            return asyncio.run(tool.run(inp, CTX))

    def test_a_guess_that_passes_gets_the_rules_of_its_state(self):
        # The engine would pick reset_first here. The model's guess wins when the guards pass it.
        out = self._run("hold_and_definition_first", SessionSignal(coated_feel=True))
        self.assertIsNone(out.blocked_by)
        self.assertEqual(out.strategy.decision_state, "hold_and_definition_first")
        self.assertIn("gel_or_cast", out.strategy.routine_constraints.mandatory_steps)

    def test_a_guard_blocks_a_reset_without_residue(self):
        out = self._run("reset_first", SessionSignal(absorption_blocked=True))
        self.assertIsNone(out.strategy)
        self.assertTrue(out.blocked_by.startswith("A reset needs residue"))

    def test_a_guard_blocks_a_repeat_reset(self):
        out = self._run("reset_first", SessionSignal(coated_feel=True), prior=["reset_first"])
        self.assertTrue(out.blocked_by.startswith("No repeat reset"))

    def test_an_unknown_state_is_refused(self):
        with self.assertRaises(ValueError):
            tool.Input(signals=SessionSignal(), intent=INTENT, decision_state="detox_first")
