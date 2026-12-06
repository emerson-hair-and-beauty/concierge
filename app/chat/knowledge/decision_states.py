"""Mrs Eve's decision states as data: one entry for each state, in one place.

Each entry holds what the tools say about the state:
- writer_notes: the internal notes that the reply writer gets. Never shown to the guest.
- cause: the cause in plain words, for the thesis question. None when the state
  names no cause; then the concierge advises without a question.
- search_terms: the words that the product search uses for the state.
- check_before: what an expert wants to know before the path. The loop model
  reads it as reference (docs/REBUILD_PLAN.md, section 6.2). It is not a gate
  in code. These are drafts: Mrs Eve approves them (decision D8).

The tools read the views at the end of this file, not the entries.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DecisionState:
    writer_notes: str
    search_terms: str
    cause: str | None = None
    check_before: str = ""


# ---------------------------------------------------------------------------
# About writer_notes (internal — never shown to the user)
#
# Written as clipped notes, NOT as prose, and deliberately so. When these were
# written as finished sentences the model quoted them verbatim into customer
# replies: the reset_first note said "buildup or a waxy coating" and 5 out of 5
# generated replies used that exact phrase. Same for "the cuticle to swell" from
# the climate note. Polished prose in a prompt is an invitation to copy it.
#
# Keep the information, withhold the phrasing. If you edit these, do not write
# a sentence you would be happy to read in a reply.
# ---------------------------------------------------------------------------

DECISION_STATES: dict[str, DecisionState] = {
    "repair_first": DecisionState(
        writer_notes=(
            "CAUSE: structural damage, or persistent moisture loss after a wash.\n"
            "NEED: protein reinforcement when the guest has colour, chemical, or heat damage, or high porosity. Without those, moisture comes first.\n"
            "AVOID: heavy styling and heat styling. Light hold only.\n"
            "PRIORITISE: repair, low manipulation."
        ),
        cause="damage: weak, broken, or overworked hair (heat, colour, tension, rough handling)",
        search_terms="protein treatment bond repair breakage prevention elasticity restoration",
        check_before="what the guest already tried, and when; colour, chemical or heat damage; the porosity; signs of breakage: snapping, short pieces, shedding",
    ),
    "reset_first": DecisionState(
        writer_notes=(
            "CAUSE: use the guest's evidence to distinguish product/sebum residue from hard-water mineral deposits. Do not call mineral deposits product buildup.\n"
            "EFFECT: absorption is blocked. Nothing applied on top of it penetrates.\n"
            "NEED: clarifying wash for product/sebum residue; chelating wash for mineral deposits. These are different jobs. Never recommend a generic clarifying shampoo for minerals.\n"
            "SEQUENCE: why absorption is blocked, then the reset, then what follows it."
        ),
        cause="buildup: product, oil, or hard water residue that sits on the hair or scalp",
        search_terms="clarifying shampoo remove product and sebum residue deep cleanse",
        check_before="what the guest already tried, and when (clarifying or chelating wash); the porosity; the density, when the guess is buildup from heavy products; the guest's own words for residue or hard-water deposits",
    ),
    "scalp_calm_first": DecisionState(
        writer_notes=(
            "CAUSE: the scalp is irritated, sensitive, or reactive. The scalp is the concern, not the hair.\n"
            "AVOID: harsh treatments, proteins, heavy protocols, strong actives, heat, frequent manipulation.\n"
            "PRIORITISE: gentle cleansing, soothing or anti-inflammatory ingredients, scalp-focused care.\n"
            "IF A CHILD IS MENTIONED: maximum gentleness, extra caution."
        ),
        cause="a sensitive scalp: the scalp reacts to products, friction, or the wash routine",
        search_terms="sensitive scalp soothing gentle cleanser anti-inflammatory fragrance free",
        check_before="when the itch or irritation starts: right after a wash, or days later; a new product; a child's scalp",
    ),
    "climate_control_first": DecisionState(
        writer_notes=(
            "CAUSE: the guest's climate is working against their results.\n"
            "  humidity: cuticle swells, curl pattern lifts apart, frizz\n"
            "  air conditioning: dehydrates with no visible frizz\n"
            "  heat: speeds evaporation\n"
            "NEED: anti-humectant and sealing strategy. Not more moisture.\n"
            "AVOID: humectant-heavy and glycerin-containing formulas in high humidity.\n"
            "PRIORITISE: glycerin-free stylers, occlusive finishers.\n"
            "SEQUENCE: the climate mechanism, then the recommendation."
        ),
        cause="climate: humidity, heat, or air conditioning works against the hair",
        search_terms="anti-humectant glycerin free humidity resistant frizz shield strong hold",
        check_before="the climate where the guest lives: humidity, air conditioning, heat; glycerin in their stylers; when the frizz starts",
    ),
    "hold_and_definition_first": DecisionState(
        writer_notes=(
            "CAUSE: structure and longevity. Moisture is not the issue.\n"
            "NEED: anti-humectant strategy, gel cast, structure-building products.\n"
            "TECHNIQUE: cast-and-scrunch, if they have not mentioned it."
        ),
        cause="hold: the styling products or method do not hold the curl",
        search_terms="strong hold curl gel definition frizz control cast method curl keeper",
        check_before="the stylers the guest uses, and how they apply them; when the curls lose shape; the climate",
    ),
    "reinforce_current_routine": DecisionState(
        writer_notes=(
            "STATUS: the routine is working. The job is validation, not change.\n"
            "DO: affirm what is producing results, and explain why it works.\n"
            "AVOID: changing anything that works. Introducing new products.\n"
            "OPTIONAL: one addition, only if genuinely additive and clearly safe."
        ),
        search_terms="curl care moisture balance maintenance scalp health",
        check_before="what the guest uses now, and which part works",
    ),
    # REVERTED to ed7cedf1db2a. A CAUSE line was added to the notes of both
    # of these and the blind A/B came back worse (2/8 against 5/8). See
    # WRITER_RESPONSE_STRUCTURES in app/core/behaviour/prompts/writer.py.
    "simplify_and_reduce_friction": DecisionState(
        writer_notes=(
            "STATE: overwhelmed or frustrated. Nothing has worked so far.\n"
            "DO: one step. One action.\n"
            "AVOID: product lists, multi-part explanations, anything that adds a decision to make."
        ),
        search_terms="lightweight leave-in simple routine easy curl care moisture",
        check_before="nothing: the guest is overwhelmed, and a question adds a decision",
    ),
    "balanced_routine_first": DecisionState(
        writer_notes=(
            "STATUS: no critical override. Build a balanced routine from the profile.\n"
            "SEQUENCE: educate, then recommend."
        ),
        cause="routine balance: the wash, moisture, and styling steps are out of balance",
        search_terms="curl care leave-in moisturiser styler hydration definition maintenance",
        check_before="the wash, moisture and styling steps the guest uses now; the curl profile values that are unknown",
    ),
}

# Rivals are the paths that the guest's answer can move the engine to. The signal
# step turns the chat into these paths. Climate and routine balance come only from
# the saved profile and the weather, so an answer in the chat cannot move the engine
# there. A question about them cannot change the advice.
RIVAL_PATHS = ("repair_first", "reset_first", "scalp_calm_first", "hold_and_definition_first")


# ---------------------------------------------------------------------------
# Views that the tools read
# ---------------------------------------------------------------------------

WRITER_NOTES = {name: state.writer_notes for name, state in DECISION_STATES.items()}

# Engine paths that name a cause, so the concierge can test them with a question.
# reinforce_current_routine and simplify_and_reduce_friction do not name a cause:
# when the engine picks one of them, the concierge gives advice without a question.
THESIS_PATHS = {name: state.cause for name, state in DECISION_STATES.items() if state.cause}

SEARCH_TERMS = {name: state.search_terms for name, state in DECISION_STATES.items()}

CHECK_BEFORE = {name: state.check_before for name, state in DECISION_STATES.items()}
