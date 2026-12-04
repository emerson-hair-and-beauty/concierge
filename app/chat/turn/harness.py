"""The harness: the work that code does on every turn, whatever the engine.

docs/REBUILD_PLAN.md, section 4.5. The model cannot skip these steps, and the
tools never do them:

- load and save the chat messages,
- run the engine and stream its events, record the turn, and catch a failure,
- save the signals and merge them with the signals of earlier turns,
- save each label as a situation record, with the guest's words, and the advice,
- save the thesis questions and their answers, and the decision states.

Every save goes through app/chat/situation/write.py, the turn record, or the
chat messages table. A failed save never stops a reply.
"""
import asyncio
import json
import traceback
from collections import defaultdict
from typing import AsyncGenerator, Callable, Dict, List, Set

from app.chat.models import (
    SIGNAL_NAMES,
    ClarificationRequest,
    Product,
    SessionSignal,
    SituationRecord,
    TurnContext,
)
from app.chat.situation import read, write
from app.chat.tools.detect_signals import signal_detector
from app.chat.tools.detect_signals.tool import WINDOW
from app.chat.tools.generate_thesis.thesis_reasoner import ThesisReasoning
from app.chat.tools.get_history.profile import build_environment_context, build_profile, unknown_profile_fields
from app.chat.turn.turn_record import TurnRecorder, save_turn_in_background
from app.core.database import get_db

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
# reads the saved messages back from chat_messages.
_chat_cache: Dict[str, List[Dict[str, str]]] = defaultdict(list)

# The product ids already shown in each chat, so later turns show new products.
_shown_products: Dict[str, Set[str]] = defaultdict(set)


def load_chat(session_id: str, limit: int = 10) -> List[Dict[str, str]]:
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
    history = [{"role": r["role"], "content": r["message"]} for r in rows]
    _chat_cache[session_id] = history
    return list(history)


def _remember_message(session_id: str, role: str, content: str) -> None:
    _chat_cache[session_id].append({"role": role, "content": content})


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
    _remember_message(session_id, "user", message)
    messages = history + [{"role": "user", "content": message}]
    await asyncio.to_thread(_save_message, session_id, "user", message, user_id)
    return messages


async def stream_turn(
    user_id: str,
    session_id: str,
    messages: List[Dict[str, str]],
    engine: Callable[[TurnContext, TurnRecorder], AsyncGenerator[str, None]],
) -> AsyncGenerator[str, None]:
    """Run one turn through the engine, and stream its events to the website.

    It loads the curl profile, records the turn for the `executions` table, and
    saves the reply. The engine yields one JSON event on each line.
    """
    db = get_db()
    # The Supabase client blocks. Run it in a thread so other users are not held up.
    metadata = await asyncio.to_thread(db.get_user_metadata, user_id) or {}
    shown = _shown_products[session_id]
    recorder = TurnRecorder(user_id, session_id)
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

    full_reply = ""
    try:
        async for line in engine(ctx, recorder):
            event = json.loads(line)
            recorder.observe(event)
            if event.get("type") == "content":
                full_reply += event.get("content", "")
            elif event.get("type") == "clarification":
                # Save the question, so the next turn knows what the guest's answer refers to.
                full_reply = event["content"].get("question", "")
            elif event.get("type") == "products":
                shown.update(p["id"] for p in event.get("content", []) if p.get("id"))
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
        save_turn_in_background(recorder.finish())
        yield json.dumps({
            "type": "error",
            "content": "Something went wrong generating a response. Please try again.",
        }) + "\n"
        return

    save_turn_in_background(recorder.finish())

    if full_reply:
        _remember_message(session_id, "assistant", full_reply)
        await asyncio.to_thread(_save_message, session_id, "assistant", full_reply, user_id)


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

    The dashboard and the demo scripts use it. The fixed plan does the same steps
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

def _plain(text: str) -> str:
    """Text for a word-for-word check: lower case, straight quotes, single spaces."""
    for curly, straight in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"')):
        text = text.replace(curly, straight)
    return " ".join(text.lower().split())


def _words(quote: str) -> str:
    """The words of a quote, without the punctuation that the model adds at its ends."""
    return _plain(quote).strip(" .,!?;:'\"")


def _in_guest_words(quote: str, messages: List[Dict[str, str]]) -> bool:
    """True when the quote is in the guest's own messages, word for word."""
    said = _plain(" ".join(m.get("content") or "" for m in messages if m.get("role") == "user"))
    return bool(_words(quote)) and _words(quote) in said


def _save_label(ctx: TurnContext, label: str, value: bool, quote: str, active: List[SituationRecord]) -> None:
    if any(r.value == value and _words(r.quote or "") == _words(quote) for r in active):
        return   # the same words again: the detector reads each message on about 5 turns
    record = SituationRecord(
        customer_id=ctx.user_id,
        session_id=ctx.session_id,
        execution_id=ctx.execution_id,
        category="observation",
        field=label,
        value=value,
        content=f"The signal detector set {label} to {'true' if value else 'false'}.",
        quote=quote,
        source="detect_signals",
    )
    # A record with the other value is out of date now. The new record replaces it.
    replaced = [r.id for r in active if r.value != value and r.id]
    if replaced:
        _in_background(write.supersede_records, replaced, record)
    else:
        _in_background(write.add_records, [record])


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
    run in the background.
    """
    window = ctx.messages[-WINDOW:]
    active: Dict[str, List[SituationRecord]] = defaultdict(list)
    for record in records:
        if record.category == "observation" and record.field:
            active[record.field].append(record)

    for label in signal_detector.LABEL_NAMES:
        quote = quotes.get(label)
        if getattr(signals, label) and quote and _in_guest_words(quote, window):
            _save_label(ctx, label, True, quote, active[label])
    for label, quote in corrections.items():
        if label in signal_detector.LABEL_NAMES and _in_guest_words(quote, window):
            _save_label(ctx, label, False, quote, active[label])


def remember_advice(ctx: TurnContext, decision_state: str | None, products: List[Product]) -> None:
    """Save what the concierge advised on this turn, and the products that the reply named.

    An outcome is only useful when it is clear which advice it followed (docs/ROADMAP.md).
    """
    if not decision_state:
        return
    named = f", and named {', '.join(p.metadata.name for p in products)}" if products else ""
    _in_background(write.add_records, [SituationRecord(
        customer_id=ctx.user_id,
        session_id=ctx.session_id,
        execution_id=ctx.execution_id,
        category="advice",
        field="decision_state",
        value={"decision_state": decision_state, "product_ids": [p.id for p in products]},
        content=f"The concierge advised {decision_state}{named}.",
        source="harness",
    )])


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
