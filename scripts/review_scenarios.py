"""The fixed customer cases that the review scripts and the tone tests use.

reviews.py and build_blind_review.py generate replies for these cases, and
tests/test_tone.py checks the judge and the prompt versions against them. They
came from scripts/evaluate_tone_ranking.py, which was deleted with the Simasia
tone model.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.decision_state.jte import resolve_delivery_plan  # noqa: E402
from app.services.decision_state.models import (  # noqa: E402
    EnvironmentalContext,
    JTEInput,
    ProductFilters,
    ProfileState,
    ResponseComposerInput,
    StrategyPayload,
    TextureModifiers,
)


def _texture(label: str = "medium") -> TextureModifiers:
    return TextureModifiers(
        shrinkage_factor=label, fragility_index=label, definition_difficulty=label, label=label
    )


def _scenario(
    *,
    decision_state: str,
    message: str,
    journey: str,
    clarity: str = "medium",
    confidence: str = "unsure",
    friction: str = "moderate",
    emotion: str = "neutral",
    porosity: str = "high",
    env: EnvironmentalContext | None = None,
) -> ResponseComposerInput:
    """Build composer input the way production does: describe the customer, derive the plan.

    A scenario says who is asking and what state they routed to. It does not get
    to pick the voice — `resolve_delivery_plan` does that, from the same inputs
    the live pipeline uses.

    This used to hand-write the `JTEDeliveryPlan`, and every scenario reviewed a
    voice the pipeline cannot emit: `reset_first` was tested as
    troubleshoot/medium/expert_calm where production sends educate/long/
    warm_reassuring. The `JTEInput` was junk too (`journey_state="exploring"`,
    `intent_clarity="clear"` — neither is in the enum), so `readiness_score` came
    out 0 every time. Both are fixed by deriving instead of declaring.

    The five intent fields must be real enum values from `SessionIntent`; anything
    else scores zero and silently drags readiness to `low`.
    """
    jte_input = JTEInput(
        journey_state=journey,
        intent_clarity=clarity,
        confidence_level=confidence,
        friction_score=friction,
        emotional_state=emotion,
    )
    return ResponseComposerInput(
        strategy_payload=StrategyPayload(
            decision_state=decision_state,
            product_filters=ProductFilters(texture_modifiers=_texture()),
            jte_input=jte_input,
        ),
        jte_delivery_plan=resolve_delivery_plan(jte_input, decision_state),
        profile_state=ProfileState(
            texture_type="3B",
            texture_label="curly",
            porosity=porosity,
            density="medium",
            humidity_response="frizzes",
            routine_flags=[],
        ),
        env=env,
        candidate_products=[],
        recent_messages=[{"role": "user", "content": message}],
    )


# Every entry here was migrated in one edit when the settings bug was fixed. A
# half-migrated SCENARIOS, where some keys derive their plan and others declare
# it, is worse than either end state: the mislabelled ones look identical.
#
# Verdicts recorded before that migration are still valid as a wording
# comparison — both arms of the ed7cedf1db2a vs 847425ed0fc1 test used the same
# wrong settings — but the per-setting rows in `reviews.py stats` from those
# batches are mislabelled and should not be read.
SCENARIOS = {
    "breakage": _scenario(
        decision_state="repair_first",
        journey="diagnosing",
        message=(
            "my hair keeps snapping when i detangle and theres little broken pieces "
            "all over my shoulders"
        ),
    ),
    "buildup": _scenario(
        decision_state="reset_first",
        journey="troubleshooting",
        message="my curls have gone limp and my leave-in just sits on top of my hair now",
        porosity="low",
    ),
    # Same chain as "buildup" (reset_first), deliberately different customer
    # wording. That pairing scored 2 out of 2 with the brand expert, and a second
    # question through it is what separates "these instructions work" from "that
    # one question was easy". Without this, a good result on buildup alone proves
    # nothing about the instructions.
    "coated": _scenario(
        decision_state="reset_first",
        journey="troubleshooting",
        message="everything i put on my hair feels like it just sits there and my curls feel heavy and dull",
        porosity="low",
    ),
    "climate": _scenario(
        decision_state="climate_control_first",
        journey="diagnosing",
        message="my definition is gone by lunchtime every day here in Dubai",
        env=EnvironmentalContext(
            humidity_level="high", heat_stress="high", ac_exposure="high", hard_water=True
        ),
    ),
    "frustrated": _scenario(
        decision_state="simplify_and_reduce_friction",
        journey="troubleshooting",
        clarity="low",
        confidence="overwhelmed",
        friction="high",
        emotion="frustrated",
        message="ive tried everything and nothing works, im honestly ready to just cut it all off",
    ),
}
