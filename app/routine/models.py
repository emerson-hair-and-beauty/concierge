from typing import List, Optional

from pydantic import BaseModel


class OrchestratorInput(BaseModel):
    """The quiz answers that the routine generator turns into a routine
    (POST /orchestrator/run-orchestrator)."""

    # Core hair profile (classifiers / guardrails)
    texture: str
    density: str
    moisture_behaviour: str         # Renamed from 'porosity' — maps to classify_porosity internally
    porosity: Optional[str] = None  # Kept for backward compatibility; overrides moisture_behaviour if provided
    scalp: Optional[str] = None     # Kept for backward compatibility; not surfaced in new onboarding
    damage: Optional[str] = None    # Kept for backward compatibility; not surfaced in new onboarding

    # New onboarding fields
    humidity_response: Optional[str] = None  # Climate-specific field (GCC context)
    hair_goals: Optional[List[str]] = None   # Primary routine objective (multi-select)
    # What the hair does now (checkboxes). Each value is a SessionSignal flag name:
    # breakage_active, buildup_present, coated_feel, absorption_blocked, hold_loss,
    # scalp_sensitivity. The decision engine reads these in place of chat signals.
    concerns: Optional[List[str]] = None

    # User identity fields (persisted to user_metadata)
    first_name: Optional[str] = None
    location: Optional[str] = None
    gender: Optional[str] = None
    email: Optional[str] = None
    hair_length: Optional[str] = None

    user_id: Optional[str] = None  # Firebase user ID
