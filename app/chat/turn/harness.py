"""The harness: the work that code does on every turn, whatever the engine.

docs/REBUILD_PLAN.md, section 4.5. The model cannot skip these steps, and the
tools never do them:

- load and save the chat messages,
- save the intake answers as facts, before the engine runs,
- run the engine and stream its events, record the turn, and catch a failure,
- save the signals and merge them with the signals of earlier turns,
- save each label as a situation record, with the guest's words, and the advice,
- save the loop model's guesses, and the facts that it quoted,
- save the thesis questions and their answers, and the decision states,
- run the word checks on the final reply and log the result,
- run the chat alerts after the signals are known.

Every save goes through app/chat/situation/write.py, the turn record, or the
chat messages table. A failed save never stops a reply.
"""
import asyncio
import json
import traceback
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Callable, Dict, List, Optional, Set, Tuple

from app.chat.models import (
    SIGNAL_NAMES,
    ClarificationRequest,
    Guess,
    Product,
    ReportedFact,
    SessionSignal,
    SituationRecord,
    TurnContext,
)
from app.chat.situation import read, write
from app.chat.tools.detect_signals import signal_detector
from app.chat.tools.detect_signals.tool import WINDOW
from app.chat.tools.generate_thesis.thesis_reasoner import ThesisReasoning
from app.chat.tools.get_history.profile import (
    build_environment_context,
    build_profile,
    curl_type_code,
    density_value,
    porosity_value,
    unknown_profile_fields,
)
from app.chat.turn.intake import Intake, intake_facts
from app.chat.turn.profile_check import profile_check_stream
from app.chat.turn.turn_record import TurnRecorder, save_turn_in_background
from app.core import voice_check
from app.core.behaviour.limits import CHAT_HISTORY
from app.core.catalogue import fetch_products_by_ids
from app.core.database import get_db
from app.core.text import plain, quote_in, words
from app.routine.email.renderer import payload_from_chat_advice
from app.routine.email.sender import send_routine_email
from app.tracking.alerts.chat_alerts import stream_chat_alerts
from app.tracking.telemetry.attribution import (
    record_chat_turn_telemetry_in_background,
    stamp_product_cards,
)

# Saves that the guest does not wait for. A reference stops the task being
# collected before it ends.
_background: set = set()


def _in_background(func: Callable, *args) -> None:
    task = asyncio.create_task(asyncio.to_thread(func, *args))
    _background.add(task)
    task.add_done_callback(_background.discard)


# ---------------------------------------------------------------------------
# The chat messages
# ---------------------------------------------------------------------------

# The chat history in memory. It belongs to this process, so a cold process
# reads the saved messages back from chat_messages. Each message has its role,
# its content, and its time ("at"), so the models can see a break in the chat
# (29 December 2026).
_chat_cache: Dict[str, List[Dict[str, str]]] = defaultdict(list)

# The product ids already shown in each chat, so later turns show new products.
_shown_products: Dict[str, Set[str]] = defaultdict(set)


def load_chat(session_id: str, limit: int = CHAT_HISTORY) -> List[Dict[str, str]]:
    """Return a copy of the last messages of the chat.

    A copy, not the cache itself: open_turn adds the new message to the cache
    and to its own list. With one shared list, the models got the first message
    of every chat twice (fixed 4 December 2026, tests/turn/test_harness.py).
    """
    history = _chat_cache.get(session_id, [])
    if history:
        return list(history[-limit:] if limit else history)
    # A cold process has no memory of this session. Read the saved transcript,
    # so a restart or a Render spin-down does not cost the guest their history.
    try:
        rows = get_db().get_chat_history(session_id, limit=limit)
    except Exception:
        rows = []
    history = [{"role": r["role"], "content": r["message"], "at": r.get("at")} for r in rows]
    _chat_cache[session_id] = history
    return list(history)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _remember_message(session_id: str, message: Dict[str, str]) -> None:
    _chat_cache[session_id].append(message)


def _save_message(session_id: str, role: str, content: str, user_id: str) -> None:
    """Save one message to chat_messages. A save failure must never break the
    reply, so this runs in a thread and swallows errors."""
    try:
        get_db().append_chat_message(session_id, role, content, user_id=user_id)
    except Exception as e:
        print(f"[AdvisorChat] Could not save {role} message for session {session_id}: {e}")


