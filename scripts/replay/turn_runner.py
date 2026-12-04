"""Send one guest turn through the fixed plan and record it, with no Supabase writes.

replay_sessions.py (real chats) and run_scenarios.py (the scenario set) both
use it. The fixed plan normally saves the signals, the decision states and the
thesis answers to Supabase, so that the next turn can read them. MemoryStore
keeps them in memory instead.
"""
from __future__ import annotations

import contextlib
import io
import json
import uuid
from collections import defaultdict
from unittest.mock import patch

from app.chat.models import SIGNAL_NAMES, EnvironmentalContext, ProfileState, SituationRecord, TurnContext
from app.chat.situation import read, write
from app.chat.turn.fixed_plan import run_fixed_plan
from app.chat.turn.turn_record import TurnRecorder

# The advisor chat sends the last 10 messages as history (app/chat/turn/harness.py, load_chat).
HISTORY_LIMIT = 10


class MemoryStore:
    """Stands in for signal_events, decision_state_events and situation_records during a replay."""

    def __init__(self) -> None:
        self.signals: dict[str, set[str]] = defaultdict(set)
        self.states: dict[str, set[str]] = defaultdict(set)
        self.records: list[SituationRecord] = []

    def get_active_records(self, customer_id: str) -> list[SituationRecord]:
        return [r for r in self.records if r.customer_id == customer_id and r.status == "active"]

    def add_records(self, records: list[SituationRecord]) -> None:
        for record in records:
            self.records.append(record.model_copy(update={"id": str(uuid.uuid4())}))

    def supersede_records(self, old_ids: list[str], new_record: SituationRecord) -> None:
        self.add_records([new_record.model_copy(update={"supersedes_id": old_ids[-1]})])
        for i, record in enumerate(self.records):
            if record.id in old_ids:
                self.records[i] = record.model_copy(update={"status": "superseded"})

    def get_logged_signals(self, session_id: str) -> list[str]:
        return sorted(self.signals[session_id])

    def log_new_signals(self, user_id, session_id, detected, already_logged=None) -> list[str]:
        new = [k for k in SIGNAL_NAMES if detected.get(k) and k not in self.signals[session_id]]
        self.signals[session_id].update(new)
        return new

    def get_session_decision_states(self, session_id: str) -> set[str]:
        return set(self.states[session_id])

    def log_decision_state(self, user_id, session_id, decision_state, already_logged=None) -> None:
        if decision_state:
            self.states[session_id].add(decision_state)

    @contextlib.contextmanager
    def in_place_of_supabase(self):
        with patch.object(read, "get_logged_signals", self.get_logged_signals), \
             patch.object(write, "log_new_signals", self.log_new_signals), \
             patch.object(read, "get_session_decision_states", self.get_session_decision_states), \
             patch.object(write, "log_decision_state", self.log_decision_state), \
             patch.object(write, "save_answer", lambda *a, **k: None), \
             patch.object(read, "get_active_records", self.get_active_records), \
             patch.object(write, "add_records", self.add_records), \
             patch.object(write, "supersede_records", self.supersede_records):
            yield


async def run_turn(
    user_id: str,
    session_id: str,
    messages: list[dict],
    profile: ProfileState,
    env: EnvironmentalContext,
    shown: set[str],
) -> tuple[dict, str]:
    """Send one turn through the fixed plan. Return the turn record and the reply text.

    Call it inside MemoryStore().in_place_of_supabase(). `shown` collects the
    product ids that the turn shows, so a later turn of the same chat prefers
    new products, as live. Run the turns one at a time: the fixed plan prints a
    lot, and the stdout swap that hides it is not safe for parallel tasks.
    """
    recorder = TurnRecorder(user_id, session_id)
    reply = ""
    # A separate id keeps the in-memory pending question of a replay apart from
    # the session it copies.
    replay_id = f"replay-{session_id}"
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            ctx = TurnContext(user_id, replay_id, messages, profile, env, shown_product_ids=shown,
                              execution_id=recorder.execution_id)
            async for line in run_fixed_plan(ctx, recorder):
                event = json.loads(line)
                recorder.observe(event)
                if event.get("type") == "content":
                    reply += event.get("content", "")
                elif event.get("type") == "clarification":
                    reply = event["content"].get("question", "")
                elif event.get("type") == "products":
                    shown.update(p["id"] for p in event.get("content", []) if p.get("id"))
    except Exception as exc:  # noqa: BLE001 - one failed turn must not stop the replay
        recorder.observe({"type": "error", "content": f"{type(exc).__name__}: {exc}"})
    return recorder.finish(), reply


def decision_state(record: dict) -> str | None:
    """The decision state of a turn record, or None when the turn has none."""
    return next((a["output"].get("decision_state") for a in record["actions"]
                 if a["action_type"] == "build_strategy"), None)
