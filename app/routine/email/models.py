"""Pydantic models for customer routine email rendering and delivery."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_customer_email(raw: str) -> str:
    cleaned = str(raw or "").strip().lower()
    if not cleaned or len(cleaned) > 254 or not _EMAIL_RE.match(cleaned):
        raise ValueError("A valid email address is required")
    return cleaned


class RoutineEmailProduct(BaseModel):
    id: str = ""
    name: str
    brand: str = ""
    category: str = ""
    url: str = ""
    image_url: str = ""


class RoutineEmailStep(BaseModel):
    step_number: int = Field(ge=1, le=20)
    title: str
    notes: str = ""
    ingredients: str = ""
    products: List[RoutineEmailProduct] = Field(default_factory=list)


class RoutineEmailPayload(BaseModel):
    email: str
    first_name: Optional[str] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    execution_id: Optional[str] = None
    surface: Literal["quiz", "advisor_chat", "app"] = "quiz"
    focus_title: str = "Your Personalized Curl Routine"
    profile_summary: str = ""
    intro_note: str = ""
    steps: List[RoutineEmailStep] = Field(min_length=1, max_length=12)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return validate_customer_email(value)


class SendRoutineEmailRequest(BaseModel):
    """Request body for POST /api/routine/email."""
    email: str
    first_name: Optional[str] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    surface: Literal["quiz", "advisor_chat", "app"] = "app"
    routine: Optional[Dict[str, Any]] = None

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return validate_customer_email(value)
