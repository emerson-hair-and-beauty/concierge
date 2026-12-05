"""Mrs Eve's guards: the rules that block a decision state (docs/REBUILD_PLAN.md, section 6.3).

A guard checks a decision state. It does not pick one. Each guard comes from a
rule that the decision engine already had. The engine's own pick uses the same
functions, so each rule exists in one place, and tests/tools/build_strategy/
test_decision_routing.py proves that the engine's picks did not change.

In the loop, build_strategy runs blocking_guard() on the model's guess. Mrs Eve
approves this list (decision D8). In the fixed plan, "recently" means the
signal flags of this chat. In the loop, it also covers the earlier chats of the
last RECENT_DAYS days.
"""
from typing import Iterable, Optional

from app.chat.models import ProfileState, SessionSignal

# Decision states where a structural/clinical concern already dictates the routine —
# texture-driven styling emphasis (cast, elongation) should not compete with that.
STRUCTURAL_PRIORITY_STATES = {"repair_first", "reset_first", "scalp_calm_first"}

# How long a wash, or advice to reset, counts as recent across chats. Mrs Eve
# decides the number (decision D9). Until she answers, it is 14 days.
RECENT_DAYS = 14

# The labels that count as recent across chats: a wash that the guest already did.
RECENT_LABELS = ("clarified_recently", "chelated_recently")


def wash_already_done(signal: SessionSignal) -> Optional[str]:
    """Why a reset would repeat a wash that the guest already did, or None.

    A clarifying wash does not remove minerals, so it does not block a reset for
    mineral deposits. A chelating wash blocks both kinds of reset.
    """
    if signal.mineral_buildup:
        return "the guest already did a chelating wash" if signal.chelated_recently else None
    if signal.clarified_recently or signal.chelated_recently:
        return "the guest already did a clarifying or chelating wash"
    return None


def reset_blocked(signal: SessionSignal, delivered_states: Iterable[str]) -> Optional[str]:
    """Why a reset is not allowed now, in plain words, or None when it is."""
    if not (signal.buildup_present or signal.coated_feel or signal.mineral_buildup):
        return ("A reset needs residue: buildup, a coated feel, or mineral deposits. "
                "Poor moisture retention alone is not proof of buildup.")
    done = wash_already_done(signal)
    if done:
        return f"No second wash: {done}."
    if "reset_first" in delivered_states:
        return "No repeat reset: the concierge already advised a reset."
    return None


def low_porosity_explains_absorption(signal: SessionSignal, profile: ProfileState) -> bool:
    """Low porosity slows absorption by itself, when the guest tried no wash."""
    return profile.porosity == "low" and not (signal.clarified_recently or signal.chelated_recently)


def blocking_guard(
    decision_state: str,
    signal: SessionSignal,
    profile: ProfileState,
    delivered_states: Iterable[str],
) -> Optional[str]:
    """The guard that blocks the decision state, in plain words, or None when every guard passes."""
    if decision_state not in STRUCTURAL_PRIORITY_STATES and (signal.breakage_active or signal.scalp_sensitivity):
        return "Structure first: breakage or a sensitive scalp comes before styling or climate."
    if decision_state == "reset_first":
        return reset_blocked(signal, delivered_states)
    if (
        decision_state == "repair_first"
        and signal.absorption_blocked
        and not signal.breakage_active
        and profile.elasticity != "low"
        and low_porosity_explains_absorption(signal, profile)
    ):
        return ("Low porosity is not damage: blocked absorption with low porosity, and no wash "
                "tried, does not call for repair.")
    return None
