"""
What the session remembers between turns, saved in Supabase.

- Signals: each signal the guest showed in this session, saved once.
- Decision states: each decision state the engine served in this session, saved once.
- Thesis answers: each answer to a thesis question, also the answers the engine
  cannot use.

A failed read gives an empty memory, and a failed write never stops the chat.
"""
from datetime import datetime, timezone
from typing import Dict, List, Set

from app.core.resilience import safe_call
from app.core.supabase import get_supabase

SIGNAL_TABLE = "signal_events"
DECISION_STATE_TABLE = "decision_state_events"
THESIS_ANSWER_TABLE = "thesis_answers"


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------

def _get_logged_signals(session_id: str) -> List[str]:
    def _fetch() -> List[str]:
        supabase = get_supabase()
        response = (
            supabase.table(SIGNAL_TABLE)
            .select("signal_type")
            .eq("session_id", session_id)
            .execute()
        )
        return [row["signal_type"] for row in (response.data or [])]

    return safe_call(
        _fetch,
        fallback=[],
        source="signal_state._get_logged_signals",
        detail=(
            f"Cannot read prior signals for session={session_id!r}. The concierge "
            "will lose memory of anything the user mentioned in earlier turns — e.g. "
            "breakage mentioned once, then forgotten by the next message."
        ),
    )


def get_logged_signals(session_id: str) -> List[str]:
    return _get_logged_signals(session_id)


def log_new_signals(
    user_id: str,
    session_id: str,
    detected: Dict[str, bool],
    already_logged: List[str] | None = None,
) -> List[str]:
    """Save each signal in `detected` that is true and not saved yet.

    `detected` holds signal names only. The signal detector removes the other
    keys first, so this file does not need to know the signal names.
    """
    # Callers that already read the logged signals pass them in to skip a second read.
    if already_logged is None:
        already_logged = _get_logged_signals(session_id)

    def _write() -> List[str]:
        supabase = get_supabase()
        newly_logged = []
        for signal_type, is_present in detected.items():
            if is_present and signal_type not in already_logged:
                supabase.table(SIGNAL_TABLE).insert({
                    "user_id": user_id,
                    "session_id": session_id,
                    "signal_type": signal_type,
                    "first_detected_at": datetime.now(timezone.utc).isoformat(),
                }).execute()
                newly_logged.append(signal_type)
        return newly_logged

    return safe_call(
        _write,
        fallback=[],
        source="signal_state.log_new_signals",
        detail=(
            f"Could not persist newly detected signals for session={session_id!r}. "
            "They will not be remembered on the next turn."
        ),
    )


# ---------------------------------------------------------------------------
# Decision states
# ---------------------------------------------------------------------------

def _get_logged_states(session_id: str) -> List[str]:
    def _fetch() -> List[str]:
        supabase = get_supabase()
        response = (
            supabase.table(DECISION_STATE_TABLE)
            .select("decision_state")
            .eq("session_id", session_id)
            .execute()
        )
        return [row["decision_state"] for row in (response.data or [])]

    return safe_call(
        _fetch,
        fallback=[],
        source="decision_state_history._get_logged_states",
        detail=(
            f"Cannot read prior decision states for session={session_id!r}. "
            "Repeat-state suppression breaks this turn — e.g. climate_control_first "
            "may be served again instead of progressing to hold_and_definition_first."
        ),
    )


def log_decision_state(
    user_id: str,
    session_id: str,
    decision_state: str | None,
    already_logged: Set[str] | None = None,
) -> None:
    if not decision_state:
        return
    # Callers that already read the logged states pass them in to skip a second read.
    if already_logged is None:
        already_logged = set(_get_logged_states(session_id))
    if decision_state in already_logged:
        return

    def _write() -> None:
        supabase = get_supabase()
        supabase.table(DECISION_STATE_TABLE).insert({
            "user_id": user_id,
            "session_id": session_id,
            "decision_state": decision_state,
            "first_seen_at": datetime.now(timezone.utc).isoformat(),
        }).execute()

    safe_call(
        _write,
        fallback=None,
        source="decision_state_history.log_decision_state",
        detail=(
            f"Could not persist decision_state={decision_state!r} for session={session_id!r}. "
            "This turn's diagnosis will not be remembered on the next turn."
        ),
    )


def get_session_decision_states(session_id: str) -> Set[str]:
    return set(_get_logged_states(session_id))


# ---------------------------------------------------------------------------
# Thesis answers
#
# When the concierge asks a question, the question waits here in memory. On the
# next turn, the guest's message is the answer: one row goes to Supabase with the
# thesis, the question, the answer, and the engine path after the answer.
# path_changed is false when the answer did not move the engine. Those rows show
# which answers the engine has no signal or path for.
#
# The table lets the app add rows but not read them
# (see scripts/sql/create_thesis_answers.sql).
# ---------------------------------------------------------------------------

# The last question asked in each session, until the guest answers it.
_pending: Dict[str, Dict] = {}


def remember_question(session_id: str, reasoning: Dict, question: str, options: List[str]) -> None:
    _pending[session_id] = {
        "thesis": reasoning.get("thesis"),
        "rival": reasoning.get("rival"),
        "question": question,
        "options": options,
    }


def take_pending(session_id: str) -> Dict | None:
    """Return the question the guest answers on this turn, and forget it."""
    return _pending.pop(session_id, None)


def save_answer(
    user_id: str,
    session_id: str,
    pending: Dict,
    answer: str,
    path_after: str | None,
    signals_after: List[str],
) -> None:
    def _write() -> None:
        get_supabase().table(THESIS_ANSWER_TABLE).insert({
            "user_id": user_id,
            "session_id": session_id,
            "thesis": pending["thesis"],
            "rival": pending["rival"],
            "question": pending["question"],
            "options": pending["options"],
            "answer": answer,
            "path_after": path_after,
            "path_changed": path_after != pending["thesis"],
            "signals_after": signals_after,
        }, returning="minimal").execute()   # minimal: the app cannot read the table back

    safe_call(
        _write,
        fallback=None,
        source="thesis_answers.save_answer",
        detail=f"Could not save the answer to a thesis question for session={session_id!r}.",
    )
