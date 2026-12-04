"""The guest's hair profile and environment, built from their stored onboarding answers.

The advisor chat and the quiz-to-routine generator both start from this. It
lives here, not in the web layer, so business code never imports from a route file.
"""

from typing import Dict, Set

from app.chat.models import EnvironmentalContext, ProfileState
from app.core.environment import get_water_hardness

# The profile fields that build_profile() fills with a default when the guest
# never gave them, and the saved answer that each one comes from.
_FIELDS_WITH_DEFAULTS = {
    "texture_type": "texture",
    "porosity": "moisture_behaviour",
    "density": "density",
}


def unknown_profile_fields(metadata: Dict) -> Set[str]:
    """The profile fields that hold a default, not the guest's answer (section 5.4)."""
    return {name for name, key in _FIELDS_WITH_DEFAULTS.items() if not (metadata.get(key) or "").strip()}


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
    """Hard water only, for v1 — classifying live weather into the
    low/medium/high bands EnvironmentalContext expects needs a mapping this
    pass doesn't build (see the plan's note on this). humidity_level /
    heat_stress stay None, which the decision engine already treats as
    "not a high-humidity context" rather than erroring.
    """
    location = metadata.get("location")
    if not location:
        return EnvironmentalContext()
    return EnvironmentalContext(hard_water=get_water_hardness(location) == "hard")