# ---------------------------------------------------------------------------
# One turn
# ---------------------------------------------------------------------------

async def open_turn(user_id: str, session_id: str, message: str) -> List[Dict[str, str]]:
    """Add the guest's message to the chat and save it. Return the messages of the turn.

    The message saves before the turn runs, so a crash during the stream still
    leaves a record of what the guest said.
    """
    history = load_chat(session_id)
    new_message = {"role": "user", "content": message, "at": _now()}
    _remember_message(session_id, dict(new_message))
    messages = history + [new_message]
    await asyncio.to_thread(_save_message, session_id, "user", message, user_id)
    return messages


def _turn_signals(recorder: TurnRecorder) -> Optional[Dict]:
    """The signal snapshot that the engine detected on this turn, or None if none ran."""
    return next(
        (
            a["output"].get("signals")
            for a in reversed(recorder.actions)
            if a.get("action_type") == "detect_signals" and isinstance(a.get("output"), dict)
        ),
        None,
    )


async def stream_turn(
    user_id: str,
    session_id: str,
    messages: List[Dict[str, str]],
    engine: Callable[[TurnContext, TurnRecorder], AsyncGenerator[str, None]],
    engine_name: str = "fixed",
    intake: Optional[Intake] = None,
    record_telemetry: bool = False,
) -> AsyncGenerator[str, None]:
    """Run one turn through the engine, and stream its events to the website.

    It loads the curl profile, saves the intake answers, records the turn for
    the `executions` table, and saves the reply. The engine yields one JSON
    event on each line.
    """
    db = get_db()
    # The recorder starts first, so the turn's times include the profile read.
    recorder = TurnRecorder(user_id, session_id, engine=engine_name)
    # The Supabase client blocks. Run it in a thread so other users are not held up.
    metadata = await asyncio.to_thread(db.get_user_metadata, user_id) or {}
    recorder.note("prepare_step", "load_profile")
    shown = _shown_products[session_id]
    ctx = TurnContext(
        user_id=user_id,
        session_id=session_id,
        messages=messages,
        profile=build_profile(metadata),
        env=build_environment_context(metadata),
        shown_product_ids=shown,
        unknown_profile_fields=unknown_profile_fields(metadata),
        execution_id=recorder.execution_id,
    )
    if intake:
        await save_intake(ctx, intake)

    turn_stream = profile_check_stream(ctx, metadata, intake, recorder) or engine(ctx, recorder)
    full_reply = ""
    shown_cards: List[Dict[str, Any]] = []
    try:
        async for line in turn_stream:
            event = json.loads(line)
            recorder.observe(event)
            if event.get("type") == "content":
                full_reply += event.get("content", "")
            elif event.get("type") == "clarification":
                # Save the question, so the next turn knows what the guest's answer refers to.
                full_reply = event["content"].get("question", "")
            elif event.get("type") == "products":
                cards = list(event.get("content") or [])
                shown.update(p["id"] for p in cards if p.get("id"))
                if record_telemetry and cards:
                    cards = stamp_product_cards(
                        cards,
                        user_id=user_id,
                        session_id=session_id,
                        execution_id=recorder.execution_id,
                        surface="advisor_chat",
                    )
                    line = json.dumps({**event, "content": cards}) + "\n"
                shown_cards.extend(cards)
            yield line
    except Exception:
        # The HTTP status is already 200 by the time any line has been
        # yielded (streaming has started), so a mid-stream failure here
        # cannot surface as a 5xx — it would otherwise just kill the
        # connection silently. Log the real cause server-side and send
        # the client one clean, parseable event instead.
        print(f"[AdvisorChat] Pipeline failed for session {session_id}:")
        print(traceback.format_exc())
        recorder.observe({"type": "error", "content": traceback.format_exc(limit=3)})
        finished_error = recorder.finish()
        save_turn_in_background(finished_error)
        if record_telemetry:
            record_chat_turn_telemetry_in_background(
                user_id=user_id,
                session_id=session_id,
                messages=messages,
                turn_record=finished_error,
                shown_cards=shown_cards,
                metadata=metadata,
            )
        yield json.dumps({
            "type": "error",
            "content": "Something went wrong generating a response. Please try again.",
        }) + "\n"
        return

    if full_reply:
        _remember_message(session_id, {"role": "assistant", "content": full_reply, "at": _now()})
        await asyncio.to_thread(_save_message, session_id, "assistant", full_reply, user_id)
        try:
            violations = [
                {"category": v["category"], "found": v["found"]}
                for v in voice_check.check(full_reply)
            ]
            recorder.note("voice_check", {"clean": not violations, "violations": violations})
            if violations:
                summary = ", ".join(f"{v['category']}:{v['found']}" for v in violations)
                print(f"[VoiceCheck] Session {session_id} broke voice rules: {summary}")
        except Exception as e:
            print(f"[AdvisorChat] Voice check failed for session {session_id}: {e}")

    # The guest already has the whole reply. If they leave while the alerts run,
    # the stream stops at a yield, and `finally` still saves the turn record.
    try:
        snapshot = _turn_signals(recorder)
        if snapshot is not None:
            try:
                async for alert_event in stream_chat_alerts(user_id, snapshot, metadata=metadata):
                    recorder.observe(alert_event)
                    yield json.dumps(alert_event) + "\n"
            except Exception as e:
                print(f"[AdvisorChat] Alerts failed for session {session_id}: {e}")
    finally:
        finished = recorder.finish()
        save_turn_in_background(finished)
        if record_telemetry:
            turn_messages = (
                messages + [{"role": "assistant", "content": full_reply}]
                if full_reply
                else messages
            )
            record_chat_turn_telemetry_in_background(
                user_id=user_id,
                session_id=session_id,
                messages=turn_messages,
                turn_record=finished,
                shown_cards=shown_cards,
                metadata=metadata,
            )


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------

