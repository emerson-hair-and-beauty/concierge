"""The loop: the model reads the situation, and calls the tools that it chooses.

docs/REBUILD_PLAN.md, sections 4.3 to 4.7. One turn:

1. Before the loop (code): get_history and the question count. The
   detector starts at the same time as the model, and saves its labels. The
   loop waits for it only before build_strategy and after the reply, so the
   guest does not wait for it on a question. The first reply after the
   profile builder asks one question, and the next reply advises.
2. The loop (the model picks): a maximum of MAX_STEPS model steps. The model
   asks, or it advises through build_strategy, search_products and
   compose_response (app/chat/turn/loop_calls.py). Before the first routine
   of a chat, it offers the routine choice: with products, or the steps only.
   It searches for products only when the guest asked for them.
3. After the decision (code): the reply streams. The harness saves the
   guesses, the quoted facts and the advice, and sends the product cards. A
   reply without products tells the writer to name none.

The limits: MAX_STEPS model steps, and FIRST_WORD_SECONDS before the reply
starts. On a time-out, a model error, or too many steps, the fixed plan takes
the turn. It yields one JSON event on each line, the same events as the fixed
plan, and one "trace" event for each tool call.
"""
import asyncio
import json
import time
import traceback
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator, Dict, List, Set

from app.chat.knowledge.routine_steps import ROUTINE_STEPS, step_titles
from app.chat.models import ProductStep, SessionSignal, SituationRecord, TurnContext
from app.chat.situation import read
from app.chat.situation.read import ROUTINE_CHOICE_STATUS
from app.chat.tools.build_strategy import tool as build_strategy
from app.chat.tools.build_strategy.guards import RECENT_LABELS
from app.chat.tools.compose_response import tool as compose_response
from app.chat.tools.detect_signals import tool as detect_signals
from app.chat.tools.get_history import tool as get_history
from app.chat.tools.get_history.profile import apply_reported_facts
from app.chat.turn import harness
from app.chat.turn.fixed_plan import run_fixed_plan
from app.chat.turn.intake import needs_first_intake_question, started_with_intake
from app.chat.turn.loop_calls import (
    LoopTurn,
    ReplyArgs,
    event,
    routine_choice_offered,
    run_call_with_trace,
    tools_for,
)
from app.chat.turn.product_cards import mentioned_products, product_card
from app.chat.turn.system_prompt import SYSTEM_PROMPT, turn_message
from app.core.behaviour.limits import LOOP_FIRST_WORD_SECONDS as FIRST_WORD_SECONDS
from app.core.behaviour.limits import LOOP_MAX_STEPS as MAX_STEPS
from app.core.behaviour.limits import CHAT_MAX_PRODUCT_STEPS, CHAT_PRODUCTS_PER_STEP, RECENT_DAYS
from app.core.behaviour.limits import INTAKE_MAX_QUESTIONS, MAX_QUESTIONS
from app.core.behaviour.prompts.loop import (
    ROUTINE_CHOICE_QUESTION,
    ROUTINE_STEPS_ONLY_OPTION,
    ROUTINE_WITH_PRODUCTS_OPTION,
)
from app.core.llm import call_with_tools


class LoopFailed(Exception):
    """The loop cannot finish the turn. The fixed plan takes it."""


# ---------------------------------------------------------------------------
# Before the loop
# ---------------------------------------------------------------------------

def _is_recent(record: SituationRecord, now: datetime) -> bool:
    # A record of this turn has no time yet.
    return record.created_at is None or now - record.created_at <= timedelta(days=RECENT_DAYS)


def guard_signals(
    session: SessionSignal, this_turn: SessionSignal, records: List[SituationRecord], now: datetime,
) -> SessionSignal:
    """The evidence that Mrs Eve's guards read in the loop.

    It starts from the signals of this chat, as the fixed plan has them. The
    records add two things across chats: a correction (a label saved as false)
    turns the label off, unless the guest says it again in this turn; and a wash
    in the last RECENT_DAYS days counts as recent (decision D9).
    """
    values = session.model_dump()
    for record in records:
        if record.category != "observation" or record.field not in values:
            continue
        if record.value is False and not getattr(this_turn, record.field):
            values[record.field] = False
        elif record.value is True and record.field in RECENT_LABELS and _is_recent(record, now):
            values[record.field] = True
    return SessionSignal(**values)


def recent_advice(records: List[SituationRecord], now: datetime) -> Set[str]:
    """The decision states that the concierge advised in the last RECENT_DAYS days, across chats."""
    return {
        record.value.get("decision_state")
        for record in records
        if record.category == "advice" and isinstance(record.value, dict) and _is_recent(record, now)
    } - {None}


