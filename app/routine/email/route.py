"""REST endpoint (`POST /api/routine/email`) to email a customer their curl routine via Resend."""
from __future__ import annotations

import asyncio
import os
from typing import List, Optional

from fastapi import APIRouter, HTTPException

from app.chat.knowledge.decision_states import DECISION_STATES
from app.chat.knowledge.strategy_rules import strategy_for_state
from app.chat.models import Product, SessionIntent, SessionSignal
from app.chat.situation import read
from app.chat.tools.get_history.profile import (
    build_environment_context,
    build_profile,
    unknown_profile_fields,
)
from app.core.behaviour.switches import ROUTINE_EMAIL_ENABLED
from app.core.catalogue import fetch_products_by_ids
from app.core.database import get_db
from app.routine.email.models import RoutineEmailPayload, SendRoutineEmailRequest
from app.routine.email.renderer import (
    payload_from_chat_advice,
    payload_from_quiz_routine,
)
from app.routine.email.sender import send_routine_email

router = APIRouter(tags=["routine_email"])

_DEFAULT_INTENT = SessionIntent(
    journey_state="diagnosing",
    intent_clarity="high",
    confidence_level="certain",
    friction_score="low",
    emotional_state="neutral",
)


async def _build_payload_from_saved_state(req: SendRoutineEmailRequest) -> Optional[RoutineEmailPayload]:
    if not req.user_id:
        return None

    db = get_db()
    saved_routine, metadata, records = await asyncio.gather(
        asyncio.to_thread(db.get_active_routine, req.user_id),
        asyncio.to_thread(db.get_user_metadata, req.user_id),
        asyncio.to_thread(read.get_active_records, req.user_id),
    )
    meta = metadata or {}
    first_name = req.first_name or (str(meta.get("first_name") or "").strip() or None)

    # 1. If the user asked explicitly from advisor_chat (or has no quiz routine), check chat advice first.
    advice_records = [
        r for r in records
        if r.category == "advice"
        and isinstance(r.value, dict)
        and r.value.get("decision_state") in DECISION_STATES
    ]
    if req.session_id:
        in_session = [r for r in advice_records if r.session_id == req.session_id]
        if in_session:
            advice_records = in_session

    prefer_chat = req.surface == "advisor_chat" or (req.session_id and advice_records) or not saved_routine

    if prefer_chat and advice_records:
        latest = advice_records[-1]
        decision_state = str(latest.value["decision_state"])
        product_ids = [str(pid) for pid in (latest.value.get("product_ids") or []) if pid]
        profile = build_profile(meta)
        env = build_environment_context(meta)
        unknown = unknown_profile_fields(meta)
        strategy = strategy_for_state(decision_state, profile, SessionSignal(), env, _DEFAULT_INTENT)

        products: List[Product] = []
        if product_ids:
            try:
                raw_found = await fetch_products_by_ids(product_ids)
                products = [Product.model_validate(item) for item in raw_found]
            except Exception:
                products = []

        return payload_from_chat_advice(
            email=req.email,
            decision_state=decision_state,
            step_keys=strategy.routine_constraints.mandatory_steps,
            products=products,
            profile=profile,
            unknown_profile_fields=unknown,
            first_name=first_name,
            user_id=req.user_id,
            session_id=req.session_id or latest.session_id,
            execution_id=latest.execution_id,
        )

    # 2. Otherwise fall back to the saved quiz routine in `user_routines`.
    if saved_routine and isinstance(saved_routine, dict):
        return payload_from_quiz_routine(
            email=req.email,
            routine_data=saved_routine,
            first_name=first_name,
            user_id=req.user_id,
            session_id=req.session_id,
            surface="quiz",
        )

    return None


@router.post("/email")
async def email_customer_routine(request: SendRoutineEmailRequest):
    """Send a customer's personalized routine directly to their email via Resend."""
    if not ROUTINE_EMAIL_ENABLED:
        raise HTTPException(status_code=503, detail="Routine email delivery is currently disabled")
    if not os.getenv("RESEND_API_KEY", "").strip():
        raise HTTPException(status_code=503, detail="Resend email service is not configured")

    payload: Optional[RoutineEmailPayload] = None
    if request.routine:
        try:
            payload = payload_from_quiz_routine(
                email=request.email,
                routine_data=request.routine,
                first_name=request.first_name,
                user_id=request.user_id,
                session_id=request.session_id,
                surface=request.surface,
            )
        except ValueError as err:
            raise HTTPException(status_code=422, detail=str(err)) from None
    else:
        payload = await _build_payload_from_saved_state(request)

    if payload is None:
        raise HTTPException(
            status_code=404,
            detail="No saved routine or chat recommendation found to email",
        )

    ok, detail = await asyncio.to_thread(send_routine_email, payload)
    if not ok:
        raise HTTPException(status_code=502, detail="Could not deliver routine email")

    return {
        "status": "sent",
        "email": payload.email,
        "focus_title": payload.focus_title,
        "step_count": len(payload.steps),
        "message_id": detail,
    }