async def remember_signals(user_id: str, session_id: str, detected: SessionSignal, prior: List[str]) -> Dict:
    """Save the signals that are new in this chat, and merge them with the earlier ones.

    Returns the snapshot: every signal of the chat so far, with the confidence,
    the quote and the facts of this turn.
    """
    # log_new_signals is additive: it only saves signals that are not on record.
    signals_only = {name: getattr(detected, name) for name in SIGNAL_NAMES}
    await asyncio.to_thread(write.log_new_signals, user_id, session_id, signals_only, prior)

    # The snapshot merges everything logged so far in this session with this
    # turn's detected signals. It is the same as a read after the write above,
    # without the extra read. If Supabase is unreachable, prior is empty (see
    # app/chat/situation/read.py), so an outage costs only memory of past turns,
    # not the current message too.
    snapshot = {k: k in prior or getattr(detected, k) for k in SIGNAL_NAMES}
    snapshot["confidence_score"] = detected.confidence_score
    snapshot["evidence_quote"] = detected.evidence_quote
    snapshot["fallback_used"] = detected.fallback_used
    # Causes live in the message window, not the session: the guest's words
    # must still name the cause for it to count on this turn.
    for fact in signal_detector.CONTEXT_FACT_NAMES:
        snapshot[fact] = getattr(detected, fact)
    return snapshot


async def process_session_signals(user_id: str, session_id: str, messages: List[Dict[str, str]]) -> Dict:
    """Detect the signals of the last messages, save the new ones, and return the snapshot.

    The demo scripts use it. The fixed plan does the same steps
    through the get_history and detect_signals tools.
    """
    # Read the signals of earlier turns while detection runs.
    detected, prior = await asyncio.gather(
        signal_detector.detect_signals(messages[-WINDOW:]),
        asyncio.to_thread(read.get_logged_signals, session_id),
    )
    return await remember_signals(user_id, session_id, SessionSignal.model_validate(detected), prior)


# ---------------------------------------------------------------------------
# The situation records (docs/REBUILD_PLAN.md, sections 5.1 and 5.6)
# ---------------------------------------------------------------------------

def _in_guest_words(quote: str, messages: List[Dict[str, str]]) -> bool:
    """True when the quote is in the guest's own messages, word for word."""
    return quote_in(quote, " ".join(m.get("content") or "" for m in messages if m.get("role") == "user"))


