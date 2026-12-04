from datetime import datetime
from typing import List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class VitalsPayload(BaseModel):
    """The 4 core hair health metrics (1-10 scale)"""
    moisture: Optional[int] = Field(None, ge=1, le=10)
    definition: Optional[int] = Field(None, ge=1, le=10)
    scalp: Optional[int] = Field(None, ge=1, le=10)
    breakage: Optional[int] = Field(None, ge=1, le=10)


class HairEvent(BaseModel):
    """One saved diagnostic event: the vitals score and the summary of a chat."""
    id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str
    session_id: str

    # Structured data
    wash_day_number: Optional[int] = Field(None, description="Day number in wash cycle")
    day_in_cycle: Optional[int] = Field(None, description="Current day in hair cycle")
    vitals_payload: VitalsPayload = Field(default_factory=VitalsPayload)

    # Unstructured data
    conversation_summary: str = Field(..., description="Dense diagnostic summary of the chat")
    keywords: List[str] = Field(default_factory=list, description="Extracted technical hair terms")

    # Categorization (for Librarian LTM)
    primary_label: Optional[str] = Field(None, description="Event category (e.g., MOISTURE, SCALP, DEFINITION, BREAKAGE)")

    # Metadata
    created_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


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
