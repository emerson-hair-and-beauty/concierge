"""Writes of what the concierge remembers about a guest.

Only the harness (app/chat/turn/harness.py) imports this module. A tool never
writes to the database (docs/REBUILD_PLAN.md, section 8.2).

- Situation records: rows are only added. A correction adds a new record and
  marks the old one superseded; the old one stays.
- Signals: each signal that the guest showed in a chat, saved once.
- Decision states: each decision state that the engine served in a chat, saved once.
- Thesis answers: each answer to a thesis question, also the answers that the
  engine cannot use.

A failed write never stops the chat.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from app.chat.models import SituationRecord
from app.chat.situation import read
from app.core.resilience import safe_call
from app.core.supabase import get_secret_supabase, get_supabase

THESIS_ANSWER_TABLE = "thesis_answers"


# ---------------------------------------------------------------------------
# Situation records
# ---------------------------------------------------------------------------

# The situation records hold the guests' own words, so they use the secret key
# (scripts/sql/create_situation_records.sql). The session tables below use the
# publishable key, as before.

def _row(record: SituationRecord) -> Dict:
    # The database sets the id and the time.
    return record.model_dump(mode="json", exclude_none=True, exclude={"id", "created_at"})


def _insert(client, rows) -> List[SituationRecord]:
    """Add the rows, and return them as the database saved them, with their ids.

    The loop needs the ids at once: a guess of the same turn can rest on these records.
    """
    response = client.table(read.RECORD_TABLE).insert(rows).execute()
    return [SituationRecord.model_validate(row) for row in (response.data or [])]


def _mark_superseded(client, old_ids: List[str]) -> None:
    client.table(read.RECORD_TABLE).update({"status": "superseded"}, returning="minimal").in_("id", old_ids).execute()


def add_records(records: List[SituationRecord]) -> List[SituationRecord]:
    """Add the records. Return the saved records, or an empty list when the save fails."""
    if not records:
        return []
    return safe_call(
        lambda: _insert(get_secret_supabase(), [_row(r) for r in records]),
        fallback=[],
        source="situation.write.add_records",
        detail=f"Could not save {len(records)} situation records for customer={records[0].customer_id!r}.",
    )


def supersede_records(old_ids: List[str], new_record: SituationRecord) -> List[SituationRecord]:
    """Add the new record, then mark the old ones superseded. The old records stay.

    The new record points to the newest of the old ones. Return the saved record.
    """
    def _write() -> List[SituationRecord]:
        client = get_secret_supabase()
        saved = _insert(client, _row(new_record.model_copy(update={"supersedes_id": old_ids[-1]})))
        _mark_superseded(client, old_ids)
        return saved

    return safe_call(
        _write,
        fallback=[],
        source="situation.write.supersede_records",
        detail=f"Could not supersede situation records {old_ids!r} for customer={new_record.customer_id!r}.",
    )


def replace_records(old_ids: List[str], new_records: List[SituationRecord]) -> List[SituationRecord]:
    """Add a new set of records in place of an old set, for example this turn's guesses.

    No new record points to one old record, because the set replaces the set
    (docs/REBUILD_PLAN.md, section 5.3). Return the saved records.
    """
    if not new_records:
        return []

    def _write() -> List[SituationRecord]:
        client = get_secret_supabase()
        saved = _insert(client, [_row(r) for r in new_records])
        if old_ids:
            _mark_superseded(client, old_ids)
        return saved

    return safe_call(
        _write,
        fallback=[],
        source="situation.write.replace_records",
        detail=f"Could not replace situation records {old_ids!r} for customer={new_records[0].customer_id!r}.",
    )


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------

def log_new_signals(
    user_id: str,
    session_id: str,
    detected: Dict[str, bool],
    already_logged: List[str] | None = None,
) -> List[str]:
    """Save each signal in `detected` that is true and not saved yet.

    `detected` holds signal names only. The harness removes the other keys
    first, so this file does not need to know the signal names.
    """
    # Callers that already read the logged signals pass them in to skip a second read.
    if already_logged is None:
        already_logged = read.get_logged_signals(session_id)

    def _write() -> List[str]:
        supabase = get_supabase()
        newly_logged = []
        for signal_type, is_present in detected.items():
            if is_present and signal_type not in already_logged:
                supabase.table(read.SIGNAL_TABLE).insert({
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
        already_logged = read.get_session_decision_states(session_id)
    if decision_state in already_logged:
        return

    def _write() -> None:
        supabase = get_supabase()
        supabase.table(read.DECISION_STATE_TABLE).insert({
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


# ---------------------------------------------------------------------------
# Curl profile updates in user_metadata
# ---------------------------------------------------------------------------

USER_METADATA_TABLE = "user_metadata"


def update_user_metadata(user_id: str, patch: Dict[str, Any]) -> bool:
    """Save the curl profile changes that update_curl_profile accepted to `user_metadata`.

    The upsert changes only the fields in `patch`. The website's profile builder
    saves the same columns with the same option texts. Returns False when the
    save failed.
    """
    if not patch:
        return True

    def _upsert() -> bool:
        get_supabase().table(USER_METADATA_TABLE).upsert(
            {"user_id": user_id, **patch}, on_conflict="user_id",
        ).execute()
        return True

    return safe_call(
        _upsert,
        fallback=False,
        source="situation.write.update_user_metadata",
        detail=f"Could not save the curl profile changes {sorted(patch)!r} for user={user_id!r}.",
    )