# A change to the records: the new record, and the ids of the records that it replaces.
_Change = Tuple[SituationRecord, List[str]]


def _record(ctx: TurnContext, **fields) -> SituationRecord:
    """A new record of this guest, this chat and this turn."""
    return SituationRecord(customer_id=ctx.user_id, session_id=ctx.session_id, execution_id=ctx.execution_id, **fields)


def _save_change(record: SituationRecord, replaced: List[str]) -> List[SituationRecord]:
    """Save one change. Return the saved record, with its id."""
    saved = write.supersede_records(replaced, record) if replaced else write.add_records([record])
    return saved or []


def _label_change(ctx: TurnContext, label: str, value: bool, quote: str, active: List[SituationRecord]) -> Optional[_Change]:
    if any(r.value == value and words(r.quote or "") == words(quote) for r in active):
        return None   # the same words again: the detector reads each message on about 5 turns
    record = _record(
        ctx,
        category="observation",
        field=label,
        value=value,
        content=f"The signal detector set {label} to {'true' if value else 'false'}.",
        quote=quote,
        source="detect_signals",
    )
    # A record with the other value is out of date now. The new record replaces it.
    return record, [r.id for r in active if r.value != value and r.id]


def _observation_changes(
    ctx: TurnContext,
    signals: SessionSignal,
    quotes: Dict[str, str],
    corrections: Dict[str, str],
    records: List[SituationRecord],
) -> List[_Change]:
    window = ctx.messages[-WINDOW:]
    active: Dict[str, List[SituationRecord]] = defaultdict(list)
    for record in records:
        if record.category == "observation" and record.field:
            active[record.field].append(record)

    changes = []
    for label in signal_detector.LABEL_NAMES:
        quote = quotes.get(label)
        if getattr(signals, label) and quote and _in_guest_words(quote, window):
            changes.append(_label_change(ctx, label, True, quote, active[label]))
    for label, quote in corrections.items():
        if label in signal_detector.LABEL_NAMES and _in_guest_words(quote, window):
            changes.append(_label_change(ctx, label, False, quote, active[label]))
    return [change for change in changes if change]


def remember_observations(
    ctx: TurnContext,
    signals: SessionSignal,
    quotes: Dict[str, str],
    corrections: Dict[str, str],
    records: List[SituationRecord],
) -> None:
    """Save each label of this turn as an observation, with the guest's words.

    A label is saved only when its quote is in the guest's own messages, word for
    word, so the detector cannot invent a fact. A correction saves the label as
    false. `records` are the guest's active records from get_history. The saves
    run in the background, because the fixed plan does not read them on this turn.
    """
    for change in _observation_changes(ctx, signals, quotes, corrections, records):
        _in_background(_save_change, *change)


async def save_observations_now(
    ctx: TurnContext,
    signals: SessionSignal,
    quotes: Dict[str, str],
    corrections: Dict[str, str],
    records: List[SituationRecord],
) -> List[SituationRecord]:
    """The same saves as remember_observations(), but the loop waits for them.

    Return the guest's active records after the saves. The loop model then sees
    this turn's labels as records, and a guess of this turn can rest on them.
    """
    changes = _observation_changes(ctx, signals, quotes, corrections, records)
    saved = await asyncio.gather(*(asyncio.to_thread(_save_change, *change) for change in changes))
    replaced = {record_id for _, ids in changes for record_id in ids}
    return [r for r in records if r.id not in replaced] + [r for batch in saved for r in batch]


def remember_guesses(
    ctx: TurnContext, guesses: List[Guess], records: List[SituationRecord], evidence_ids: Set[str] = frozenset(),
) -> None:
    """Save the loop model's guesses of this turn. They replace the guesses of the turn before.

    The model states again each guess that stays open (docs/REBUILD_PLAN.md,
    section 5.3). Each guess names what it rests on: the labels of the guest's
    records, and the ids of the blog posts that gave a finding on this turn (`evidence_ids`).
    Anything else is dropped. A turn without a guess keeps the old guesses. The
    save runs in the background.
    """
    if not guesses:
        return
    labels = read.record_labels(records)
    known = {**labels, **{post_id: post_id for post_id in evidence_ids}}
    new = []
    for guess in guesses:
        unknown = [name for name in guess.based_on if name not in known]
        if unknown:
            print(f"[Harness] A guess names records or posts that it cannot rest on, dropped: {unknown}")
        new.append(_record(
            ctx,
            category="hypothesis",
            value={"decision_state": guess.decision_state},
            content=f"Guess: {guess.cause} (decision state {guess.decision_state})",
            source="loop_model",
            based_on=[known[name] for name in guess.based_on if name in known],
        ))
    old = [r.id for r in records if r.category == "hypothesis" and r.id]
    _in_background(write.replace_records, old, new)


