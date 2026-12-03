import asyncio
import json
from typing import AsyncGenerator, Dict, List

from app.concierge.models import (
    ProfileState,
    EnvironmentalContext,
    ResponseComposerInput,
)
from app.concierge.tools.detect_signals.session_signal_service import process_session_signals
from app.concierge.tools.detect_signals.session_intent_service import process_session_intent
from app.concierge.tools.build_strategy.decision_engine import build_strategy_payload
from app.concierge.tools.get_history.decision_state_events import (
    get_session_decision_states,
    log_decision_state,
)
from app.concierge.product_cards import mentioned_products, product_card
from app.concierge.tools.search_products.search import fetch_candidate_products
from app.concierge.tools.delivery_plan.jte import resolve_delivery_plan
from app.concierge.tools.compose_response.response_composer import compose_response
from app.concierge.tools.generate_thesis.clarification_generator import generate_clarification
from app.concierge.tools.detect_signals.signal_detector import SIGNAL_NAMES
from app.concierge.tools.get_history import thesis_answers
from app.concierge.tools.generate_thesis import thesis_reasoner

# Background saves that the guest does not wait for.
_background: set = set()


async def run_concierge_pipeline(
    user_id: str,
    session_id: str,
    messages: List[Dict[str, str]],
    profile: ProfileState,
    env: EnvironmentalContext,
    conversation_summary: str | None = None,
    shown_product_ids: set = None,
    recorder=None,
) -> AsyncGenerator:
    # `recorder` (a turn_record.TurnRecorder) receives the facts that the stream
    # does not carry: the signals, the intent, the earlier states, and every
    # product that the search returned. The stream itself does not change.

    # --- Phase 1: Run all input services in parallel ---
    yield json.dumps({"type": "status", "content": "Analysing your situation..."}) + "\n"

    # Read the decision states of earlier turns now, while the model calls run.
    states_task = asyncio.create_task(asyncio.to_thread(get_session_decision_states, session_id))
    signal_task = process_session_signals(user_id, session_id, messages)
    intent_task = process_session_intent(messages)

    signal_snapshot, session_intent = await asyncio.gather(signal_task, intent_task)

    print(f"[Pipeline] signal={signal_snapshot} | intent={session_intent}")
    if recorder:
        recorder.note("detect_signals", {"signals": signal_snapshot, "intent": session_intent.model_dump()})

    # --- Clarification gate: ask if we genuinely can't read the signal ---
    # The thesis step replaces this gate when it is on.
    no_active_signals = not any(signal_snapshot.get(k) for k in SIGNAL_NAMES)
    low_confidence = signal_snapshot.get("confidence_score", 0) < 0.5
    if not thesis_reasoner.THESIS_CLARIFY and no_active_signals and low_confidence:
        print("[Pipeline] Inconclusive signals — generating clarification request")
        clarification = await generate_clarification(messages)
        yield json.dumps({
            "type": "clarification",
            "content": clarification.model_dump(),
        }) + "\n"
        return

    # --- Phase 2: Decision Engine (pure rules, instant) ---
    from app.concierge.models import SessionSignal
    session_signal = SessionSignal(**{
        k: signal_snapshot[k]
        for k in SessionSignal.model_fields
        if k in signal_snapshot
    })

    delivered_states = await states_task
    if recorder:
        recorder.note("read_history", {"prior_decision_states": sorted(delivered_states)})
    strategy_payload = build_strategy_payload(profile, session_signal, env, session_intent, frozenset(delivered_states))
    if recorder:
        # Noted here, not from the "strategy" event: a question turn ends before
        # that event, but the engine has already chosen a state.
        recorder.note("build_strategy", strategy_payload.model_dump())

    # Save the guest's answer to the last thesis question, also when the engine cannot use it.
    pending = thesis_answers.take_pending(session_id)
    if pending and messages:
        # The save runs in the background, so the guest does not wait for it.
        task = asyncio.create_task(asyncio.to_thread(
            thesis_answers.save_answer, user_id, session_id, pending,
            messages[-1].get("content", ""), strategy_payload.decision_state,
            [k for k in SIGNAL_NAMES if signal_snapshot.get(k)],
        ))
        _background.add(task)               # keep a reference until the save ends
        task.add_done_callback(_background.discard)

    # --- Thesis gate: the engine's path is the thesis. Ask one question that tests it ---
    if thesis_reasoner.THESIS_CLARIFY:
        reasoning, question = await thesis_reasoner.run_thesis_step(
            session_id, messages, profile, env, strategy_payload.decision_state,
        )
        if reasoning:
            yield json.dumps({"type": "thesis", "content": reasoning}) + "\n"
        if question:
            # No advice is given on this turn, so the state is not saved as delivered.
            thesis_answers.remember_question(
                session_id, reasoning, question.question, [o.label for o in question.options],
            )
            yield json.dumps({"type": "clarification", "content": question.model_dump()}) + "\n"
            return

    # Save the state while the products and the reply are prepared. The pipeline
    # waits for the save before it ends, so the next turn can read it.
    log_task = asyncio.create_task(asyncio.to_thread(
        log_decision_state, user_id, session_id, strategy_payload.decision_state, delivered_states,
    ))
    yield json.dumps({
        "type": "strategy",
        "content": strategy_payload.model_dump(),
    }) + "\n"

    # --- Phase 3: JTE (pure rules, instant) ---
    delivery_plan = resolve_delivery_plan(strategy_payload.jte_input, strategy_payload.decision_state)
    yield json.dumps({
        "type": "delivery_plan",
        "content": delivery_plan.model_dump(),
    }) + "\n"

    # --- Phase 4: Fetch products (skip if hidden) ---
    candidate_products = []
    if delivery_plan.product_exposure != "hidden":
        yield json.dumps({"type": "status", "content": "Finding relevant products..."}) + "\n"
        candidate_products = await fetch_candidate_products(strategy_payload, session_signal=session_signal, shown_product_ids=shown_product_ids or set(), messages=messages)
        if recorder:
            recorder.note("search_products", [
                {"id": p.get("id"), "name": (p.get("metadata") or {}).get("name")}
                for p in candidate_products
            ])

    # --- Phase 5: Response Composer (LLM call, streamed) ---
    yield json.dumps({"type": "status", "content": "Composing response..."}) + "\n"

    composer_input = ResponseComposerInput(
        strategy_payload=strategy_payload,
        jte_delivery_plan=delivery_plan,
        profile_state=profile,
        env=env,
        candidate_products=candidate_products,
        recent_messages=messages[-6:],
        conversation_summary=conversation_summary,
    )

    reply = ""
    async for chunk in compose_response(composer_input):
        if chunk.get("type") == "content":
            reply += chunk.get("content", "")
        yield json.dumps(chunk) + "\n"

    # Show only the products the reply actually names, not every candidate.
    mentioned = mentioned_products(candidate_products, reply)
    if mentioned:
        yield json.dumps({
            "type": "products",
            "content": [product_card(p) for p in mentioned],
        }) + "\n"

    await log_task
