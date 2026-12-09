"""Mrs Eve's routine constraints, product filters, and texture traits for each decision state.

Shared domain knowledge (`app/chat/knowledge/`), so both `build_strategy` (for a
new diagnosis) and `follow_up_routine` (for explaining or simplifying an
already-recommended routine) compute the exact same rules without importing
another tool.
"""
from app.chat.models import (
    EnvironmentalContext,
    JTEInput,
    ProductFilters,
    ProfileState,
    RoutineConstraints,
    SessionIntent,
    SessionSignal,
    StrategyPayload,
    TextureModifiers,
)

# Decision states where a structural/clinical concern already dictates the routine —
# texture-driven styling emphasis (cast, elongation) should not compete with that.
STRUCTURAL_PRIORITY_STATES = {"repair_first", "reset_first", "scalp_calm_first"}

# Behaviour traits per texture_type — grounded in the curl-pattern behaviour mapping
# (2A/2B: low structure, easily weighed down ... 4C: fragile, max shrinkage).
# These are intentionally coarse (low/medium/high) to match every other profile
# dimension in this codebase (porosity, density, elasticity) rather than inventing
# a numeric scale nothing else uses.
_TEXTURE_MODIFIER_TABLE: dict[str, TextureModifiers] = {
    "2A":   TextureModifiers(shrinkage_factor="low",    fragility_index="low",    definition_difficulty="low", label= "Soft Waves"),    
    "2B":   TextureModifiers(shrinkage_factor="low",    fragility_index="low",    definition_difficulty="low", label= "Defined Waves"),    
    "2C":   TextureModifiers(shrinkage_factor="low",    fragility_index="low",    definition_difficulty="medium", label= "Defined Waves"),    
    "3A":   TextureModifiers(shrinkage_factor="low",    fragility_index="low",    definition_difficulty="medium", label= "Loose Curls"),
    "3B":   TextureModifiers(shrinkage_factor="medium",  fragility_index="medium", definition_difficulty="medium", label= "Defined Curls"),
    "3C":   TextureModifiers(shrinkage_factor="medium",  fragility_index="medium", definition_difficulty="high", label= "Tight Curls"),
    "4A":   TextureModifiers(shrinkage_factor="medium",  fragility_index="medium", definition_difficulty="medium", label= "Loose Coils"),
    "4B":   TextureModifiers(shrinkage_factor="high",    fragility_index="high",   definition_difficulty="high", label= "Dense Coils"),
    "4C":   TextureModifiers(shrinkage_factor="high",    fragility_index="high",   definition_difficulty="high", label= "Tight Coils"),
}

_DEFAULT_MODIFIERS = TextureModifiers(
    shrinkage_factor="medium", fragility_index="medium", definition_difficulty="medium", label="Unspecified"
)


def resolve_texture_modifiers(texture_type: str) -> TextureModifiers:
    return _TEXTURE_MODIFIER_TABLE.get(texture_type, _DEFAULT_MODIFIERS)


# Repair rules follow the expert's fix plan. Protein is not a default: it is
# required only when the hair has colour, chemical, or heat damage, or high
# porosity. Otherwise moisture comes first.
def _repair_needs_protein(profile: ProfileState) -> bool:
    return bool(profile.chemical_treatment) or profile.porosity == "high"


# Heavy butters sit on fine or low-density hair. Thick hair can carry them.
def _repair_forbids_heavy_butter(profile: ProfileState) -> bool:
    return profile.density == "low" or profile.strand_thickness == "fine"


# Base bans for repair. heavy_butter joins them for fine or low-density hair.
_REPAIR_FORBIDDEN_FLAGS = ["silicone", "mineral_oil"]

_RESET_FORBIDDEN_FLAGS = ["silicone", "heavy_butter", "wax"]

_REPAIR_MANDATORY_STEPS = ["gentle_cleanse", "protein_treatment", "moisture_seal"]
# Heat styling stays banned in repair. Heat for deep conditioning stays allowed.
# Stretching is not banned: a high-shrinkage texture may keep its stretching styles.
_REPAIR_FORBIDDEN_STEPS = ["heavy_styling", "heat_style", "manipulation_heavy"]

_RESET_MANDATORY_STEPS = ["clarify", "condition", "light_styler"]
_RESET_FORBIDDEN_STEPS = ["heavy_treatment", "oil_pre_poo"]


# ---------------------------------------------------------------------------
# Step 2: Conflict resolution — porosity → texture/density → climate
# ---------------------------------------------------------------------------

