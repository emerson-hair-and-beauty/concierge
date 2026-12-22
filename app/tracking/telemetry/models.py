"""Data models, controlled vocabularies, and boundary sanitizers for telemetry."""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.behaviour.limits import TELEMETRY_EVENT_BATCH_LIMIT, TELEMETRY_MAX_EMERGENT_THEMES

JOBS_TO_BE_DONE = (
    "build_routine",
    "troubleshoot_problem",
    "product_recommendation",
    "compare_products",
    "how_to_use",
    "ingredient_question",
    "refresh_between_washes",
    "profile_or_hair_type",
    "scalp_or_shedding",
    "order_or_store_help",
    "general_education",
    "other",
)

JOB_LABELS: Dict[str, str] = {
    "build_routine": "Build a routine",
    "troubleshoot_problem": "Troubleshoot a hair issue",
    "product_recommendation": "Find a product",
    "compare_products": "Compare products",
    "how_to_use": "How to apply or layer",
    "ingredient_question": "Ingredient check",
    "refresh_between_washes": "Refresh curls between washes",
    "profile_or_hair_type": "Identify or update curl profile",
    "scalp_or_shedding": "Scalp care or shedding",
    "order_or_store_help": "Store, stock, or order help",
    "general_education": "General curl education",
    "other": "Other",
}

CONTEXT_TAGS = (
    "hard_water",
    "humidity_climate",
    "dry_air_or_ac",
    "workout_sweat",
    "swimming_chlorine",
    "kids_hair",
    "color_or_bleach",
    "heat_styling_or_transition",
    "postpartum_or_hormonal",
    "grey_or_aging_hair",
    "low_maintenance_simple",
    "budget_or_price",
    "fragrance_or_allergy",
    "travel",
    "protective_styles",
    "men_curls",
)

CONTEXT_TAG_LABELS: Dict[str, str] = {
    "hard_water": "Hard water",
    "humidity_climate": "Humidity & climate",
    "dry_air_or_ac": "Dry air / AC",
    "workout_sweat": "Workouts & sweat",
    "swimming_chlorine": "Swimming & chlorine",
    "kids_hair": "Kids' curls",
    "color_or_bleach": "Color or bleach",
    "heat_styling_or_transition": "Heat styling / transition",
    "postpartum_or_hormonal": "Postpartum / hormonal",
    "grey_or_aging_hair": "Grey or aging curls",
    "low_maintenance_simple": "Simple / low-maintenance routine",
    "budget_or_price": "Budget / price sensitivity",
    "fragrance_or_allergy": "Fragrance-free / sensitivity",
    "travel": "Travel",
    "protective_styles": "Protective styles",
    "men_curls": "Men's curls",
}

SIGNAL_LABELS: Dict[str, str] = {
    "absorption_blocked": "Product not absorbing",
    "hold_loss": "Curls lose definition",
    "breakage_active": "Breakage",
    "buildup_present": "Product buildup",
    "coated_feel": "Coated or waxy feel",
    "scalp_sensitivity": "Scalp sensitivity",
    "mineral_buildup": "Mineral buildup",
    "clarified_recently": "Clarified recently",
    "chelated_recently": "Chelated recently",
}

GAP_TYPES = (
    "none",
    "catalog_gap",
    "knowledge_gap",
    "price_or_size",
    "store_or_fulfillment",
    "feature_request",
    "diagnosis_unclear",
)

COMMERCE_EVENT_NAMES = (
    "product_shown",
    "product_viewed",
    "product_clicked",
    "product_added_to_cart",
    "checkout_started",
    "order_paid",
    "routine_viewed",
    "routine_saved",
)

TELEMETRY_SURFACES = (
    "advisor_chat",
    "quiz",
    "phase1_plan",
    "recommendations",
    "alert_nudge",
    "shop",
    "app",
)

CommerceEventName = Literal[
    "product_shown",
    "product_viewed",
    "product_clicked",
    "product_added_to_cart",
    "checkout_started",
    "order_paid",
    "routine_viewed",
    "routine_saved",
]

TelemetrySurface = Literal[
    "advisor_chat",
    "quiz",
    "phase1_plan",
    "recommendations",
    "alert_nudge",
    "shop",
    "app",
]

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{6,}\d")
_SLUG_SPLIT_RE = re.compile(r"[^a-z0-9]+")
MAX_EVENT_PROPS_BYTES = 4096


def normalize_slug(raw: str, max_len: int = 48) -> str:
    """Normalize a free-form theme label into a clean snake_case slug."""
    if not isinstance(raw, str):
        return ""
    cleaned = _SLUG_SPLIT_RE.sub("_", raw.strip().lower()).strip("_")
    if len(cleaned) < 3:
        return ""
    return cleaned[:max_len].rstrip("_")