def _shown_in_this_chat(records: List[SituationRecord], session_id: str) -> Set[str]:
    """The products that this chat already showed, from the advice records, so a restart keeps them."""
    return {
        product_id
        for record in records
        if record.category == "advice" and record.session_id == session_id and isinstance(record.value, dict)
        for product_id in record.value.get("product_ids", [])
    }


async def _prepare(ctx: TurnContext, recorder) -> LoopTurn:
    """The turn before the loop. It starts the detector, and does not wait for it.

    The detector took 4 to 9 seconds before the model could start, half of the
    guest's wait (live turns, 8 December 2026). The model reads the guest's
    message itself, so it reads the records from before this turn's labels.
    The labels reach the guards, the saves and the next turn.
    """
    def mark(step: str) -> None:
        # The time of each step, because the guest waits for them (8 December 2026).
        if recorder:
            recorder.note("prepare_step", step)

    history, asked = await asyncio.gather(
        get_history.run(get_history.Input(), ctx),
        asyncio.to_thread(read.count_questions_in_a_row, ctx.session_id),
    )
    mark("get_history")
    # A curl profile value that the guest gave in a chat wins over the quiz answer.
    profile, unknown = apply_reported_facts(ctx.profile, ctx.unknown_profile_fields, history.situation)
    ctx = replace(
        ctx, profile=profile, unknown_profile_fields=unknown,
        shown_product_ids=set(ctx.shown_product_ids) | _shown_in_this_chat(history.situation, ctx.session_id),
    )

    records = history.situation
    # After a break, the guest starts a new sitting, so the questions in a row
    # from before the break do not count. Without this, a chat that ended on a
    # question could not ask if an older symptom is still true (29 December 2026).
    # The first intake question still reads the real count.
    asked_now = 0 if read.came_back_after_break(ctx.messages) else asked
    turn = LoopTurn(
        ctx=ctx, records=records,
        delivered=sorted(set(history.prior_decision_states) | recent_advice(records, datetime.now(timezone.utc))),
        session_states=history.prior_decision_states, questions_in_a_row=asked_now,
        max_questions=INTAKE_MAX_QUESTIONS if started_with_intake(records, ctx.session_id) else MAX_QUESTIONS,
        must_ask=needs_first_intake_question(records, ctx.session_id, asked, history.prior_decision_states),
        # Advice from an earlier chat does not count: a new problem can need products (Mrs Eve).
        choice_due=not history.prior_decision_states and not routine_choice_offered(ctx.messages),
    )
    known = read.describe_situation(records, profile, unknown, ctx.env)
    turn.evidence = asyncio.create_task(_gather_evidence(turn, known, history.prior_signals, recorder, mark))
    return turn


async def _gather_evidence(turn: LoopTurn, known: str, prior_signals, recorder, mark) -> None:
    """Run the detector, save its labels, and fill turn.signals, turn.intent and turn.engine_pick.

    It runs while the model reads. The old tables get the labels too, so the
    fixed plan can take a later turn (section 5.5).
    """
    ctx = turn.ctx
    detection = await detect_signals.run(detect_signals.Input(known=known), ctx)
    mark("detect_signals")
    snapshot, records = await asyncio.gather(
        harness.remember_signals(ctx.user_id, ctx.session_id, detection.signals, prior_signals),
        harness.save_observations_now(ctx, detection.signals, detection.quotes, detection.corrections, turn.records),
    )
    mark("save_signals")

    session = SessionSignal(**{k: snapshot[k] for k in SessionSignal.model_fields if k in snapshot})
    turn.signals = guard_signals(session, detection.signals, records, datetime.now(timezone.utc))
    turn.intent = detection.intent
    turn.engine_pick = (await build_strategy.run(build_strategy.Input(
        signals=turn.signals, intent=detection.intent, prior_decision_states=turn.delivered,
    ), turn.ctx)).strategy

    if recorder:
        recorder.note("detect_signals", {"signals": snapshot, "intent": detection.intent.model_dump()})
        # The model never sees the engine's pick. The A/B test compares the two (section 6.3).
        recorder.note("engine_pick", turn.engine_pick.decision_state)


async def _wait_for_evidence(turn: LoopTurn) -> None:
    if turn.evidence:
        await turn.evidence


async def _settle_evidence(turn: LoopTurn) -> None:
    """Wait for the detector when it can no longer change the reply. A failure now is only logged."""
    try:
        await _wait_for_evidence(turn)
    except Exception:
        print(f"[Loop] The detector or the saves of its labels failed:\n{traceback.format_exc(limit=3)}")


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------

def _assistant_message(step: Dict) -> Dict:
    return {
        "role": "assistant",
        "content": step.get("content"),
        "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
            for c in step["tool_calls"]
        ],
    }


