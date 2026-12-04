"""Mrs Eve's guards block a decision state that breaks one of her rules.

app/chat/tools/build_strategy/guards.py (docs/REBUILD_PLAN.md, section 6.3).
test_decision_routing.py proves that the engine's own pick, which uses the same
guards, did not change.
"""
import unittest

from app.chat.models import ProfileState, SessionSignal
from app.chat.tools.build_strategy.guards import blocking_guard

LOW = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")
HIGH = LOW.model_copy(update={"porosity": "high"})

CASES = [
    # (what the case shows, decision state, signals, profile, earlier states, the guard that blocks it)
    ("a reset needs residue", "reset_first", SessionSignal(absorption_blocked=True), LOW, [], "A reset needs residue"),
    ("a coating allows a reset", "reset_first", SessionSignal(coated_feel=True), LOW, [], None),
    ("no second clarify", "reset_first", SessionSignal(coated_feel=True, clarified_recently=True), LOW, [],
     "No second wash"),
    ("a chelate also completes a clarifying reset", "reset_first",
     SessionSignal(coated_feel=True, chelated_recently=True), LOW, [], "No second wash"),
    ("a clarify does not block a reset for minerals", "reset_first",
     SessionSignal(mineral_buildup=True, clarified_recently=True), LOW, [], None),
    ("no second chelate", "reset_first", SessionSignal(mineral_buildup=True, chelated_recently=True), LOW, [],
     "No second wash"),
    ("no repeat reset", "reset_first", SessionSignal(coated_feel=True), LOW, ["reset_first"], "No repeat reset"),
    ("structure first: breakage", "hold_and_definition_first", SessionSignal(breakage_active=True), LOW, [],
     "Structure first"),
    ("structure first: a sensitive scalp", "climate_control_first", SessionSignal(scalp_sensitivity=True), LOW, [],
     "Structure first"),
    ("breakage allows repair", "repair_first", SessionSignal(breakage_active=True), LOW, [], None),
    ("low porosity is not damage", "repair_first", SessionSignal(absorption_blocked=True), LOW, [],
     "Low porosity is not damage"),
    ("high porosity with blocked absorption allows repair", "repair_first",
     SessionSignal(absorption_blocked=True), HIGH, [], None),
    ("a wash that failed allows repair", "repair_first",
     SessionSignal(absorption_blocked=True, clarified_recently=True), LOW, [], None),
    ("no guard for a plain routine", "balanced_routine_first", SessionSignal(), LOW, [], None),
]


class GuardTests(unittest.TestCase):
    def test_each_guard(self):
        for shows, state, signals, profile, earlier, expected in CASES:
            with self.subTest(shows):
                reason = blocking_guard(state, signals, profile, earlier)
                if expected is None:
                    self.assertIsNone(reason)
                else:
                    self.assertTrue(reason and reason.startswith(expected), reason)