def scrub_pii(text: str | None, max_len: int = 140) -> str:
    """Strip accidental emails or phone numbers from analytical summary fields."""
    if not text or not isinstance(text, str):
        return ""
    cleaned = _EMAIL_RE.sub("[redacted]", text)
    cleaned = _PHONE_RE.sub("[redacted]", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned[:max_len]


def normalize_uuid(value: Any) -> Optional[str]:
    """Return canonical UUID string if valid, otherwise None."""
    if not value:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        return None


class ThemeClassification(BaseModel):
    """Normalized output of the conversation theme & job-to-be-done tagger."""
    primary_job: str = "other"
    secondary_jobs: List[str] = Field(default_factory=list)
    context_tags: List[str] = Field(default_factory=list)
    emergent_themes: List[str] = Field(default_factory=list)
    topic_summary: str = ""
    unmet_need: bool = False
    gap_type: str = "none"
    gap_detail: str = ""

    @classmethod
    def from_raw(cls, payload: Dict[str, Any]) -> "ThemeClassification":
        raw_primary = str(payload.get("primary_job") or "other").strip().lower()
        primary_job = raw_primary if raw_primary in JOBS_TO_BE_DONE else "other"

        raw_secondary = payload.get("secondary_jobs") or []
        if not isinstance(raw_secondary, list):
            raw_secondary = []
        secondary_jobs: List[str] = []
        for item in raw_secondary:
            candidate = str(item).strip().lower()
            if candidate in JOBS_TO_BE_DONE and candidate != primary_job and candidate not in secondary_jobs:
                secondary_jobs.append(candidate)
            if len(secondary_jobs) >= 2:
                break

        raw_context = payload.get("context_tags") or []
        if not isinstance(raw_context, list):
            raw_context = []
        context_tags: List[str] = []
        for item in raw_context:
            candidate = str(item).strip().lower()
            if candidate in CONTEXT_TAGS and candidate not in context_tags:
                context_tags.append(candidate)

        raw_emergent = payload.get("emergent_themes") or []
        if not isinstance(raw_emergent, list):
            raw_emergent = []
        emergent_themes: List[str] = []
        for item in raw_emergent:
            slug = normalize_slug(str(item))
            if slug and slug not in emergent_themes:
                emergent_themes.append(slug)
            if len(emergent_themes) >= TELEMETRY_MAX_EMERGENT_THEMES:
                break

        unmet_need = bool(payload.get("unmet_need", False))
        raw_gap = str(payload.get("gap_type") or "none").strip().lower()
        if not unmet_need:
            gap_type = "none"
            gap_detail = ""
        else:
            gap_type = raw_gap if raw_gap in GAP_TYPES and raw_gap != "none" else "catalog_gap"
            gap_detail = scrub_pii(str(payload.get("gap_detail") or ""), max_len=120)

        return cls(
            primary_job=primary_job,
            secondary_jobs=secondary_jobs,
            context_tags=context_tags,
            emergent_themes=emergent_themes,
            topic_summary=scrub_pii(str(payload.get("topic_summary") or ""), max_len=140),
            unmet_need=unmet_need,
            gap_type=gap_type,
            gap_detail=gap_detail,
        )


class ConversationTelemetryRecord(BaseModel):
    """Row written to `conversation_telemetry`."""
    execution_id: Optional[str] = None
    user_id: str
    session_id: str
    turn_index: Optional[int] = None
    surface: str = "advisor_chat"
    primary_job: str
    secondary_jobs: List[str] = Field(default_factory=list)
    context_tags: List[str] = Field(default_factory=list)
    emergent_themes: List[str] = Field(default_factory=list)
    topic_summary: str = ""
    decision_state: Optional[str] = None
    active_signals: List[str] = Field(default_factory=list)
    products_shown: List[str] = Field(default_factory=list)
    turn_status: str = "completed"
    unmet_need: bool = False
    gap_type: str = "none"
    gap_detail: Optional[str] = None
    source: Literal["live", "backfill"] = "live"
    created_at: Optional[datetime] = None

    def to_db_row(self) -> Dict[str, Any]:
        norm_exec = normalize_uuid(self.execution_id)
        if norm_exec:
            deterministic_id = norm_exec
        elif self.turn_index is not None:
            deterministic_id = str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"concierge:conv_telemetry:{self.session_id}:{self.turn_index}")
            )
        else:
            deterministic_id = str(uuid.uuid4())

        row: Dict[str, Any] = {
            "id": deterministic_id,
            "execution_id": norm_exec,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "turn_index": self.turn_index,
            "surface": self.surface if self.surface in TELEMETRY_SURFACES else "advisor_chat",
            "primary_job": self.primary_job,
            "secondary_jobs": self.secondary_jobs,
            "context_tags": self.context_tags,
            "emergent_themes": self.emergent_themes,
            "topic_summary": self.topic_summary,
            "decision_state": self.decision_state,
            "active_signals": self.active_signals,
            "products_shown": self.products_shown,
            "turn_status": self.turn_status,
            "unmet_need": self.unmet_need,
            "gap_type": self.gap_type,
            "gap_detail": self.gap_detail or None,
            "source": self.source,
        }
        if self.created_at is not None:
            row["created_at"] = self.created_at.astimezone(timezone.utc).isoformat()
        return row


