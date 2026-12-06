"""Every routine step that Mrs Eve's rules can name is in the step map, and each step's categories exist.

app/chat/knowledge/routine_steps.py. The engine runs on many inputs; no model is called.
"""
import io
import itertools
import unittest
from contextlib import redirect_stdout

from app.chat.knowledge.routine_steps import ROUTINE_STEPS
from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SessionSignal
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload

# The values of `category` in the product index (scripts/catalogue/index_product_matrix.py).
CATALOGUE_CATEGORIES = {
    "Styler", "Leave In", "Cleanser", "Deep Conditioner", "Instant Conditioner", "Bundle / Kit", "Oil",
    "Tool / Accessory", "Treatment", "Scalp Treatment", "Detox",
}


class RoutineStepTests(unittest.TestCase):
    def test_every_step_of_the_rules_is_in_the_map(self):
        steps = set()
        signals = ["breakage_active", "scalp_sensitivity", "mineral_buildup", "coated_feel", "absorption_blocked",
                   "hold_loss", "clarified_recently"]
        intents = [SessionIntent(journey_state=j, intent_clarity="high", confidence_level=c, friction_score=f,
                                 emotional_state=e)
                   for j, c, f, e in [("diagnosing", "unsure", "low", "neutral"), ("discovering", "certain", "low", "hopeful"),
                                      ("diagnosing", "overwhelmed", "high", "fatigued"), ("post_purchase", "unsure", "low", "neutral")]]
        with redirect_stdout(io.StringIO()):
            for texture, porosity, density, elasticity, humidity in itertools.product(
                    ("2A", "3C", "4C"), ("low", "medium", "high"), ("low", "high"), ("low", "normal"), (None, "high")):
                profile = ProfileState(texture_type=texture, texture_label=texture, porosity=porosity, density=density,
                                       elasticity=elasticity, chemical_treatment=None)
                env = EnvironmentalContext(humidity_level=humidity)
                for signal_name in signals + [None]:
                    signal = SessionSignal(**({signal_name: True} if signal_name else {}))
                    for intent in intents:
                        strategy = build_strategy_payload(profile, signal, env, intent)
                        steps.update(strategy.routine_constraints.mandatory_steps)
        self.assertEqual(steps - set(ROUTINE_STEPS), set())
        self.assertIn("chelate", steps)

    def test_each_category_exists_in_the_catalogue(self):
        for name, step in ROUTINE_STEPS.items():
            with self.subTest(step=name):
                self.assertEqual(set(step.categories) - CATALOGUE_CATEGORIES, set())