def _resolve_routine_constraints(
    decision_state: str | None,
    profile: ProfileState,
    signal: SessionSignal | None = None,
) -> RoutineConstraints:
    if decision_state == "repair_first":
        mandatory = list(_REPAIR_MANDATORY_STEPS)
        if not _repair_needs_protein(profile):
            mandatory.remove("protein_treatment")
        return RoutineConstraints(
            step_count_target=4,
            mandatory_steps=mandatory,
            forbidden_steps=_REPAIR_FORBIDDEN_STEPS,
        )
    if decision_state == "reset_first":
        mineral_reset = bool(signal and signal.mineral_buildup)
        return RoutineConstraints(
            step_count_target=4,
            mandatory_steps=["chelate", "condition", "light_styler"] if mineral_reset else _RESET_MANDATORY_STEPS,
            forbidden_steps=_RESET_FORBIDDEN_STEPS,
        )
    if decision_state == "scalp_calm_first":
        return RoutineConstraints(
            step_count_target=4,
            mandatory_steps=["gentle_cleanse", "scalp_treatment", "light_condition"],
            forbidden_steps=["protein_mask", "heavy_treatment", "heat_style", "manipulation_heavy"],
        )
    if decision_state == "climate_control_first":
        return RoutineConstraints(
            step_count_target=5,
            mandatory_steps=["cleanse", "condition", "anti_humectant_styler", "sealant"],
            forbidden_steps=["humectant_heavy_styler"],
        )
    if decision_state == "hold_and_definition_first":
        return RoutineConstraints(
            step_count_target=5,
            mandatory_steps=["cleanse", "condition", "gel_or_cast", "seal"],
            forbidden_steps=["heavy_butter", "heavy_oil_pre_poo"],
        )
    if decision_state == "reinforce_current_routine":
        return RoutineConstraints(
            step_count_target=4,
            mandatory_steps=["maintain_current_steps"],
            forbidden_steps=[],
        )

    # Standard flow — constraints shaped by profile
    mandatory = ["cleanse", "condition", "moisturise", "style"]
    forbidden = []

    if profile.porosity == "low":
        mandatory.append("steam_or_heat_treatment")
        forbidden.append("heavy_oil_pre_poo")
    if profile.porosity == "high":
        mandatory.append("protein_treatment")

    step_count = 5
    if profile.density == "low":
        step_count = 4
        forbidden.append("heavy_treatment")

    return RoutineConstraints(
        step_count_target=step_count,
        mandatory_steps=mandatory,
        forbidden_steps=forbidden,
    )


def _resolve_product_filters(
    decision_state: str | None,
    profile: ProfileState,
    env: EnvironmentalContext,
    signal: SessionSignal | None = None,
) -> ProductFilters:
    if decision_state == "repair_first":
        required = ["protein"] if _repair_needs_protein(profile) else []
        forbidden = list(_REPAIR_FORBIDDEN_FLAGS)
        if _repair_forbids_heavy_butter(profile):
            forbidden.append("heavy_butter")
        return ProductFilters(
            required_flags=required,
            forbidden_flags=forbidden,
            ideal_hold_level="light",       # repair holds lightly; never empty
            porosity_match=profile.porosity,
            texture_match=profile.texture_type,
        )
    if decision_state == "reset_first":
        return ProductFilters(
            required_flags=["chelating"] if signal and signal.mineral_buildup else ["low_buildup_risk"],
            forbidden_flags=_RESET_FORBIDDEN_FLAGS,
            porosity_match=profile.porosity,
            texture_match=profile.texture_type,
        )
    if decision_state == "scalp_calm_first":
        return ProductFilters(
            required_flags=["sulfate_free", "silicone_free"],
            forbidden_flags=["protein", "heavy_butter", "heavy_oil"],
            porosity_match=profile.porosity,
            texture_match=profile.texture_type,
        )
    if decision_state == "climate_control_first":
        return ProductFilters(
            required_flags=["anti_humectant", "humidity_shield"],
            forbidden_flags=["humectant_heavy"],
            ideal_hold_level="strong",
            porosity_match=profile.porosity,
            texture_match=profile.texture_type,
        )
    if decision_state == "hold_and_definition_first":
        return ProductFilters(
            required_flags=["anti_humectant"],
            forbidden_flags=["humectant_heavy", "heavy_butter"],
            ideal_hold_level="strong",
            porosity_match=profile.porosity,
            texture_match=profile.texture_type,
        )

    # Standard flow — filters built from profile, then climate, then texture/density
    required: list[str] = list(profile.routine_flags)
    forbidden: list[str] = []
    hold_level = "moderate"

    # Porosity check — sets product weight caps
    if profile.porosity == "low":
        forbidden += ["heavy_butter", "heavy_oil", "silicone"]
        required.append("lightweight_formula")
    elif profile.porosity == "high":
        required += ["occlusive", "protein"]

    # Climate check — humectant limits
    if env.humidity_level == "high" or (
        profile.humidity_response and "high" in profile.humidity_response.lower()
    ):
        forbidden.append("humectant_heavy")
        required += ["anti_humectant", "humidity_shield"]

    # Density check — hold level target. Texture-driven adjustment (definition_difficulty)
    # is applied uniformly across all decision states by _apply_texture_modifiers_to_filters,
    # not just this standard-flow branch.
    if profile.density == "high":
        hold_level = "strong"
    elif profile.density == "low":
        hold_level = "light"

    return ProductFilters(
        required_flags=required,
        forbidden_flags=forbidden,
        ideal_hold_level=hold_level,
        porosity_match=profile.porosity,
        texture_match=profile.texture_type,
    )


