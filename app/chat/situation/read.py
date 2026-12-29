"""Reads of what the concierge remembers about a guest.

Tools may import this module. Only the harness writes, through write.py.

- The situation records (`situation_records`): what the concierge knows about a
  guest across chats, each record with its category and its source
  (docs/REBUILD_PLAN.md, section 5). describe_situation() turns them into the
  text that the model reads.
- The session tables of the fixed plan: signal_events (each signal of a chat,
  saved once) and decision_state_events (each decision state of a chat, saved once).
- The turn records (`executions`): how many questions in a row the concierge asked.
- The time of the chat: a break between two messages, which the models must see.

A failed read gives an empty memory.
"""
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set, Tuple

from app.chat.knowledge.blog import POST_ID_PREFIX
from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SituationRecord
from app.core.behaviour.limits import CHAT_BREAK_HOURS
from app.core.resilience import safe_call
from app.core.supabase import get_secret_supabase, get_supabase

RECORD_TABLE = "situation_records"
SIGNAL_TABLE = "signal_events"
DECISION_STATE_TABLE = "decision_state_events"
EXECUTION_TABLE = "executions"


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


def record_labels(records: List[SituationRecord]) -> Dict[str, str]:
    """The short label of each record ("R1", "R2", ...), and the record's id.

    The loop model reads the labels, not the ids, and names them in the guesses.
    The harness turns them back into ids. The label is the place of the record
    in the list, so describe_situation() and this function give the same labels.
    """
    return {f"R{n}": record.id for n, record in enumerate(records, start=1) if record.id}


def _record_lines(numbered: List[Tuple[str, SituationRecord]], labelled: bool, label_of: Dict[str, str]) -> List[str]:
    lines = []
    for label, record in numbered:
        prefix = f"[{label}] " if labelled else ""
        quote = f' — the guest: "{record.quote}"' if record.quote else ""
        # A guess rests on records (shown by their labels) and on blog posts (shown by their ids).
        rests_on = [
            label_of.get(i, i) for i in record.based_on if i in label_of or i.startswith(POST_ID_PREFIX)
        ] if labelled else []
        support = f" (rests on {', '.join(rests_on)})" if rests_on else ""
        lines.append(f"- {prefix}{_date(record)}: {record.content}{quote}{support}")
    return lines or ["- none"]


def describe_situation(
    records: List[SituationRecord],
    profile: ProfileState,
    unknown_profile_fields: Set[str],
    env: EnvironmentalContext,
    intent: Optional[SessionIntent] = None,
    labelled: bool = False,
) -> str:
    """The situation as the model reads it, grouped by category (section 5.7).

    The groups keep apart what the guest said, what the code detected, what is
    only a guess, and what the concierge advised. With `labelled`, each record
    starts with its label (record_labels()), and each guess names the labels of
    the records that it rests on. The loop model needs the labels; the detector
    does not.
    """
    label_of = {record_id: label for label, record_id in record_labels(records).items()}
    by_category: Dict[str, List[Tuple[str, SituationRecord]]] = {}
    for n, record in enumerate(records, start=1):
        by_category.setdefault(record.category, []).append((f"R{n}", record))

    def group(category: str) -> List[str]:
        return _record_lines(by_category.get(category, []), labelled, label_of)

    sections = [
        ("CURL PROFILE (the guest's quiz answers; \"unknown\" means the guest never gave it)",
         _profile_lines(profile, unknown_profile_fields)),
        ("WHAT THE GUEST TOLD US", group("user_reported_fact")),
        ("WHAT THE CODE DETECTED, with the guest's words", group("observation")),
        ("OPEN GUESSES (not established)", group("hypothesis")),
        ("PAST ADVICE", group("advice")),
    ]
    # The situation shows where the guest lives and the water there, both from
    # data (build_environment_context). The prompt names no country, so a value
    # the code does not know is left out instead of shown as "unknown": that
    # made the model ask about the water (live run, 5 December 2026).
    this_turn = []
    if env.country:
        this_turn.append(f"- lives in: {env.country}")
    if env.hard_water is not None:
        this_turn.append(f"- hard water where they live: {'yes' if env.hard_water else 'no'}")
    if env.humidity_level:
        this_turn.append(f"- humidity: {env.humidity_level}")
    if intent:
        this_turn.append(
            f"- intent: {intent.journey_state}, feels {intent.emotional_state}, friction {intent.friction_score}"
        )
    sections.append(("THIS TURN", this_turn or ["- nothing new"]))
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


# ---------------------------------------------------------------------------
# The turn records
# ---------------------------------------------------------------------------

# The statuses of two turns that ask the guest something, but not a question of
# the diagnosis: the check of the curl profile (app/chat/turn/profile_check.py)
# and the routine choice (app/chat/turn/loop.py). The count of questions in a row
# skips them. If it stopped at them, the guest's routine choice would let the
# loop ask another question before the routine (9 December 2026).
PROFILE_SUMMARY_STATUS = "profile_summary"
ROUTINE_CHOICE_STATUS = "routine_choice"
_NOT_A_QUESTION = {PROFILE_SUMMARY_STATUS, ROUTINE_CHOICE_STATUS}


def count_questions_in_a_row(session_id: str, look_back: int = 5) -> int:
    """How many of the newest turns of the chat asked the guest a question, in a row.

    The turn records hold it, so a restart does not reset the count
    (docs/REBUILD_PLAN.md, section 6.4). The publishable key can only add turn
    records, so the secret key reads them. The profile check and the routine
    choice are skipped: they neither count nor stop the count.
    """
    def _fetch() -> int:
        response = (
            get_secret_supabase().table(EXECUTION_TABLE)
            .select("status")
            .eq("session_id", session_id)
            .order("started_at", desc=True)
            .limit(look_back)
            .execute()
        )
        count = 0
        for row in response.data or []:
            status = row.get("status")
            if status in _NOT_A_QUESTION:
                continue
            if status != "clarification":
                break
            count += 1
        return count

    return safe_call(
        _fetch,
        fallback=0,
        source="situation.read.count_questions_in_a_row",
        detail=(
            f"Cannot read the turn records for session={session_id!r}. The loop counts "
            "0 questions in a row, so the concierge can ask again on this turn."
        ),
    )


# ---------------------------------------------------------------------------
# The time of the chat
# ---------------------------------------------------------------------------

def _time_of(message: Optional[Dict]) -> Optional[datetime]:
    """The time of a chat message, or None when it has none (a test, or a message from an older cache)."""
    at = (message or {}).get("at")
    if not at:
        return None
    try:
        moment = datetime.fromisoformat(str(at))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def break_note(previous: Optional[Dict], message: Dict) -> Optional[str]:
    """The line that marks a break before `message`, for example "(14 days later)", or None.

    A break is CHAT_BREAK_HOURS or more after the message before it. Without
    this line, the models read a chat as one sitting: on 29 December 2026 a
    reply treated an itchy scalp from 14 days before as today's fact.
    """
    earlier, later = _time_of(previous), _time_of(message)
    if earlier is None or later is None or later - earlier < timedelta(hours=CHAT_BREAK_HOURS):
        return None
    gap = later - earlier
    count, unit = (gap.days, "day") if gap.days >= 1 else (gap.seconds // 3600, "hour")
    return f"({count} {unit}{'' if count == 1 else 's'} later)"


def came_back_after_break(messages: List[Dict]) -> bool:
    """True when the newest message of the chat comes after a break."""
    return len(messages) >= 2 and break_note(messages[-2], messages[-1]) is not None