class CommerceEventInput(BaseModel):
    """Single product/routine/commerce event submitted by app, web, or backend."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: CommerceEventName
    surface: Optional[TelemetrySurface] = None
    occurred_at: Optional[datetime] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    execution_id: Optional[str] = None
    plan_id: Optional[str] = None
    product_id: Optional[str] = None
    shopify_id: Optional[str] = None
    variant_id: Optional[str] = None
    product_name: Optional[str] = None
    category: Optional[str] = None
    routine_step: Optional[str] = None
    order_id: Optional[str] = None
    quantity: Optional[int] = Field(default=None, ge=1, le=1000)
    price: Optional[float] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, max_length=12)
    props: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        parsed = normalize_uuid(value)
        if not parsed:
            raise ValueError("Event id must be a valid UUID")
        return parsed

    @field_validator("props")
    @classmethod
    def _validate_props_size(cls, value: Dict[str, Any]) -> Dict[str, Any]:
        encoded = json.dumps(value, default=str).encode("utf-8")
        if len(encoded) > MAX_EVENT_PROPS_BYTES:
            raise ValueError(f"Event props exceed {MAX_EVENT_PROPS_BYTES} bytes")
        return value


class CommerceEventBatch(BaseModel):
    """Batch envelope accepted by POST /api/telemetry/events."""
    surface: TelemetrySurface = "app"
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    execution_id: Optional[str] = None
    plan_id: Optional[str] = None
    events: List[CommerceEventInput]

    @model_validator(mode="after")
    def _validate_batch(self) -> "CommerceEventBatch":
        if not self.events:
            raise ValueError("events list must not be empty")
        if len(self.events) > TELEMETRY_EVENT_BATCH_LIMIT:
            raise ValueError(f"Batch exceeds maximum of {TELEMETRY_EVENT_BATCH_LIMIT} events")
        return self

    def to_db_rows(self) -> List[Dict[str, Any]]:
        now_iso = datetime.now(timezone.utc).isoformat()
        rows: List[Dict[str, Any]] = []
        for event in self.events:
            occurred_iso = (
                event.occurred_at.astimezone(timezone.utc).isoformat()
                if event.occurred_at
                else now_iso
            )
            rows.append({
                "id": event.id,
                "event_name": event.name,
                "surface": event.surface or self.surface,
                "user_id": event.user_id or self.user_id,
                "session_id": event.session_id or self.session_id,
                "execution_id": normalize_uuid(event.execution_id or self.execution_id),
                "plan_id": normalize_uuid(event.plan_id or self.plan_id),
                "product_id": event.product_id or event.props.get("product_id"),
                "shopify_id": event.shopify_id or event.props.get("shopify_id"),
                "variant_id": event.variant_id or event.props.get("variant_id"),
                "product_name": event.product_name or event.props.get("product_name"),
                "category": event.category or event.props.get("category"),
                "routine_step": event.routine_step or event.props.get("routine_step") or event.props.get("step"),
                "order_id": event.order_id or event.props.get("order_id"),
                "quantity": event.quantity,
                "price": event.price,
                "currency": event.currency,
                "props": event.props,
                "occurred_at": occurred_iso,
                "received_at": now_iso,
            })
        return rows


class CommerceOrderRecord(BaseModel):
    """Deduplicated paid order attribution row written to `commerce_orders`."""
    order_id: str
    webhook_id: str
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    execution_id: Optional[str] = None
    plan_id: Optional[str] = None
    surface: str = "shop"
    total_price: Optional[float] = None
    currency: Optional[str] = None
    line_items: List[Dict[str, Any]] = Field(default_factory=list)

    def to_db_row(self) -> Dict[str, Any]:
        return {
            "order_id": self.order_id,
            "webhook_id": self.webhook_id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "execution_id": normalize_uuid(self.execution_id),
            "plan_id": normalize_uuid(self.plan_id),
            "surface": self.surface if self.surface in TELEMETRY_SURFACES else "shop",
            "total_price": self.total_price,
            "currency": self.currency,
            "line_items": self.line_items,
            "received_at": datetime.now(timezone.utc).isoformat(),
        }