# ---------------------------------------------------------------------------
# Step 2b: Texture modifiers — apply parametric traits without a rule per texture
# ---------------------------------------------------------------------------

def _apply_texture_modifiers_to_routine(
    decision_state: str | None,
    constraints: RoutineConstraints,
    mods: TextureModifiers,
) -> RoutineConstraints:
    mandatory = list(constraints.mandatory_steps)
    forbidden = list(constraints.forbidden_steps)

    # Fragile texture: protect against heavy manipulation regardless of decision state.
    if mods.fragility_index == "high" and "manipulation_heavy" not in forbidden:
        forbidden.append("manipulation_heavy")

    # A high-shrinkage texture keeps its stretching styles, also in repair.
    if mods.shrinkage_factor == "high" and "stretch_or_elongate" not in mandatory:
        mandatory.append("stretch_or_elongate")

    # Styling emphasis only when a structural/clinical concern isn't already
    # dictating steps.
    if (
        decision_state not in STRUCTURAL_PRIORITY_STATES
        and mods.definition_difficulty == "high"
        and "gel_or_cast" not in mandatory
    ):
        mandatory.append("gel_or_cast")

    return constraints.model_copy(update={"mandatory_steps": mandatory, "forbidden_steps": forbidden})


def _apply_texture_modifiers_to_filters(
    decision_state: str | None,
    filters: ProductFilters,
    mods: TextureModifiers,
) -> ProductFilters:
    required = list(filters.required_flags)
    hold_level = filters.ideal_hold_level

    # Fragile texture: bias toward protein/strengthening products, unless the decision
    # state has explicitly forbidden protein (e.g. scalp_calm_first).
    if (
        mods.fragility_index == "high"
        and "protein" not in filters.forbidden_flags
        and "protein" not in required
    ):
        required.append("protein")

    # Hard-to-define texture: bump hold level, unless a structural concern already owns
    # the hold decision (repair/reset/scalp-calm leave hold unset on purpose).
    if (
        mods.definition_difficulty == "high"
        and decision_state not in STRUCTURAL_PRIORITY_STATES
        and hold_level != "strong"
    ):
        hold_level = "strong"

    return filters.model_copy(update={
        "required_flags": required,
        "ideal_hold_level": hold_level,
        "texture_modifiers": mods,
    })


def strategy_for_state(
    decision_state: str,
    profile: ProfileState,
    signal: SessionSignal,
    env: EnvironmentalContext,
    intent: SessionIntent,
) -> StrategyPayload:
    """Mrs Eve's routine rules and product filters for one decision state.

    The engine's own pick uses it, and so does the loop, after the guards pass
    the model's guess (docs/REBUILD_PLAN.md, section 6.3). follow_up_routine
    uses it for a routine that the concierge already advised.
    """
    # Step 2 — conflict resolution produces constraints and filters
    routine_constraints = _resolve_routine_constraints(decision_state, profile, signal)
    product_filters = _resolve_product_filters(decision_state, profile, env, signal)

    # Step 2b — texture modifiers tune the result in place, without a rule per texture
    texture_mods = resolve_texture_modifiers(profile.texture_type)
    routine_constraints = _apply_texture_modifiers_to_routine(decision_state, routine_constraints, texture_mods)
    product_filters = _apply_texture_modifiers_to_filters(decision_state, product_filters, texture_mods)

    jte_input = JTEInput(
        journey_state=intent.journey_state,
        intent_clarity=intent.intent_clarity,
        confidence_level=intent.confidence_level,
        friction_score=intent.friction_score,
        emotional_state=intent.emotional_state,
    )

    return StrategyPayload(
        decision_state=decision_state,
        routine_constraints=routine_constraints,
        product_filters=product_filters,
        jte_input=jte_input,
    )
