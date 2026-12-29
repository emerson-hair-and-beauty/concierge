"""email_routine: validate a guest's request to receive their routine by email.

Checks two safety invariants before a routine email is queued:
1. The email address is valid and appears word-for-word (case-insensitively) in
   the guest's recent messages, preventing the model from inventing an address.
2. A recommended routine exists (either chosen on this turn or in PAST ADVICE).

Following the tool contract (docs/REBUILD_PLAN.md, section 8.2), this tool makes
no network or database calls; the harness delivers the email in the background.
"""
from __future__ import annotations

import re
from typing import List, Optional

from pydantic import BaseModel, Field

from app.chat.knowledge.decision_states import DECISION_STATES
from app.chat.knowledge.routine_steps import step_titles
from app.chat.knowledge.strategy_rules import strategy_for_state
from app.chat.models import (
    SessionIntent,
    SessionSignal,
    SituationRecord,
    StrategyPayload,
    TurnContext,
)
from app.core.behaviour.limits import SIGNAL_WINDOW as WINDOW

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_DEFAULT_INTENT = SessionIntent(
    journey_state="diagnosing",
    intent_clarity="high",
    confidence_level="certain",
    friction_score="low",
    emotional_state="neutral",
)


class Input(BaseModel):
    email: str = Field(description="The exact email address written by the guest.")
    current_decision_state: Optional[str] = None
    current_product_ids: List[str] = Field(default_factory=list)
    records: List[SituationRecord] = Field(default_factory=list)
    signals: SessionSignal = Field(default_factory=SessionSignal)
    intent: Optional[SessionIntent] = None
    prior_decision_states: List[str] = Field(default_factory=list)


class Output(BaseModel):
    email: Optional[str] = None
    decision_state: Optional[str] = None
    strategy: Optional[StrategyPayload] = None
    step_keys: List[str] = Field(default_factory=list)
    step_titles: List[str] = Field(default_factory=list)
    product_ids: List[str] = Field(default_factory=list)
    error: Optional[str] = None


def _latest_advice_record(records: List[SituationRecord], session_id: str) -> Optional[SituationRecord]:
    advice = [
        r for r in records
        if r.category == "advice"
        and isinstance(r.value, dict)
        and r.value.get("decision_state") in DECISION_STATES
    ]
    if not advice:
        return None
    in_session = [r for r in advice if r.session_id == session_id]
    return in_session[-1] if in_session else advice[-1]


async def run(inp: Input, ctx: TurnContext) -> Output:
    clean_email = str(inp.email or "").strip().lower()
    if not clean_email or len(clean_email) > 254 or not _EMAIL_RE.match(clean_email):
        return Output(error="That is not a valid email address. Ask the guest for their email address.")

    guest_text = " ".join(
        (m.get("content") or "") for m in ctx.messages[-WINDOW:] if m.get("role") == "user"
    ).lower()
    if clean_email not in guest_text:
        return Output(
            error="That email address is not in the guest's recent messages. Ask the guest for their email address first.",
        )

    record = _latest_advice_record(inp.records, ctx.session_id)
    known_prior = [s for s in inp.prior_decision_states if s in DECISION_STATES]

    if inp.current_decision_state in DECISION_STATES:
        state = inp.current_decision_state
        product_ids = list(inp.current_product_ids) or (
            list(record.value.get("product_ids") or [])
            if record and record.value.get("decision_state") == state
            else []
        )
    elif record is not None:
        state = str(record.value["decision_state"])
        product_ids = list(record.value.get("product_ids") or [])
    elif known_prior:
        state = known_prior[-1]
        product_ids = []
    else:
        return Output(
            error="No routine has been recommended yet. Call build_strategy first so there is a routine to email.",
        )

    strategy = strategy_for_state(state, ctx.profile, inp.signals, ctx.env, inp.intent or _DEFAULT_INTENT)
    steps = list(strategy.routine_constraints.mandatory_steps)

    return Output(
        email=clean_email,
        decision_state=state,
        strategy=strategy,
        step_keys=steps,
        step_titles=step_titles(steps),
        product_ids=[str(pid) for pid in product_ids if pid],
    )
