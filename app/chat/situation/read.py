"""Reads of what the concierge remembers about a guest.

Tools may import this module. Only the harness writes, through write.py.

- The situation records (`situation_records`): what the concierge knows about a
  guest across chats, each record with its category and its source
  (docs/REBUILD_PLAN.md, section 5). describe_situation() turns them into the
  text that the model reads.
- The session tables of the fixed plan: signal_events (each signal of a chat,
  saved once) and decision_state_events (each decision state of a chat, saved once).

A failed read gives an empty memory.
"""
from typing import Iterable, List, Optional, Set

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SituationRecord
from app.core.resilience import safe_call
from app.core.supabase import get_secret_supabase, get_supabase

RECORD_TABLE = "situation_records"
SIGNAL_TABLE = "signal_events"
DECISION_STATE_TABLE = "decision_state_events"


# ---------------------------------------------------------------------------
# The situation records
# ---------------------------------------------------------------------------

def get_active_records(customer_id: str) -> List[SituationRecord]:
    """The guest's records that are true now, oldest first.

    The records hold the guests' own words, so only the secret key can read them.
    """
    def _fetch() -> List[SituationRecord]:
        response = (
            get_secret_supabase().table(RECORD_TABLE)
            .select("*")
            .eq("customer_id", customer_id)
            .eq("status", "active")
            .order("created_at")
            .execute()
        )
        return [SituationRecord.model_validate(row) for row in (response.data or [])]

    return safe_call(
        _fetch,
        fallback=[],
        source="situation.read.get_active_records",
        detail=(
            f"Cannot read the situation records for customer={customer_id!r}. The "
            "concierge sees no memory of earlier chats on this turn."
        ),
    )


def _date(record: SituationRecord) -> str:
    return record.created_at.date().isoformat() if record.created_at else "this chat"


def _profile_lines(profile: ProfileState, unknown: Set[str]) -> List[str]:
    def shown(name: str, value) -> str:
        if name in unknown or value in (None, "", []):
            return "unknown"
        return ", ".join(value) if isinstance(value, list) else str(value)

    return [
        f"- texture: {shown('texture_type', profile.texture_type)}",
        f"- porosity: {shown('porosity', profile.porosity)}",
        f"- density: {shown('density', profile.density)}",
        f"- chemically treated (colour, relaxer, perm): {shown('chemical_treatment', profile.chemical_treatment)}",
        f"- scalp: {shown('scalp_state', profile.scalp_state)}",
        f"- how the hair reacts to humidity: {shown('humidity_response', profile.humidity_response)}",
        f"- hair goals: {shown('hair_goals', profile.hair_goals)}",
    ]


def _record_lines(records: Iterable[SituationRecord]) -> List[str]:
    lines = []
    for record in records:
        quote = f' — the guest: "{record.quote}"' if record.quote else ""
        lines.append(f"- {_date(record)}: {record.content}{quote}")
    return lines or ["- none"]


def describe_situation(
    records: List[SituationRecord],
    profile: ProfileState,
    unknown_profile_fields: Set[str],
    env: EnvironmentalContext,
    intent: Optional[SessionIntent] = None,
) -> str:
    """The situation as the model reads it, grouped by category (section 5.7).

    The groups keep apart what the guest said, what the code detected, what is
    only a guess, and what the concierge advised.
    """
    by_category = {}
    for record in records:
        by_category.setdefault(record.category, []).append(record)

    sections = [
        ("CURL PROFILE (the guest's quiz answers; \"unknown\" means the guest never gave it)",
         _profile_lines(profile, unknown_profile_fields)),
        ("WHAT THE GUEST TOLD US", _record_lines(by_category.get("user_reported_fact", []))),
        ("WHAT THE CODE DETECTED, with the guest's words", _record_lines(by_category.get("observation", []))),
        ("OPEN GUESSES (not established)", _record_lines(by_category.get("hypothesis", []))),
        ("PAST ADVICE", _record_lines(by_category.get("advice", []))),
    ]
    this_turn = [f"- hard water where they live: {'yes' if env.hard_water else 'unknown'}"]
    if env.humidity_level:
        this_turn.append(f"- humidity: {env.humidity_level}")
    if intent:
        this_turn.append(
            f"- intent: {intent.journey_state}, feels {intent.emotional_state}, friction {intent.friction_score}"
        )
    sections.append(("THIS TURN", this_turn))
    return "\n\n".join(f"{title}:\n" + "\n".join(lines) for title, lines in sections)


# ---------------------------------------------------------------------------
# The session tables of the fixed plan
# ---------------------------------------------------------------------------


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
