"""Conversation theme & job-to-be-done tagger.

Classifies what a guest is trying to accomplish on a turn, recurring lifestyle
and hair themes, emergent free-form theme slugs, and unmet product/concierge gaps.
Runs asynchronously after the chat reply finishes so it never slows down a turn.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from app.core.behaviour.ai_models import TELEMETRY_EFFORT, TELEMETRY_MODEL
from app.core.behaviour.limits import TELEMETRY_WINDOW
from app.core.behaviour.prompts.telemetry import TELEMETRY_TAGGER_PROMPT
from app.core.llm import generate_json
from app.core.resilience import record_degraded_call
from app.tracking.telemetry.models import (
    ConversationTelemetryRecord,
    ThemeClassification,
)


def _format_window(messages: List[Dict[str, str]], window: int = TELEMETRY_WINDOW) -> str:
    recent = messages[-window:] if window else messages
    lines: List[str] = []
    for msg in recent:
        role = str(msg.get("role") or "user").upper()
        content = str(msg.get("content") or msg.get("message") or "").strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


async def classify_turn_themes(
    messages: List[Dict[str, str]],
    *,
    decision_state: Optional[str] = None,
    active_signals: Optional[List[str]] = None,
    products_shown_count: int = 0,
    turn_status: str = "completed",
) -> ThemeClassification:
    """Classify the latest turn into jobs-to-be-done, context tags, and emergent themes."""
    conversation = _format_window(messages, window=TELEMETRY_WINDOW)
    if not conversation:
        return ThemeClassification()

    prompt = TELEMETRY_TAGGER_PROMPT.format(
        decision_state=decision_state or "none",
        active_signals=", ".join(active_signals) if active_signals else "none",
        products_shown_count=products_shown_count,
        turn_status=turn_status,
        conversation=conversation,
    )
    try:
        raw = await generate_json(prompt, model=TELEMETRY_MODEL, effort=TELEMETRY_EFFORT)
        if not isinstance(raw, dict):
            return ThemeClassification()
        return ThemeClassification.from_raw(raw)
    except Exception as error:
        record_degraded_call(
            source="telemetry.tagger.classify_turn_themes",
            detail="Could not classify conversation themes for this turn.",
            error=error,
            subsystem="LLM",
            consequence="This turn's reply succeeded, but theme tags were degraded to fallback defaults.",
        )
        return ThemeClassification()


async def build_turn_telemetry_record(
    *,
    user_id: str,
    session_id: str,
    messages: List[Dict[str, str]],
    execution_id: Optional[str] = None,
    turn_index: Optional[int] = None,
    surface: str = "advisor_chat",
    decision_state: Optional[str] = None,
    active_signals: Optional[List[str]] = None,
    products_shown: Optional[List[str]] = None,
    turn_status: str = "completed",
    source: str = "live",
    created_at=None,
) -> ConversationTelemetryRecord:
    """Run the theme classifier and assemble a `ConversationTelemetryRecord`."""
    signals = list(active_signals or [])
    shown = list(products_shown or [])
    classification = await classify_turn_themes(
        messages,
        decision_state=decision_state,
        active_signals=signals,
        products_shown_count=len(shown),
        turn_status=turn_status,
    )
    return ConversationTelemetryRecord(
        execution_id=execution_id,
        user_id=user_id,
        session_id=session_id,
        turn_index=turn_index,
        surface=surface,
        primary_job=classification.primary_job,
        secondary_jobs=classification.secondary_jobs,
        context_tags=classification.context_tags,
        emergent_themes=classification.emergent_themes,
        topic_summary=classification.topic_summary,
        decision_state=decision_state,
        active_signals=signals,
        products_shown=shown,
        turn_status=turn_status,
        unmet_need=classification.unmet_need,
        gap_type=classification.gap_type,
        gap_detail=classification.gap_detail or None,
        source="backfill" if source == "backfill" else "live",
        created_at=created_at,
    )
