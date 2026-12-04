"""Reads of what the concierge remembers about a guest.

Tools may import this module. Only the harness writes, through write.py.

Today the memory is two session tables:
- signal_events: each signal that the guest showed in a chat, saved once.
- decision_state_events: each decision state that the engine served in a chat,
  saved once.

Phase 4a of the rebuild adds the situation records here
(docs/REBUILD_PLAN.md, section 5). A failed read gives an empty memory.
"""
from typing import List, Set

from app.core.resilience import safe_call
from app.core.supabase import get_supabase

SIGNAL_TABLE = "signal_events"
DECISION_STATE_TABLE = "decision_state_events"


def get_logged_signals(session_id: str) -> List[str]:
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


def get_session_decision_states(session_id: str) -> Set[str]:
    def _fetch() -> List[str]:
        supabase = get_supabase()
        response = (
            supabase.table(DECISION_STATE_TABLE)
            .select("decision_state")
            .eq("session_id", session_id)
            .execute()
        )
        return [row["decision_state"] for row in (response.data or [])]

    return set(safe_call(
        _fetch,
        fallback=[],
        source="decision_state_history._get_logged_states",
        detail=(
            f"Cannot read prior decision states for session={session_id!r}. "
            "Repeat-state suppression breaks this turn — e.g. climate_control_first "
            "may be served again instead of progressing to hold_and_definition_first."
        ),
    ))
