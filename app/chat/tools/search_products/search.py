"""Product search for the advisor chat: build the query, search the catalogue,
apply the expert's first choices, rerank, and keep products that are in stock.

Step 6 of the chat (docs/REBUILD_PLAN.md, section 4.4). The search_products
tool calls one of two searches:

- fetch_candidate_products(): one search for the whole strategy. The fixed
  plan uses it, as before the rebuild.
- fetch_step_products(): one search for one routine step, in the catalogue
  categories of that step (app/chat/knowledge/routine_steps.py). The loop uses
  it, once for each step that needs a product (decision D3).

The routine generator reuses rerank_products().
"""

import asyncio
from typing import Dict, List, Optional, Set, Tuple

from app.chat.models import SIGNAL_NAMES
from app.chat.tools.search_products import stock_check
from app.chat.knowledge.decision_states import SEARCH_TERMS
from app.chat.knowledge.routine_steps import ROUTINE_STEPS, WASH_CATEGORIES
from app.core.behaviour.limits import CHAT_PRODUCTS_PER_STEP
from app.core.catalogue import query_products


# Layer 1 — Decision state core: what the hair needs right now. The words for
# each state live in app/chat/knowledge/decision_states.py (SEARCH_TERMS).

# Layer 2 — Active signal terms: what the user is experiencing
_SIGNAL_TERMS = {
    "absorption_blocked": "moisture penetration absorption barrier low porosity humectant",
    "hold_loss":          "curl definition hold longevity frizz control structure",
    "breakage_active":    "breakage repair strengthening protein fragile weak strands",
    "buildup_present":    "scalp cleanse clarify residue removal buildup sebum",
    "coated_feel":        "silicone free lightweight film remover clarify waxy coating",
    "scalp_sensitivity":  "sensitive scalp gentle soothing mild fragrance free",
    "mineral_buildup":    "chelating shampoo remove hard water mineral deposits calcium magnesium",
}

# Layer 3 — Profile modifiers: who the hair belongs to
_POROSITY_TERMS = {
    "low":    "low porosity lightweight formula humectant",
    "medium": "medium porosity balanced moisture protein",
    "high":   "high porosity occlusive sealant protein rich",
}
# Mixed porosity gets the medium rules (app/chat/tools/get_history/profile.py).
_POROSITY_TERMS["mixed"] = _POROSITY_TERMS["medium"]

# Layer 3b — Texture modifier terms: only added when a trait is "high" (low/medium
# textures don't need extra emphasis in an already-crowded query)
_MODIFIER_QUERY_TERMS = {
    "shrinkage_factor":      "shrinkage elongation stretching length retention",
    "fragility_index":       "gentle low manipulation strengthening fragile hair protection",
    "definition_difficulty": "strong definition curl clumping structure hold cast",
}

_TEXTURE_TERMS = {
    "4C": "4C tight coils shrinkage moisture retention",
    "4B": "4B dense coils definition moisture",
    "4A": "4A defined coils spiral moisture",
    "3C": "3C tight curls frizz definition",
    "3B": "3B defined curls medium hold",
    "3A": "3A loose curls lightweight bounce",
    "2C": "2C wavy frizz control light hold",
    "2B": "2B wavy lightweight",
    "2A": "2A soft waves mousse gel",
}


def build_product_query(decision_state: str, active_signals: list, filters) -> str:
    parts = []

    layer1 = SEARCH_TERMS.get(decision_state, "curl care moisturiser")
    parts.append(layer1)

    for signal in active_signals:
        term = _SIGNAL_TERMS.get(signal)
        if term:
            parts.append(term)

    porosity_term = _POROSITY_TERMS.get(filters.porosity_match or "")
    if porosity_term:
        parts.append(porosity_term)

    texture_term = _TEXTURE_TERMS.get(filters.texture_match or "")
    if texture_term:
        parts.append(texture_term)

    if filters.texture_modifiers:
        for field, term in _MODIFIER_QUERY_TERMS.items():
            if getattr(filters.texture_modifiers, field) == "high":
                parts.append(term)

    return " ".join(parts)


