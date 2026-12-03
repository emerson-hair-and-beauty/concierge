"""Request and response bodies of the web routes.

The models that business code also uses live with that code:
OrchestratorInput in app/routine/models.py, and HairEvent and VitalsPayload in
app/hair_events/models.py.
"""

from pydantic import BaseModel, Field
from typing import List, Optional

# ============================================
# Hair event routes (app/api/events.py)
# ============================================

class SaveEventRequest(BaseModel):
    """Input schema for POST /api/event"""
    user_id: str
    session_id: str
    target_vital: str  # moisture|definition|scalp|breakage
    vital_value: int = Field(..., ge=1, le=10)
    conversation_summary: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    wash_day_number: Optional[int] = None
    day_in_cycle: Optional[int] = None

class WashEventRequest(BaseModel):
    """Input schema for POST /api/user/wash"""
    user_id: str

class LocationUpdateRequest(BaseModel):
    """Input schema for POST /api/user/location"""
    user_id: str
    location: str

# ============================================
# Recommendations Models
# ============================================

class Recommendation(BaseModel):
    """A single routine recommendation"""
    id: Optional[str] = Field(None, description="UUID of the recommendation")
    user_id: str
    title: str = Field(..., description="Short title, e.g. 'Try a hydrating mask'")
    message: str = Field(..., description="The recommendation message")
    reasoning: Optional[str] = Field(None, description="Why this recommendation (e.g. 'Your moisture has been declining')")
    routine_step_ref: Optional[str] = Field(None, description="Which routine step this affects (optional)")
    recommendation_type: str = Field(..., description="Type: environmental | signal | habit")
    status: str = Field(default="pending", description="pending | accepted | dismissed")
    created_at: Optional[str] = Field(None, description="ISO timestamp")
    decided_at: Optional[str] = Field(None, description="ISO timestamp when user made decision")

class RecommendationsRequest(BaseModel):
    """Input schema for POST /api/recommendations/{user_id}"""
    user_id: str

class RecommendationsResponse(BaseModel):
    """Output schema for GET /api/recommendations/{user_id}"""
    status: str
    recommendations: List[Recommendation] = Field(default_factory=list)
    message: Optional[str] = None

class RecommendationDecisionRequest(BaseModel):
    """Input schema for PATCH /api/recommendations/{recommendation_id}"""
    status: str = Field(..., description="accepted | dismissed")

class PushSubscriptionRequest(BaseModel):
    """Input schema for POST /api/push/subscribe"""
    user_id: str
    endpoint: str
    p256dh: str
    auth: str

