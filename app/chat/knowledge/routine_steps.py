"""The routine steps of Mrs Eve's rules, and the catalogue categories that serve each one.

The decision engine names the steps of a routine (for example "clarify",
"condition", "light_styler"). The product search uses this map to search one
step: only the products of that step's categories. A step with no category is
a method, not a product (for example "stretch_or_elongate").

The chat's product search and Phase 1's plans (app/routine/plans/generator.py)
both use this map. Phase 1 shows the titles to the guest, so Emerson can approve
a title without a change to the rules.

The categories are the values of the `category` field in the product index
(scripts/catalogue/index_product_matrix.py). Two of Mrs Eve's first-choice
clarifying shampoos are in "Detox", so the wash steps of a reset also search
"Detox". Until 6 December 2026, Phase 1 had its own copy of this map, without
"chelate", "Detox" or "Scalp Treatment".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List


@dataclass(frozen=True)
class RoutineStep:
    title: str                 # the step in plain words, e.g. "Clarify"
    categories: tuple = ()     # the catalogue categories that serve the step; empty for a method


ROUTINE_STEPS: dict[str, RoutineStep] = {
    "gentle_cleanse": RoutineStep("Gentle cleanse", ("Cleanser",)),
    "cleanse": RoutineStep("Cleanse", ("Cleanser",)),
    "clarify": RoutineStep("Clarify", ("Cleanser", "Detox")),
    "chelate": RoutineStep("Chelate", ("Cleanser", "Detox")),
    "condition": RoutineStep("Condition", ("Instant Conditioner", "Deep Conditioner")),
    "light_condition": RoutineStep("Light conditioning", ("Instant Conditioner",)),
    "protein_treatment": RoutineStep("Protein treatment", ("Treatment", "Deep Conditioner")),
    "scalp_treatment": RoutineStep("Scalp care", ("Scalp Treatment", "Treatment")),
    "moisture_seal": RoutineStep("Seal in moisture", ("Leave In", "Oil")),
    "moisturise": RoutineStep("Moisturise", ("Leave In",)),
    "light_styler": RoutineStep("Light styling", ("Styler",)),
    "anti_humectant_styler": RoutineStep("Humidity protection", ("Styler",)),
    "style": RoutineStep("Style", ("Styler",)),
    "gel_or_cast": RoutineStep("Build definition and hold", ("Styler",)),
    "seal": RoutineStep("Seal", ("Oil",)),
    "sealant": RoutineStep("Seal", ("Oil",)),
    "steam_or_heat_treatment": RoutineStep("Support moisture absorption"),
    "stretch_or_elongate": RoutineStep("Gently stretch your curls"),
    "maintain_current_steps": RoutineStep("Maintain your routine"),
}

# The steps that a product serves: the steps that the product search can search.
PRODUCT_STEPS = tuple(name for name, step in ROUTINE_STEPS.items() if step.categories)


def step_titles(names: Iterable[str]) -> List[str]:
    """The titles of the routine steps, in the same order. A step without a title is left out."""
    return [ROUTINE_STEPS[name].title for name in names if name in ROUTINE_STEPS]

# The categories of the wash steps. With mineral deposits, a wash step offers
# only the chelating product (Mrs Eve: never a generic clarifier for minerals).
WASH_CATEGORIES = frozenset({"Cleanser", "Detox"})