async def _model_step(messages: List[Dict], tools: List[Dict], deadline: float) -> Dict:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise LoopFailed("the time limit")
    try:
        step = await asyncio.wait_for(call_with_tools(messages, tools), remaining)
    except asyncio.TimeoutError:
        raise LoopFailed("the time limit") from None
    if not step.get("tool_calls"):
        raise LoopFailed("a model step without a tool call")
    return step


async def _decide(turn: LoopTurn, deadline: float, recorder) -> AsyncGenerator[str, None]:
    """Run the model steps until a call ends the turn, and keep that call in turn.reply.

    Yields the stream events of the calls.
    """
    # No intent: the detector gives it, and the model does not wait for the
    # detector. The model reads the guest's message itself.
    situation = read.describe_situation(
        turn.records, turn.ctx.profile, turn.ctx.unknown_profile_fields, turn.ctx.env, labelled=True,
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": turn_message(
            situation, turn.ctx.messages, turn.questions_in_a_row, turn.max_questions, turn.must_ask,
            turn.choice_due,
        )},
    ]
    for number in range(1, MAX_STEPS + 1):
        started = time.monotonic()
        step = await _model_step(messages, tools_for(turn), deadline)
        if recorder:
            recorder.note("loop_model", {
                "step": number, "ms": int((time.monotonic() - started) * 1000), "usage": step.get("usage"),
                "calls": [c["name"] for c in step["tool_calls"]],
            })
        messages.append(_assistant_message(step))
        for batch in _batches(step["tool_calls"]):
            if any(c["name"] in ("build_strategy", "follow_up_routine") for c in batch):
                # Mrs Eve's rules read the detector's labels and intent.
                await _wait_for_evidence(turn)
            results = await asyncio.gather(*(run_call_with_trace(c["name"], c["arguments"], turn) for c in batch))
            for call, result in zip(batch, results):
                for line in result.events:
                    yield line
                if result.reply:
                    turn.reply = result.reply   # the turn ends; the other calls of this step do not run
                    return
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result.observation)})
    raise LoopFailed(f"{MAX_STEPS} model steps without an end to the turn")


_STRATEGY_BATCH = frozenset({"retrieve_evidence", "build_strategy", "follow_up_routine"})


def _can_join_batch(batch: List[Dict], call: Dict) -> bool:
    name = call["name"]
    names = {c["name"] for c in batch}
    if name == "search_products" and names == {"search_products"}:
        return True
    if name in _STRATEGY_BATCH and names <= _STRATEGY_BATCH and "retrieve_evidence" in (names | {name}):
        # Pair one blog search with one strategy/follow-up call so both run in parallel.
        return name not in names and len(batch) == 1
    return False


def _batches(calls: List[Dict]) -> List[List[Dict]]:
    """The calls of one model step, in order. Independent calls next to each other form one batch.

    Adjacent `search_products` calls run together, and `retrieve_evidence` runs
    in parallel with an adjacent `build_strategy` or `follow_up_routine` call.
    `update_curl_profile` runs in its own batch first so `turn.ctx` updates before
    any strategy call reads it.
    """
    batches: List[List[Dict]] = []
    for call in calls:
        if batches and _can_join_batch(batches[-1], call):
            batches[-1].append(call)
        else:
            batches.append([call])
    return batches


# ---------------------------------------------------------------------------
# After the decision
# ---------------------------------------------------------------------------

def _defaults_used(ctx: TurnContext) -> List[str]:
    """The profile values that the guest never gave, and the default that the rules used (section 5.4).

    The writer reads these lines, so they name no internal source.
    """
    return [
        f"{name.replace('_', ' ')} is not known; the routine rules used the default, {getattr(ctx.profile, name)}"
        for name in sorted(ctx.unknown_profile_fields)
    ]


def _products_by_step(turn: LoopTurn, chosen_ids: List[str]) -> List[ProductStep]:
    """The products that the model chose, grouped by the routine step that found them (decision D3).

    Only products that search_products returned on this turn count (section
    4.5). A step keeps up to CHAT_PRODUCTS_PER_STEP products, in the model's
    order, and the reply has up to CHAT_MAX_PRODUCT_STEPS steps, in the order of
    the routine.
    """
    groups: Dict[str, List[str]] = {}
    dropped = []
    for product_id in dict.fromkeys(chosen_ids):
        step = next((name for name, ids in turn.found_steps.items() if product_id in ids), None)
        if step is None or len(groups.get(step, [])) >= CHAT_PRODUCTS_PER_STEP:
            dropped.append(product_id)
            continue
        groups.setdefault(step, []).append(product_id)
    routine = turn.strategy.routine_constraints.mandatory_steps
    ordered = sorted(groups, key=lambda name: routine.index(name) if name in routine else len(routine))
    dropped += [i for name in ordered[CHAT_MAX_PRODUCT_STEPS:] for i in groups[name]]
    if dropped:
        print(f"[Loop] Product ids outside the searches or the limits of decision D3, dropped: {dropped}")
    return [
        ProductStep(step=name, title=ROUTINE_STEPS[name].title, products=[turn.found[i] for i in groups[name]])
        for name in ordered[:CHAT_MAX_PRODUCT_STEPS]
    ]


