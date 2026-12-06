"""The guest's hair profile and environment, built from their stored onboarding answers.

The advisor chat and the quiz-to-routine generator both start from this. It
lives here, not in the web layer, so business code never imports from a route file.
"""

from typing import Dict, List, Set, Tuple

from app.chat.models import EnvironmentalContext, ProfileState, SituationRecord
from app.core.behaviour.switches import DEFAULT_COUNTRY
from app.core.environment import city_from_location, get_water_hardness

# The profile fields that build_profile() fills with a default when the guest
# never gave them, and the saved answer that each one comes from.
_FIELDS_WITH_DEFAULTS = {
    "texture_type": "texture",
    "porosity": "moisture_behaviour",
    "density": "density",
}

# The values that Mrs Eve's rules know for each of these fields. A fact from the
# chat changes the profile only when its value is one of them.
PROFILE_FACT_VALUES = {
    "texture_type": {f"{n}{c}" for n in "234" for c in "ABC"},
    "porosity": {"low", "medium", "high"},
    "density": {"low", "medium", "high"},
}


def unknown_profile_fields(metadata: Dict) -> Set[str]:
    """The profile fields that hold a default, not the guest's answer (section 5.4)."""
    return {name for name, key in _FIELDS_WITH_DEFAULTS.items() if not (metadata.get(key) or "").strip()}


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
    """Best-effort ProfileState from user_metadata. Falls back to medium/
    unspecified values when onboarding data is missing, rather than failing
    the request — a chat reply with generic assumptions is better than no
    reply. `texture_modifiers.resolve_texture_modifiers` expects bare codes
    ("3C"), but onboarding stores "Type 3C" (see useOnboardingStore.js) —
    strip the prefix so the lookup actually matches.
    """
    raw_texture = (metadata.get("texture") or "").strip()
    texture_type = raw_texture.replace("Type ", "").strip() or "3B"

    porosity_raw = (metadata.get("moisture_behaviour") or "medium porosity").lower()
    porosity = "low" if "low" in porosity_raw else "high" if "high" in porosity_raw else "medium"

    density_raw = (metadata.get("density") or "medium").lower()
    density = "low" if "low" in density_raw else "high" if "high" in density_raw else "medium"

    return ProfileState(
        texture_type=texture_type,
        texture_label=raw_texture or "Unspecified",
        porosity=porosity,
        density=density,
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
    raw_location = (metadata.get("location") or "").strip()
    country = raw_location or DEFAULT_COUNTRY
    city = city_from_location(raw_location)
    hardness = get_water_hardness(country)
    hard_water = True if hardness == "hard" else (False if hardness == "soft" else None)
    return EnvironmentalContext(country=country, city=city, hard_water=hard_water)
