"""The curl profile fields and their allowed option values, matching the website's profile builder.

Keep this list in sync with `concierge-web-demo`:
- `web/src/constants/onboardingData.js`
- `web/src/utils/porosityScoring.js`
- `web/src/utils/advisorProfile.js`
- `web/src/app/actions/advisorProfile.js`

`update_curl_profile` validates every update against these options so a model
cannot write an invented value into `user_metadata`.
"""
from typing import Any, Dict, List, Optional, Tuple, Union

UAE_COUNTRY = "United Arab Emirates"
NO_ROUTINE_LABEL = "I don't have a set routine yet"
MAX_PRODUCTS_TEXT = 500

# Single-choice fields in user_metadata: (canonical saved options, lowercase aliases).
SINGLE_CHOICE_OPTIONS: Dict[str, Tuple[Tuple[str, ...], Dict[str, str]]] = {
    "texture": (
        ("Soft waves", "Loose curls", "Spring curls", "Tight coils"),
        {
            "wavy": "Soft waves",
            "soft_waves": "Soft waves",
            "loose_curls": "Loose curls",
            "spring_curls": "Spring curls",
            "tight_coils": "Tight coils",
        },
    ),
    "density": (
        ("Low Density", "Medium Density", "High Density"),
        {
            "low": "Low Density",
            "low_density": "Low Density",
            "medium": "Medium Density",
            "medium_density": "Medium Density",
            "high": "High Density",
            "high_density": "High Density",
        },
    ),
    "hair_length": (
        ("short", "medium", "long", "very_long"),
        {"very long": "very_long"},
    ),
    "moisture_behaviour": (
        ("Low Porosity", "Medium Porosity", "High Porosity", "Mixed Porosity"),
        {
            "low": "Low Porosity",
            "low_porosity": "Low Porosity",
            "medium": "Medium Porosity",
            "medium_porosity": "Medium Porosity",
            "balanced": "Medium Porosity",
            "normal": "Medium Porosity",
            "high": "High Porosity",
            "high_porosity": "High Porosity",
            "mixed": "Mixed Porosity",
            "mixed_porosity": "Mixed Porosity",
        },
    ),
    "humidity_response": (
        ("Frizz / Expansion", "Limp / Weighted", "No Effect"),
        {
            "frizz": "Frizz / Expansion",
            "expansion": "Frizz / Expansion",
            "limp": "Limp / Weighted",
            "weighted": "Limp / Weighted",
            "no_effect": "No Effect",
            "none": "No Effect",
        },
    ),
    "scalp": (
        ("Oily", "Dry", "Balanced", "Sensitive"),
        {"normal": "Balanced"},
    ),
    "damage": (
        ("Chemically Treated", "Not Chemically Treated"),
        {
            "yes": "Chemically Treated",
            "treated": "Chemically Treated",
            "chemically_treated": "Chemically Treated",
            "no": "Not Chemically Treated",
            "none": "Not Chemically Treated",
            "not_chemically_treated": "Not Chemically Treated",
        },
    ),
    "in_ac": (
        ("Yes, most of the day", "Not really"),
        {"yes": "Yes, most of the day", "no": "Not really"},
    ),
    "has_filtration": (
        ("Yes, I have filtration", "No filtration"),
        {"yes": "Yes, I have filtration", "no": "No filtration"},
    ),
    "emirate": (
        ("Abu Dhabi", "Dubai", "Sharjah", "Ajman", "Umm Al Quwain", "Ras Al Khaimah", "Fujairah"),
        {},
    ),
    "location": (
        (
            "United Arab Emirates", "Saudi Arabia", "Qatar", "Kuwait", "Bahrain", "Oman",
            "Jordan", "Egypt", "Lebanon", "Iraq", "Yemen", "Libya", "Morocco", "Tunisia",
            "Algeria", "Sudan", "Other",
        ),
        {"uae": "United Arab Emirates"},
    ),
    "main_concern": (
        (
            "Frizz & humidity",
            "Dryness & moisture",
            "Curl definition & hold",
            "Flat / weighed-down curls",
            "Scalp care or buildup",
        ),
        {
            "frizz": "Frizz & humidity",
            "dryness": "Dryness & moisture",
            "definition": "Curl definition & hold",
            "weighed_down": "Flat / weighed-down curls",
            "scalp_buildup": "Scalp care or buildup",
        },
    ),
}

HAIR_GOAL_OPTIONS: Tuple[str, ...] = (
    "definition",
    "elongation",
    "moisture",
    "growth",
    "volume",
    "frizz_control",
    "scalp_health",
)

_HAIR_GOAL_ALIASES: Dict[str, str] = {
    "long-lasting definition": "definition",
    "moisture retention": "moisture",
    "hair growth & length retention": "growth",
    "hair growth": "growth",
    "frizz control": "frizz_control",
    "scalp health": "scalp_health",
}

PROFILE_UPDATE_FIELDS: Tuple[str, ...] = (
    *SINGLE_CHOICE_OPTIONS.keys(),
    "hair_goals",
    "current_products",
)


def _normalize_goals(raw_value: Union[str, List[str]]) -> Tuple[Optional[List[str]], Optional[str]]:
    items = [p for p in raw_value.split(",")] if isinstance(raw_value, str) else list(raw_value)
    known = {code.lower(): code for code in HAIR_GOAL_OPTIONS}
    known.update(_HAIR_GOAL_ALIASES)

    resolved: List[str] = []
    invalid: List[str] = []
    for item in items:
        key = str(item or "").strip().lower()
        if not key:
            continue
        code = known.get(key)
        if not code:
            invalid.append(str(item).strip())
        elif code not in resolved:
            resolved.append(code)

    if invalid or not resolved:
        allowed = ", ".join(HAIR_GOAL_OPTIONS)
        return None, f"Invalid hair_goals {raw_value!r}. Choose one or more of: {allowed}."
    return resolved, None


def normalize_profile_value(
    field: str, raw_value: Union[str, List[str]],
) -> Tuple[Optional[Union[str, List[str]]], Optional[str]]:
    """Return `(canonical_value, None)` when valid, or `(None, error_message)` when invalid."""
    if field == "hair_goals":
        return _normalize_goals(raw_value)

    if isinstance(raw_value, list):
        return None, f"{field} takes a single text value, not a list."

    text = (raw_value or "").strip()
    if field == "current_products":
        if not text:
            return None, "current_products cannot be empty."
        if len(text) > MAX_PRODUCTS_TEXT:
            return None, f"current_products must be at most {MAX_PRODUCTS_TEXT} characters."
        if text.lower() in {"none", "nothing", "no routine", "not given"}:
            return NO_ROUTINE_LABEL, None
        return text, None

    entry = SINGLE_CHOICE_OPTIONS.get(field)
    if not entry:
        return None, f"Unknown profile field {field!r}. Editable fields: {', '.join(PROFILE_UPDATE_FIELDS)}."

    options, aliases = entry
    lookup = {opt.lower(): opt for opt in options}
    lookup.update(aliases)
    canonical = lookup.get(text.lower())
    if canonical is None:
        return None, f"Invalid value {raw_value!r} for {field}. Choose one of: {', '.join(options)}."
    return canonical, None


def metadata_patch_for_updates(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Turn validated `(field -> canonical_value)` updates into a `user_metadata` patch."""
    patch = dict(updates)
    if "emirate" in patch and "location" not in patch:
        patch["location"] = UAE_COUNTRY
    return patch