async def _finish(reply: ReplyArgs, turn: LoopTurn) -> AsyncGenerator[str, None]:
    ctx = turn.ctx
    harness.remember_guesses(ctx, reply.guesses, turn.records, turn.evidence_ids)
    harness.remember_facts(ctx, reply.facts, turn.records)
    if turn.metadata_patch:
        harness.remember_profile_updates(ctx, turn.metadata_patch, turn.profile_updates, turn.records)
    yield event("thesis", {
        "mode": reply.mode,
        "guesses": [{"cause": g.cause, "decision_state": g.decision_state} for g in reply.guesses],
    })

    if reply.mode in ("ask", "offer_choice"):
        question, options = reply.question, reply.options
        if reply.mode == "offer_choice":
            # Mrs Eve's words, from the behaviour manifest. The model wrote only the lead-in.
            question, options = ROUTINE_CHOICE_QUESTION, [ROUTINE_WITH_PRODUCTS_OPTION, ROUTINE_STEPS_ONLY_OPTION]
        async for piece in compose_response.run(
            compose_response.Input(mode="ask", lead_in=reply.lead_in, question=question, options=options), ctx,
        ):
            yield json.dumps(piece.as_event()) + "\n"
        # The guest has the question. The labels must be saved before the turn ends.
        await _settle_evidence(turn)
        return

    log_task = harness.start_saving_decision_state(
        ctx.user_id, ctx.session_id, turn.strategy.decision_state, turn.session_states,
    )
    groups = [] if turn.plan.product_exposure == "hidden" else _products_by_step(turn, reply.product_ids)
    handover = reply.handover.model_copy(update={"limits": reply.handover.limits + _defaults_used(ctx)})
    plan = turn.plan
    if not groups and not turn.is_follow_up:
        # No products on this turn: the routine steps only. Without this, the
        # writer can still name products, from the handover or from memory
        # (Mrs Eve, 9 December 2026: products only when the guest asks).
        plan = plan.model_copy(update={"product_exposure": "hidden", "cta_pressure": "none"})
    # Without products, the writer gets Mrs Eve's steps, so the reply still gives the routine.
    steps = step_titles(turn.strategy.routine_constraints.mandatory_steps) if plan.product_exposure == "hidden" else []

    text = ""
    async for piece in compose_response.run(compose_response.Input(
        strategy=turn.strategy, delivery_plan=plan, products_by_step=groups, routine_steps=steps, handover=handover,
    ), ctx):
        if piece.type == "content":
            text += piece.content or ""
        yield json.dumps(piece.as_event()) + "\n"

    # Show only the products the reply actually names.
    mentioned = mentioned_products([p for group in groups for p in group.products], text)
    if mentioned:
        yield event("products", [product_card(p) for p in mentioned])
    if not turn.is_follow_up or mentioned:
        harness.remember_advice(ctx, turn.strategy.decision_state, mentioned)
    if turn.email_request:
        harness.queue_chat_routine_email(ctx, turn.email_request, turn.found, mentioned)
    await log_task


# ---------------------------------------------------------------------------
# One turn
# ---------------------------------------------------------------------------

async def run_loop(ctx: TurnContext, recorder=None) -> AsyncGenerator[str, None]:
    deadline = time.monotonic() + FIRST_WORD_SECONDS
    yield event("status", "Analysing your situation...")
    turn = None
    try:
        turn = await _prepare(ctx, recorder)
        async for line in _decide(turn, deadline, recorder):
            yield line
    except Exception as error:
        # Nothing of the reply has gone to the guest yet, so the fixed plan can take the turn.
        reason = str(error) if isinstance(error, LoopFailed) else traceback.format_exc(limit=3)
        print(f"[Loop] The fixed plan takes the turn: {reason}")
        if recorder:
            recorder.note("fallback", reason)
        if turn:
            # The fixed plan runs its own detector, so the loop's saves finish first.
            await _settle_evidence(turn)
        async for line in run_fixed_plan(ctx, recorder):
            yield line
        return

    if recorder and turn.strategy:
        # The fixed plan notes its strategy too, so a record of either engine
        # gives the decision state of the turn.
        recorder.note("build_strategy", turn.strategy.model_dump())
    async for line in _finish(turn.reply, turn):
        yield line
    if recorder and turn.reply.mode == "offer_choice":
        # Set after the stream, because the clarification event sets "clarification".
        # The routine choice is not a question of the diagnosis (read.count_questions_in_a_row).
        recorder.status = ROUTINE_CHOICE_STATUS
