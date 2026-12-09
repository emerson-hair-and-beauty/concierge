from app.chat.knowledge.strategy_rules import strategy_for_state
from app.chat.models import (
    EnvironmentalContext,
    ProfileState,
    SessionIntent,
    SessionSignal,
    StrategyPayload,
)
from app.chat.tools.build_strategy.guards import (
    low_porosity_explains_absorption,
    reset_blocked,
)


# ---------------------------------------------------------------------------
# Step 1: Hard overrides — highest priority, checked first
# ---------------------------------------------------------------------------

def _resolve_hard_override(
    signal: SessionSignal,
    env: EnvironmentalContext,
    profile: ProfileState,
    delivered_states: frozenset[str] = frozenset(),
) -> str | None:
    # Active breakage always takes top priority — structural damage first
    if signal.breakage_active:
        return "repair_first"

    # Scalp sensitivity is a separate pathway from buildup — soothing, not clarifying
    if signal.scalp_sensitivity:
        return "scalp_calm_first"

    # Mineral deposits need chelation. The guards (guards.py) allow it unless a
    # chelating wash was already done, or a reset was already advised. A recent
    # clarify does not block it, because a clarifying wash does not remove minerals.
    if signal.mineral_buildup and reset_blocked(signal, delivered_states) is None:
        return "reset_first"

    # If a wash has already removed surface residue and absorption still fails,
    # move to moisture/protein recovery instead of prescribing another reset.
    if (signal.clarified_recently or signal.chelated_recently) and signal.absorption_blocked:
        return "repair_first"

    # Reset signals require residue evidence. Poor moisture retention by itself
    # is not proof of buildup and should not trigger another cleanse.
    # A wash already done marks the reset complete for this session, and the
    # session loop blocks repeats on later turns. The guards hold these rules.
    if (signal.buildup_present or signal.coated_feel) and reset_blocked(signal, delivered_states) is None:
        return "reset_first"

    # Low porosity commonly slows absorption. Without evidence that a
    # clarifying/chelating wash was already tried, let the profile shape
    # the routine instead of treating this symptom as structural damage.
    if signal.absorption_blocked and not low_porosity_explains_absorption(signal, profile):
        return "repair_first"

    # Profile baseline: low elasticity nudges toward repair only when no live signal fired.
    # Yield to climate routing when humidity is the dominant stressor — elasticity is structural,
    # but climate-driven frizz is not a structural failure and needs a different pathway.
    high_humidity_context = env.humidity_level == "high" or (
        profile.humidity_response and "high" in profile.humidity_response.lower()
    )
    if profile.elasticity == "low" and not high_humidity_context:
        return "repair_first"

    return None


# Steps 2 and 2b (the routine rules, the product filters and the texture traits
# of each decision state) are in app/chat/knowledge/strategy_rules.py, because
# follow_up_routine uses them too.

# ---------------------------------------------------------------------------
# Step 3: Secondary decision states
# ---------------------------------------------------------------------------

def _resolve_secondary_state(
    intent: SessionIntent,
    signal: SessionSignal,
    env: EnvironmentalContext,
    profile: ProfileState,
    delivered_states: frozenset[str] = frozenset(),
) -> str:
    # Overwhelmed / high-friction users need simplification first
    if intent.friction_score == "high" or intent.confidence_level == "overwhelmed":
        return "simplify_and_reduce_friction"

    # Positive pattern — routine is working, reinforce consistency.
    # User is satisfied, low friction, not actively describing a problem.
    if (
        intent.emotional_state in ("hopeful", "neutral")
        and intent.friction_score == "low"
        and intent.journey_state not in ("diagnosing", "troubleshooting", "post_purchase")
        and not signal.hold_loss
    ):
        return "reinforce_current_routine"

    # Post-purchase: specific product usage questions — not a climate or repair moment
    if intent.journey_state == "post_purchase":
        return "balanced_routine_first"

    # Climate-driven frizz and definition collapse (supersedes hold_loss — humidity is root cause)
    high_humidity_profile = (
        profile.humidity_response and "high" in profile.humidity_response.lower()
    )
    if env.humidity_level == "high" or high_humidity_profile:
        # Climate education only needs to happen once per session — progress the
        # conversation forward instead of repeating the same diagnosis every turn.
        if "climate_control_first" not in delivered_states:
            return "climate_control_first"
        if "hold_and_definition_first" not in delivered_states:
            return "hold_and_definition_first"
        return "balanced_routine_first"

    # Structure and hold loss without climate as primary driver
    if signal.hold_loss:
        return "hold_and_definition_first"

    return "balanced_routine_first"


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def build_strategy_payload(
    profile: ProfileState,
    signal: SessionSignal,
    env: EnvironmentalContext,
    intent: SessionIntent,
    delivered_states: frozenset[str] = frozenset(),
) -> StrategyPayload:
    """The engine's own pick, with the routine rules and the product filters for it."""
    # Step 1 — hard overrides
    decision_state = _resolve_hard_override(signal, env, profile, delivered_states)

    # Step 3 — secondary states (only if no hard override)
    if decision_state is None:
        decision_state = _resolve_secondary_state(intent, signal, env, profile, delivered_states)

    print(f"[DecisionEngine] decision_state={decision_state}")
    return strategy_for_state(decision_state, profile, signal, env, intent)