def remember_facts(ctx: TurnContext, facts: List[ReportedFact], records: List[SituationRecord]) -> None:
    """Save each fact that the guest told the loop model, with the guest's words (decision D10).

    A fact is saved only when its quote is in the guest's own messages, word for
    word, so a guess cannot become a fact. Code sets the category. A fact with
    the same value is saved once, and a new value replaces the old one. The
    saves run in the background.
    """
    window = ctx.messages[-WINDOW:]
    for fact in facts:
        if not _in_guest_words(fact.quote, window):
            print(f"[Harness] A fact quotes words that the guest did not say, dropped: {fact.field}={fact.value!r}")
            continue
        same_field = [r for r in records if r.category == "user_reported_fact" and r.field == fact.field]
        if any(plain(str(r.value)) == plain(fact.value) for r in same_field):
            continue
        record = _record(
            ctx,
            category="user_reported_fact",
            field=fact.field,
            value=fact.value,
            content=f"{fact.field.replace('_', ' ')}: {fact.value}",
            quote=fact.quote,
            source="loop_model",
        )
        _in_background(_save_change, record, [r.id for r in same_field if r.id])


def _profile_fact_pair(field: str, value: Any) -> Tuple[str, str]:
    """Map a `user_metadata` profile field to its `situation_records` fact field and value."""
    if field == "texture":
        code = curl_type_code(str(value))
        return ("texture_type", code) if code else ("texture", str(value))
    if field == "moisture_behaviour":
        porosity = porosity_value(str(value))
        return ("porosity", porosity) if porosity else ("moisture_behaviour", str(value))
    if field == "density":
        return "density", density_value(str(value)) or str(value)
    if field == "main_concern":
        return "main_concern", str(value)
    if field == "current_products":
        return "products_used", str(value)
    if isinstance(value, list):
        return field, ", ".join(str(item) for item in value)
    return field, str(value)


def remember_profile_updates(
    ctx: TurnContext,
    metadata_patch: Dict[str, Any],
    applied: List[Dict[str, Any]],
    records: List[SituationRecord],
) -> None:
    """Persist validated `update_curl_profile` changes to `user_metadata` and `situation_records`.

    Syncing `situation_records` supersedes any older `user_reported_fact` for the
    same field so `apply_reported_facts` cannot overwrite the new profile value
    on later turns. Both saves run in the background.
    """
    if metadata_patch:
        _in_background(write.update_user_metadata, ctx.user_id, dict(metadata_patch))

    for item in applied:
        fact_field, fact_value = _profile_fact_pair(item["field"], item["value"])
        same_field = [r for r in records if r.category == "user_reported_fact" and r.field == fact_field]
        if any(plain(str(r.value)) == plain(fact_value) for r in same_field):
            continue
        record = _record(
            ctx,
            category="user_reported_fact",
            field=fact_field,
            value=fact_value,
            content=f"{fact_field.replace('_', ' ')}: {fact_value}",
            quote=item["quote"],
            # The loop model gave the change through update_curl_profile. The
            # database allows only four sources (the check on `source` in
            # scripts/sql/create_situation_records.sql), so the record says loop_model.
            source="loop_model",
        )
        _in_background(_save_change, record, [r.id for r in same_field if r.id])


def remember_advice(ctx: TurnContext, decision_state: str | None, products: List[Product]) -> None:
    """Save what the concierge advised on this turn, and the products that the reply named.

    An outcome is only useful when it is clear which advice it followed (docs/ROADMAP.md).
    """
    if not decision_state:
        return
    named = f", and named {', '.join(p.metadata.name for p in products)}" if products else ""
    _in_background(write.add_records, [_record(
        ctx,
        category="advice",
        field="decision_state",
        value={"decision_state": decision_state, "product_ids": [p.id for p in products]},
        content=f"The concierge advised {decision_state}{named}.",
        source="harness",
    )])


