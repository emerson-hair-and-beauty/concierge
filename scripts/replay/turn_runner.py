"""Send one guest turn through an engine and record it, with no Supabase writes.

replay_sessions.py (real chats), run_scenarios.py (the scenario set) and
compare_engines.py (both engines on the scenario set) use it. The engines
normally save the signals, the decision states, the thesis answers and the
situation records to Supabase, so that the next turn can read them.
MemoryStore keeps them in memory instead.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from unittest.mock import patch

from app.chat.models import SIGNAL_NAMES, EnvironmentalContext, ProfileState, SituationRecord, TurnContext
from app.chat.route import ENGINES
from app.chat.situation import read, write
from app.chat.turn.turn_record import TurnRecorder
from app.core.behaviour.limits import CHAT_HISTORY

# The advisor chat sends the last CHAT_HISTORY messages as history (app/chat/turn/harness.py, load_chat).
HISTORY_LIMIT = CHAT_HISTORY


class MemoryStore:
    """Stands in for signal_events, decision_state_events, situation_records and the
    turn records during a replay."""

    def __init__(self) -> None:
        self.signals: dict[str, set[str]] = defaultdict(set)
        self.states: dict[str, set[str]] = defaultdict(set)
        self.records: list[SituationRecord] = []
        # The status of each turn of a chat, oldest first, for the question count of the loop.
        self.turn_statuses: dict[str, list[str]] = defaultdict(list)

    def get_active_records(self, customer_id: str) -> list[SituationRecord]:
        return [r for r in self.records if r.customer_id == customer_id and r.status == "active"]

    def add_records(self, records: list[SituationRecord]) -> list[SituationRecord]:
        # Like the database, give each record an id and a time, and return the saved records.
        saved = [r.model_copy(update={"id": str(uuid.uuid4()), "created_at": datetime.now(timezone.utc)})
                 for r in records]
        self.records.extend(saved)
        return saved

    def _mark_superseded(self, old_ids: list[str]) -> None:
        for i, record in enumerate(self.records):
            if record.id in old_ids:
                self.records[i] = record.model_copy(update={"status": "superseded"})

    def supersede_records(self, old_ids: list[str], new_record: SituationRecord) -> list[SituationRecord]:
        saved = self.add_records([new_record.model_copy(update={"supersedes_id": old_ids[-1]})])
        self._mark_superseded(old_ids)
        return saved

    def replace_records(self, old_ids: list[str], new_records: list[SituationRecord]) -> list[SituationRecord]:
        saved = self.add_records(new_records)
        self._mark_superseded(old_ids)
        return saved

    def record_turn(self, session_id: str, status: str) -> None:
        """Keep the status of a finished turn, as the `executions` table would."""
        self.turn_statuses[session_id].append(status)

    def count_questions_in_a_row(self, session_id: str, look_back: int = 5) -> int:
        count = 0
        for status in reversed(self.turn_statuses[session_id][-look_back:]):
            if status != "clarification":
                break
            count += 1
        return count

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
             patch.object(read, "count_questions_in_a_row", self.count_questions_in_a_row), \
             patch.object(write, "add_records", self.add_records), \
             patch.object(write, "supersede_records", self.supersede_records), \
             patch.object(write, "replace_records", self.replace_records):
            yield


async def run_turn(
    user_id: str,
    session_id: str,
    messages: list[dict],
    profile: ProfileState,
    env: EnvironmentalContext,
    shown: set[str],
    engine: str = "fixed",
    store: MemoryStore | None = None,
) -> tuple[dict, str]:
    """Send one turn through an engine ("fixed" or "loop"). Return the turn record and the reply text.

    Call it inside MemoryStore().in_place_of_supabase(). `shown` collects the
    product ids that the turn shows, so a later turn of the same chat prefers
    new products, as live. Give `store` when the chat has more turns: it keeps
    the status of each turn, for the question count of the loop. Run the turns
    one at a time: the engines print a lot, and the stdout swap that hides it is
    not safe for parallel tasks.
    """
    recorder = TurnRecorder(user_id, session_id, engine=engine)
    reply = ""
    # A separate id keeps the in-memory pending question of a replay apart from
    # the session it copies.
    replay_id = f"replay-{session_id}"
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            ctx = TurnContext(user_id, replay_id, messages, profile, env, shown_product_ids=shown,
                              execution_id=recorder.execution_id)
            async for line in ENGINES[engine](ctx, recorder):
                event = json.loads(line)
                recorder.observe(event)
                if event.get("type") == "content":
                    reply += event.get("content", "")
                elif event.get("type") == "clarification":
                    reply = event["content"].get("question", "")
                elif event.get("type") == "products":
                    shown.update(p["id"] for p in event.get("content", []) if p.get("id"))
            # The harness saves in the background. The next turn must read those saves.
            await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()],
                                 return_exceptions=True)
    except Exception as exc:  # noqa: BLE001 - one failed turn must not stop the replay
        recorder.observe({"type": "error", "content": f"{type(exc).__name__}: {exc}"})
    record = recorder.finish()
    if store is not None:
        store.record_turn(replay_id, record["status"])
    return record, reply


def decision_state(record: dict) -> str | None:
    """The decision state of a turn record, or None when the turn has none."""
    return next((a["output"].get("decision_state") for a in record["actions"]
                 if a["action_type"] == "build_strategy"), None)