# Maps decision_engine.py's ProductFilters flag vocabulary onto the flags
# actually present in Pinecone metadata (see index_product_matrix.py _build_flags).
# Flags with no indexed equivalent (e.g. anti_humectant, bond_builder, chelating)
# are intentionally omitted — they have no effect until the catalogue is enriched.
_FORBIDDEN_FLAG_ALIASES = {
    "humectant_heavy": "humectant_heavy",
    "heavy_butter":    "butter_oil_heavy",
    "heavy_oil":       "butter_oil_heavy",
    "protein":         "protein",
}

_REQUIRED_FLAG_ALIASES = {
    "sulfate_free":       "sulfate_free",
    "silicone_free":      "silicone_free",
    "low_buildup_risk":   "low_buildup_risk",
    "lightweight_formula": "lightweight",
    "protein":            "protein",
}

# Acceptable indexed `hold` values for each ideal_hold_level.
_HOLD_MATCH = {
    "light":    {"none", "soft"},
    "moderate": {"soft", "medium"},
    "strong":   {"medium", "strong"},
}


def _score_product(product: dict, filters) -> int:
    metadata = product.get("metadata") or {}
    flags = set(metadata.get("flags", []))
    score = 0

    for flag in filters.forbidden_flags:
        indexed = _FORBIDDEN_FLAG_ALIASES.get(flag)
        if indexed and indexed in flags:
            score -= 2

    for flag in filters.required_flags:
        indexed = _REQUIRED_FLAG_ALIASES.get(flag)
        if indexed and indexed in flags:
            score += 1

    if filters.ideal_hold_level:
        acceptable = _HOLD_MATCH.get(filters.ideal_hold_level, set())
        if metadata.get("hold") in acceptable:
            score += 1

    return score


def rerank_products(products: list, filters, top_n: int) -> list:
    """Re-orders semantically-retrieved products so ones that violate the
    decision state's known required/forbidden flags and hold level sink to
    the bottom, without dropping below top_n results."""
    ranked = sorted(
        enumerate(products),
        key=lambda pair: (-_score_product(pair[1], filters), pair[0]),
    )
    return [product for _, product in ranked[:top_n]]


# Emerson's curl expert sets the first products for these paths. A product name alone
# does not make a product a clarifying product, so the rules use the catalogue identity:
# the Shopify variant id when the index carries it, otherwise the SKU plus a name hint.
_FIRST_CHOICE_PATHS = ("reset_first", "scalp_calm_first", "repair_first")
_FIRST_CHOICE_FILTER = {"$or": [{"category": {"$eq": "Detox"}}, {"brand": {"$eq": "As I Am"}}]}
MINERAL_FIRST_CHOICE_FILTER = {"$or": [
    {"category": {"$eq": "Detox"}},
    {"category": {"$eq": "Cleanser"}},
    {"brand": {"$eq": "As I Am"}},
]}
_REPAIR_FIRST_CHOICE_FILTER = {"$or": [
    {"category": {"$eq": "Deep Conditioner"}},
    {"category": {"$eq": "Treatment"}},
]}

# Expert first-choice products by catalogue identity, not name text.
# variant_id is authoritative once the index carries it (see index_product_matrix.py);
# until then the SKU and a name hint find the same product.
_CHELATING_PRODUCTS = [{"variant_id": "37113180094661", "sku": "KIC-CURS-237", "name_hint": "come clean"}]
_REPAIR_FIRST_PRODUCTS = [
    {"variant_id": "55424811237754", "sku": "CUB-RHW-237", "name_hint": "mask"},   # Blueberry Bliss Reparative Mask
    {"variant_id": "56775134314874", "sku": "INN-RHM-59", "name_hint": ""},        # Innersense Repair Mask
]