async def _deliver_chat_routine_email(
    ctx: TurnContext,
    email_request: Dict[str, Any],
    known_products: Dict[str, Product],
    mentioned: List[Product],
) -> None:
    product_ids = list(email_request.get("product_ids") or [])
    if mentioned:
        resolved = list(mentioned)
    else:
        resolved = [known_products[pid] for pid in product_ids if pid in known_products]
        missing = [pid for pid in product_ids if pid not in known_products]
        if missing:
            try:
                raw_items = await fetch_products_by_ids(missing)
                resolved.extend(Product.model_validate(item) for item in raw_items)
            except Exception as err:
                print(f"[RoutineEmail] Could not fetch products {missing!r}: {err}")

    payload = payload_from_chat_advice(
        email=str(email_request["email"]),
        decision_state=str(email_request["decision_state"]),
        step_keys=list(email_request.get("step_keys") or []),
        products=resolved,
        profile=ctx.profile,
        unknown_profile_fields=ctx.unknown_profile_fields,
        user_id=ctx.user_id,
        session_id=ctx.session_id,
        execution_id=ctx.execution_id,
    )
    await asyncio.to_thread(send_routine_email, payload)


def queue_chat_routine_email(
    ctx: TurnContext,
    email_request: Dict[str, Any],
    known_products: Dict[str, Product],
    mentioned: Optional[List[Product]] = None,
) -> None:
    """Deliver a validated `email_routine` request via Resend in the background."""
    task = asyncio.create_task(
        _deliver_chat_routine_email(ctx, dict(email_request), dict(known_products), list(mentioned or []))
    )
    _background.add(task)
    task.add_done_callback(_background.discard)


# ---------------------------------------------------------------------------
# The intake (app/chat/turn/intake.py)
# ---------------------------------------------------------------------------

async def save_intake(ctx: TurnContext, intake: Intake) -> None:
    """Save the intake answers as facts of this turn.

    The saves finish before the engine runs, so the loop reads the facts in the
    situation. A new answer replaces an earlier fact of the same field, also a
    fact from an earlier chat.
    """
    facts = intake_facts(intake)
    if not facts:
        return
    active = await asyncio.to_thread(read.get_active_records, ctx.user_id)
    changes = []
    for fact in facts:
        record = _record(ctx, category="user_reported_fact", source="harness", **fact.model_dump())
        replaced = [r.id for r in active if r.category == "user_reported_fact" and r.field == fact.field and r.id]
        changes.append((record, replaced))
    await asyncio.gather(*(asyncio.to_thread(_save_change, *change) for change in changes))


# ---------------------------------------------------------------------------
# Thesis questions and decision states
# ---------------------------------------------------------------------------

def remember_question(session_id: str, reasoning: ThesisReasoning, question: ClarificationRequest) -> None:
    """Keep the question until the guest answers it on the next turn."""
    write.remember_question(
        session_id, reasoning.model_dump(), question.question, [o.label for o in question.options],
    )


def save_answer_to_last_question(ctx: TurnContext, path_after: str | None, snapshot: Dict) -> None:
    """Save the guest's answer to the last thesis question, also when the engine cannot use it.

    The save runs in the background, so the guest does not wait for it.
    """
    pending = write.take_pending(ctx.session_id)
    if pending and ctx.messages:
        _in_background(
            write.save_answer, ctx.user_id, ctx.session_id, pending,
            ctx.messages[-1].get("content", ""), path_after,
            [k for k in SIGNAL_NAMES if snapshot.get(k)],
        )


def start_saving_decision_state(
    user_id: str, session_id: str, decision_state: str | None, delivered_states: List[str],
) -> asyncio.Task:
    """Save the state while the products and the reply are prepared.

    The caller waits for the task before the turn ends, so the next turn can read it.
    """
    return asyncio.create_task(asyncio.to_thread(
        write.log_decision_state, user_id, session_id, decision_state, set(delivered_states),
    ))
