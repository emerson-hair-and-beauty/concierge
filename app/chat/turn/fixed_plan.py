"""The fixed plan: the chat's steps in one fixed order, built from the tools.

The order is the order of the pipeline before the rebuild: get_history and
detect_signals, build_strategy, generate_thesis, delivery_plan, search_products,
and compose_response. It is the control arm of the A/B test and the fallback of
the loop (docs/REBUILD_PLAN.md, sections 10 and 4.6). Every save goes through
the harness.

It yields one JSON event on each line. tests/turn/test_fixed_plan.py checks that
the events are the same as before the rebuild.
"""
import asyncio
import json
from dataclasses import replace
from typing import Any, AsyncGenerator

from app.chat.models import SIGNAL_NAMES, SessionSignal, TurnContext
from app.chat.tools.build_strategy import tool as build_strategy
from app.chat.tools.compose_response import tool as compose_response
from app.chat.tools.delivery_plan import tool as delivery_plan
from app.chat.tools.detect_signals import tool as detect_signals
from app.chat.tools.generate_thesis import thesis_reasoner
from app.chat.tools.generate_thesis import tool as generate_thesis
from app.chat.tools.generate_thesis.clarification_generator import generate_clarification
from app.chat.tools.get_history import tool as get_history
from app.chat.tools.search_products import tool as search_products
from app.chat.turn import harness
from app.chat.turn.product_cards import mentioned_products, product_card


def _event(kind: str, content: Any) -> str:
    return json.dumps({"type": kind, "content": content}) + "\n"


async def run_fixed_plan(ctx: TurnContext, recorder=None) -> AsyncGenerator[str, None]:
    # `recorder` (a turn_record.TurnRecorder) receives the facts that the stream
    # does not carry: the signals, the intent, the earlier states, and every
    # product that the search returned. The stream itself does not change.
    yield _event("status", "Analysing your situation...")

    # --- Steps 1 and 2: the memory of earlier turns, and the detectors ---
    # The memory reads run while the detectors call their models.
    history_task = asyncio.create_task(get_history.run(get_history.Input(), ctx))
    detection = await detect_signals.run(detect_signals.Input(), ctx)
    history = await history_task
    ctx = replace(ctx, env=history.env)
    signal_snapshot = await harness.remember_signals(
        ctx.user_id, ctx.session_id, detection.signals, history.prior_signals,
    )
    # The situation records of the guest, for the loop of phase 4b. They do not
    # change this turn: the fixed plan routes on the snapshot above.
    harness.remember_observations(ctx, detection.signals, detection.quotes, detection.corrections, history.situation)
    session_intent = detection.intent

    print(f"[Pipeline] signal={signal_snapshot} | intent={session_intent}")
    if recorder:
        recorder.note("detect_signals", {"signals": signal_snapshot, "intent": session_intent.model_dump()})

    # --- The old question gate: ask if we genuinely can't read the signal ---
    # It runs only when the thesis step is off (THESIS_CLARIFY=0).
    no_active_signals = not any(signal_snapshot.get(k) for k in SIGNAL_NAMES)
    low_confidence = signal_snapshot.get("confidence_score", 0) < 0.5
    if not thesis_reasoner.THESIS_CLARIFY and no_active_signals and low_confidence:
        print("[Pipeline] Inconclusive signals — generating clarification request")
        clarification = await generate_clarification(ctx.messages)
        yield _event("clarification", clarification.model_dump())
        return

    # --- Step 4: Mrs Eve's rules (code, instant) ---
    session_signal = SessionSignal(**{
        k: signal_snapshot[k]
        for k in SessionSignal.model_fields
        if k in signal_snapshot
    })
    delivered_states = history.prior_decision_states
    if recorder:
        recorder.note("read_history", {"prior_decision_states": sorted(delivered_states)})
    strategy = (await build_strategy.run(
        build_strategy.Input(signals=session_signal, intent=session_intent, prior_decision_states=delivered_states),
        ctx,
    )).strategy
    if recorder:
        # Noted here, not from the "strategy" event: a question turn ends before
        # that event, but the engine has already chosen a state.
        recorder.note("build_strategy", strategy.model_dump())

    harness.save_answer_to_last_question(ctx, strategy.decision_state, signal_snapshot)

    # --- Step 3: the thesis. The engine's path is the thesis. Ask one question that tests it ---
    if thesis_reasoner.THESIS_CLARIFY:
        thesis = await generate_thesis.run(generate_thesis.Input(decision_state=strategy.decision_state), ctx)
        if thesis.reasoning:
            yield _event("thesis", thesis.reasoning.model_dump(exclude_unset=True))
        if thesis.question:
            # No advice is given on this turn, so the state is not saved as delivered.
            harness.remember_question(ctx.session_id, thesis.reasoning, thesis.question)
            yield _event("clarification", thesis.question.model_dump())
            return

    log_task = harness.start_saving_decision_state(
        ctx.user_id, ctx.session_id, strategy.decision_state, delivered_states,
    )
    yield _event("strategy", strategy.model_dump())

    # --- Step 5: the JTE (code, instant) ---
    plan = (await delivery_plan.run(delivery_plan.Input(strategy=strategy), ctx)).plan
    yield _event("delivery_plan", plan.model_dump())

    # --- Step 6: the products, unless the plan hides them ---
    products = []
    if plan.product_exposure != "hidden":
        yield _event("status", "Finding relevant products...")
        found = await search_products.run(search_products.Input(strategy=strategy, signals=session_signal), ctx)
        products = found.products
        if recorder:
            recorder.note("search_products", [{"id": p.id, "name": p.metadata.name} for p in products])

    # --- Step 7: the reply (model, streamed) ---
    yield _event("status", "Composing response...")
    reply = ""
    async for piece in compose_response.run(
        compose_response.Input(strategy=strategy, delivery_plan=plan, products=products), ctx,
    ):
        if piece.type == "content":
            reply += piece.content or ""
        yield json.dumps(piece.as_event()) + "\n"

    # Show only the products the reply actually names, not every candidate.
    mentioned = mentioned_products(products, reply)
    if mentioned:
        yield _event("products", [product_card(p) for p in mentioned])

    harness.remember_advice(ctx, strategy.decision_state, mentioned)
    await log_task
