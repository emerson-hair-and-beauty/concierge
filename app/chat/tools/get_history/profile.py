"""The guest's hair profile and environment, built from their stored onboarding answers.

The advisor chat and the quiz-to-routine generator both start from this. It
lives here, not in the web layer, so business code never imports from a route file.
"""

import re
from typing import Callable, Dict, List, Optional, Set, Tuple

from app.chat.models import EnvironmentalContext, ProfileState, SituationRecord
from app.core.behaviour.switches import DEFAULT_COUNTRY
from app.core.environment import get_water_hardness

# The values that Mrs Eve's rules know for each of these fields. A fact from the
# chat changes the profile only when its value is one of them. The rules check
# only "low" and "high" porosity, so "mixed" gets the medium rules, and the
# models still see the word "mixed" (owner, 8 December 2026).
PROFILE_FACT_VALUES = {
    "texture_type": {f"{n}{c}" for n in "234" for c in "ABC"},
    "porosity": {"low", "medium", "high", "mixed"},
    "density": {"low", "medium", "high"},
}

# The curl patterns of the website's profile builder, by value and by label, and
# the curl type that the rules use for each. A pattern covers a range, so the
# code takes one type for each. The owner chose the types without Mrs Eve, to
# go live in time (8 December 2026). Change them here when she answers.
CURL_PATTERN_CODES = {
    "wavy": "2B", "soft waves": "2B",
    "loose_curls": "3A", "loose curls": "3A",
    "spring_curls": "3C", "spring curls": "3C",
    "tight_coils": "4B", "tight coils": "4B",
}

# A curl type in the guest's words, for example "3c" or "Type 4A".
_CURL_TYPE = re.compile(r"\b([234][abc])\b", re.IGNORECASE)


def curl_type_code(text: Optional[str]) -> Optional[str]:
    """The curl type, from 2A to 4C, of a saved answer. None when the answer names none."""
    answer = (text or "").strip()
    typed = _CURL_TYPE.search(answer)
    return CURL_PATTERN_CODES.get(answer.lower()) or (typed.group(1).upper() if typed else None)


def porosity_value(text: Optional[str]) -> Optional[str]:
    """The porosity of a saved answer, for example "Mixed Porosity". None when the answer names none."""
    answer = (text or "").lower()
    words = (("mixed", "mixed"), ("low", "low"), ("high", "high"),
             ("medium", "medium"), ("balanced", "medium"), ("normal", "medium"))
    for word, value in words:
        if word in answer:
            return value
    return None


def _density_value(text: Optional[str]) -> Optional[str]:
    answer = (text or "").strip().lower()
    if not answer:
        return None
    return "low" if "low" in answer else "high" if "high" in answer else "medium"


# The profile fields that build_profile() fills with a default when the saved
# answer gives no value, the saved answer, and the code that reads it.
_FIELDS_WITH_DEFAULTS: Dict[str, Tuple[str, Callable[[Optional[str]], Optional[str]]]] = {
    "texture_type": ("texture", curl_type_code),
    "porosity": ("moisture_behaviour", porosity_value),
    "density": ("density", _density_value),
}


def unknown_profile_fields(metadata: Dict) -> Set[str]:
    """The profile fields that hold a default, not the guest's answer (section 5.4)."""
    return {name for name, (key, read) in _FIELDS_WITH_DEFAULTS.items() if read(metadata.get(key)) is None}


def apply_reported_facts(
    profile: ProfileState, unknown: Set[str], records: List[SituationRecord],
) -> Tuple[ProfileState, Set[str]]:
    """The profile with the values that the guest gave in a chat, and the fields still unknown.

    A value from the chat wins over the quiz answer (docs/REBUILD_PLAN.md,
    section 5.1). The saved quiz answers do not change. `records` are oldest
    first, so the newest fact for a field wins.
    """
    updates = {}
    for record in records:
        if record.category != "user_reported_fact" or record.field not in PROFILE_FACT_VALUES:
            continue
        value = str(record.value).strip()
        value = value.upper() if record.field == "texture_type" else value.lower()
        if value in PROFILE_FACT_VALUES[record.field]:
            updates[record.field] = value
    if "texture_type" in updates:
        updates["texture_label"] = f"Type {updates['texture_type']}"
    return profile.model_copy(update=updates), set(unknown) - set(updates)


def build_profile(metadata: Dict) -> ProfileState:
    """The ProfileState of the saved answers in user_metadata.

    A value that the answers do not give falls back to a default (3B, medium,
    medium), because a reply with general advice is better than no reply.
    unknown_profile_fields() names these fields. The rules need a curl type
    ("3C"), but the website saves a label, for example "Spring curls" or
    "Type 3C", so curl_type_code() reads it. texture_label keeps the label.
    """
    raw_texture = (metadata.get("texture") or "").strip()
    return ProfileState(
        texture_type=curl_type_code(raw_texture) or "3B",
        texture_label=raw_texture or "Unspecified",
        porosity=porosity_value(metadata.get("moisture_behaviour")) or "medium",
        density=_density_value(metadata.get("density")) or "medium",
        humidity_response=metadata.get("humidity_response"),
        hair_goals=metadata.get("hair_goals") or [],
        scalp_state=metadata.get("scalp"),
        chemical_treatment=metadata.get("damage"),
    )


def build_environment_context(metadata: Dict) -> EnvironmentalContext:
    """Where the guest lives, and the water there, from data, not from a prompt.

    A guest with no saved location gets DEFAULT_COUNTRY (app/core/behaviour/switches.py).
    When Emerson serves more countries, the guest's own saved location decides.
    Water hardness that the code cannot work out stays unknown, so the model
    sees no made-up fact.
    """
    country = (metadata.get("location") or "").strip() or DEFAULT_COUNTRY
    hardness = get_water_hardness(country, has_filtration=has_water_filter(metadata.get("has_filtration")))
    hard_water = True if hardness == "hard" else (False if hardness == "soft" else None)
    return EnvironmentalContext(country=country, hard_water=hard_water)


def has_water_filter(answer: Optional[str]) -> bool:
    """True when the guest has a water filter, so they do not wash in hard water.

    The profile builder saves "Yes, I have filtration" or "No filtration"
    (8 December 2026).
    """
    return (answer or "").strip().lower().startswith("yes")
