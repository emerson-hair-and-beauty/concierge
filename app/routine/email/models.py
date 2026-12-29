"""Pydantic models for customer routine email rendering and delivery."""
from __future__ import annotations

import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_WEB_ADDRESS_RE = re.compile(r"://|\w\.\w{2,}")
_FIRST_NAME_MAX_CHARS = 40


def validate_customer_email(raw: str) -> str:
    cleaned = str(raw or "").strip().lower()
    if not cleaned or len(cleaned) > 254 or not _EMAIL_RE.match(cleaned):
        raise ValueError("A valid email address is required")
    return cleaned


def clean_first_name(raw: Optional[str]) -> Optional[str]:
    """Shorten the name, and drop one that holds a web address.

    Anyone can type a name in the quiz, and the email shows it under our brand.
    """
    name = " ".join(str(raw or "").split())
    if not name or _WEB_ADDRESS_RE.search(name):
        return None
    return name[:_FIRST_NAME_MAX_CHARS].strip()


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

    @field_validator("first_name")
    @classmethod
    def _clean_first_name(cls, value: Optional[str]) -> Optional[str]:
        return clean_first_name(value)


class CheckInEmailPayload(BaseModel):
    email: str
    user_id: str
    first_name: Optional[str] = None
    recap: str
    question: str
    chat_url: str = ""

    @field_validator("first_name")
    @classmethod
    def _clean_first_name(cls, value: Optional[str]) -> Optional[str]:
        return clean_first_name(value)


class SendRoutineEmailRequest(BaseModel):
    """Request body for POST /api/routine/email.

    It has no field for the text of the email. The endpoint needs no login, so
    it sends only what the app saved for the user.
    """
    email: str
    user_id: str = Field(min_length=1)
    kind: Literal["routine", "check_in"] = "routine"
    session_id: Optional[str] = None
    surface: Literal["quiz", "advisor_chat", "app"] = "app"

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return validate_customer_email(value)