def _is_expert_product(product: dict, entry: dict) -> bool:
    """Match a catalogue product to an expert choice by variant id, or by SKU
    and name hint where the index predates the variant id."""
    metadata = product.get("metadata") or {}
    if str(metadata.get("variant_id") or "") == entry["variant_id"]:
        return True
    return str(metadata.get("sku") or "") == entry["sku"] and entry["name_hint"] in (metadata.get("name") or "").lower()


def mentions_scalp(messages: List[Dict[str, str]]) -> bool:
    """The guest's own words tell scalp buildup from buildup on the hair."""
    return any("scalp" in (m.get("content") or "").lower() for m in messages if m.get("role") == "user")


def first_choice_products(products: list, decision_state: str, scalp: bool, minerals: bool = False) -> list:
    """The expert's rules:
    - Buildup on the hair: a Detox product that is a shampoo or cleanser, then the other Detox products.
    - Buildup on the scalp: the As I Am Dry & Itchy Scalp Care shampoo and conditioner, then the other Detox products.
    - A sensitive scalp: the As I Am Dry & Itchy Scalp Care shampoo and conditioner only.
    """
    def name(p):
        return ((p.get("metadata") or {}).get("name") or "").lower()

    def is_detox(p):
        return (p.get("metadata") or {}).get("category") == "Detox"

    def is_wash(p):
        return "shampoo" in name(p) or "cleanser" in name(p)

    # Come Clean is the mineral/chelating choice. Do not make it the default
    # product-buildup clarifier just because it is in the Detox category.
    detox_wash = [p for p in products if is_detox(p) and is_wash(p) and "come clean" not in name(p)]
    detox_other = [p for p in products if is_detox(p) and not is_wash(p)]
    scalp_care = [
        p for p in products
        if "dry & itchy scalp care" in name(p)
        and ("shampoo" in name(p) or ("conditioner" in name(p) and "leave-in" not in name(p)))
    ]
    scalp_care.sort(key=lambda p: "shampoo" not in name(p))     # the shampoo first, then the conditioner

    if minerals:
        chosen = [p for p in products if any(_is_expert_product(p, e) for e in _CHELATING_PRODUCTS)]
    elif decision_state == "repair_first":
        chosen = []
        for entry in _REPAIR_FIRST_PRODUCTS:
            chosen += [p for p in products if _is_expert_product(p, entry)]
    elif decision_state == "scalp_calm_first":
        chosen = scalp_care
    elif scalp:
        chosen = scalp_care + detox_other
    else:
        chosen = detox_wash + detox_other

    return _one_size_each(chosen)


def _one_size_each(products: list) -> list:
    """Keep one size of each product, the first. The catalogue lists some products in two sizes."""
    unique, seen = [], set()
    for p in products:
        base = ((p.get("metadata") or {}).get("name") or "").lower().split(" (")[0]
        if base not in seen:
            seen.add(base)
            unique.append(p)
    return unique


def _active_signals(session_signal) -> list:
    """The signals of the turn that shape the search words, with the mineral fact."""
    if not session_signal:
        return []
    active = [k for k in SIGNAL_NAMES if getattr(session_signal, k, False)]
    if session_signal.mineral_buildup:
        active.append("mineral_buildup")
    return active


def _first_choice_filter(decision_state: str, minerals: bool) -> Optional[dict]:
    """The filter of the search for Mrs Eve's first choices, or None when the path has none."""
    if decision_state not in _FIRST_CHOICE_PATHS:
        return None
    if minerals:
        return MINERAL_FIRST_CHOICE_FILTER
    if decision_state == "repair_first":
        return _REPAIR_FIRST_CHOICE_FILTER
    return _FIRST_CHOICE_FILTER


def _only_chelating(products: list) -> list:
    """With mineral deposits, a wash is the chelating product (Mrs Eve: never a generic clarifier)."""
    return [p for p in products if any(_is_expert_product(p, e) for e in _CHELATING_PRODUCTS)]


