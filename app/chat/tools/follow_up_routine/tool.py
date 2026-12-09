"""follow_up_routine: load Mrs Eve's strategy rules for a routine that was already recommended.

When a guest asks how to apply or layer the products just recommended, why they
fit, how often to use them, or for a simpler 2-step subset, this tool reloads
Mrs Eve's routine rules (`strategy_for_state`) and the past advice record
without triggering the repeat-wash guard (`reset_blocked`) or rotating into a
brand-new set of products.

It refuses to load a decision state that has never been advised yet, so a brand-new
recommendation always goes through `build_strategy` and Mrs Eve's guards.
"""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.chat.knowledge.decision_states import DECISION_STATES
from app.chat.knowledge.routine_steps import ROUTINE_STEPS
from app.chat.knowledge.strategy_rules import strategy_for_state
from app.chat.models import (
    SessionIntent,
    SessionSignal,
    SituationRecord,
    StrategyPayload,
    TurnContext,
)


class Input(BaseModel):
    records: List[SituationRecord] = Field(default_factory=list)
    signals: SessionSignal = Field(default_factory=SessionSignal)
    intent: SessionIntent
    prior_decision_states: List[str] = Field(default_factory=list)
    decision_state: Optional[str] = None

    @field_validator("decision_state")
    @classmethod
    def _known_state(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and value not in DECISION_STATES:
            raise ValueError(f"{value!r} is not one of Mrs Eve's decision states: {', '.join(DECISION_STATES)}")
        return value


class Output(BaseModel):
    strategy: Optional[StrategyPayload] = None
    advice_summary: Optional[str] = None
    recommended_product_ids: List[str] = Field(default_factory=list)
    routine_step_titles: List[str] = Field(default_factory=list)
    error: Optional[str] = None


def _advice_records(records: List[SituationRecord]) -> List[SituationRecord]:
    return [
        r for r in records
        if r.category == "advice" and isinstance(r.value, dict) and r.value.get("decision_state") in DECISION_STATES
    ]


def _matching_record(
    advice_records: List[SituationRecord], session_id: str, decision_state: Optional[str],
) -> Optional[SituationRecord]:
    candidates = [
        r for r in advice_records
        if decision_state is None or r.value.get("decision_state") == decision_state
    ]
    if not candidates:
        return None
    in_session = [r for r in candidates if r.session_id == session_id]
    return in_session[-1] if in_session else candidates[-1]


async def run(inp: Input, ctx: TurnContext) -> Output:
    advice_records = _advice_records(inp.records)
    known_prior = [s for s in inp.prior_decision_states if s in DECISION_STATES]
    advised_states = {r.value["decision_state"] for r in advice_records} | set(known_prior)

    if not advised_states:
        return Output(error="No earlier recommendation exists yet. Call build_strategy for a new recommendation.")

    if inp.decision_state is not None and inp.decision_state not in advised_states:
        return Output(
            error=f"{inp.decision_state!r} has not been advised yet. Call build_strategy for a new path.",
        )

    record = _matching_record(advice_records, ctx.session_id, inp.decision_state)
    state = inp.decision_state or (record.value["decision_state"] if record else known_prior[-1])
    strategy = strategy_for_state(state, ctx.profile, inp.signals, ctx.env, inp.intent)
    titles = [ROUTINE_STEPS[s].title for s in strategy.routine_constraints.mandatory_steps if s in ROUTINE_STEPS]
    product_ids = list(record.value.get("product_ids") or []) if record else []

    return Output(
        strategy=strategy,
        advice_summary=record.content if record else None,
        recommended_product_ids=product_ids,
        routine_step_titles=titles,
    )