def _first_then_rest(first: list, ranked: list) -> list:
    """The expert's first choices lead the list. The search fills the rest."""
    first_ids = {p.get("id") for p in first}
    return first + [p for p in ranked if p.get("id") not in first_ids]


def _prefer_new(ranked: list, shown_product_ids: Optional[set], enough: int) -> list:
    """Products that the guest did not see yet, when there are enough of them; else all."""
    if not shown_product_ids:
        return ranked
    fresh = [p for p in ranked if p.get("id") not in shown_product_ids]
    return fresh if len(fresh) >= enough else ranked


async def fetch_candidate_products(payload, session_signal=None, shown_product_ids: set = None, messages: list = None) -> list:
    """One search for the whole strategy: up to 5 products in stock. The fixed plan uses it."""
    filters = payload.product_filters
    decision_state = payload.decision_state or "balanced_routine_first"
    minerals = bool(session_signal and session_signal.mineral_buildup)

    query = build_product_query(decision_state, _active_signals(session_signal), filters)
    choice_filter = _first_choice_filter(decision_state, minerals)
    if choice_filter:
        result, first = await asyncio.gather(
            query_products(query, top_k=15),
            query_products(query, top_k=30, filter=choice_filter),
        )
        first = first_choice_products(first.get("products", []), decision_state, mentions_scalp(messages or []),
                                      minerals=minerals)
    else:
        result, first = await query_products(query, top_k=15), []
    ranked = rerank_products(result.get("products", []), filters, top_n=15)
    if minerals:
        ranked = _only_chelating(ranked)
    pool = _prefer_new(_first_then_rest(first, ranked), shown_product_ids, enough=3)

    # Check more than 5, so a sold-out product has a replacement.
    return (await stock_check.in_stock(pool[:10]))[:5]


async def fetch_step_products(
    payload,
    step: str,
    need: str = "",
    session_signal=None,
    shown_product_ids: set = None,
    messages: list = None,
) -> Tuple[list, Set[str]]:
    """One search for one routine step: up to CHAT_PRODUCTS_PER_STEP products in stock.

    It searches only the catalogue categories of the step. Mrs Eve's first
    choices for the step come first. `need` is the loop model's short
    description of what the guest needs from the step. Returns the products,
    and the ids of the first choices among them.
    """
    routine_step = ROUTINE_STEPS[step]
    if not routine_step.categories:
        return [], set()
    filters = payload.product_filters
    decision_state = payload.decision_state or "balanced_routine_first"
    minerals = bool(session_signal and session_signal.mineral_buildup)
    step_filter = {"category": {"$in": list(routine_step.categories)}}

    words = build_product_query(decision_state, _active_signals(session_signal), filters)
    query = " ".join(part for part in (routine_step.title, need.strip(), words) if part)
    choice_filter = _first_choice_filter(decision_state, minerals)
    if choice_filter:
        result, first = await asyncio.gather(
            query_products(query, top_k=15, filter=step_filter),
            query_products(query, top_k=30, filter={"$and": [choice_filter, step_filter]}),
        )
        first = first_choice_products(first.get("products", []), decision_state, mentions_scalp(messages or []),
                                      minerals=minerals)
    else:
        result, first = await query_products(query, top_k=15, filter=step_filter), []
    ranked = rerank_products(result.get("products", []), filters, top_n=15)
    if minerals and WASH_CATEGORIES & set(routine_step.categories):
        ranked = _only_chelating(ranked)
    ranked = _one_size_each(_first_then_rest(first, ranked))
    pool = _prefer_new(ranked, shown_product_ids, enough=CHAT_PRODUCTS_PER_STEP)

    # Check more than the limit, so a sold-out product has a replacement.
    products = (await stock_check.in_stock(pool[:CHAT_PRODUCTS_PER_STEP * 3]))[:CHAT_PRODUCTS_PER_STEP]
    first_ids = {p.get("id") for p in first}
    return products, {p.get("id") for p in products if p.get("id") in first_ids}
