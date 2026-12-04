"""Send one guest turn through today's pipeline and record it, with no Supabase writes.

replay_sessions.py (real chats) and run_scenarios.py (the scenario set) both
use it. The pipeline normally saves the signals, the decision states and the
thesis answers to Supabase, so that the next turn can read them. MemoryStore
keeps them in memory instead.
"""
from __future__ import annotations

import contextlib
import io
import json
from collections import defaultdict
from unittest.mock import patch

from app.chat import pipeline
from app.chat.models import EnvironmentalContext, ProfileState
from app.chat.tools.detect_signals import signal_detector
from app.chat.tools.detect_signals.signal_detector import SIGNAL_NAMES
from app.chat.tools.get_history import session_memory
from app.chat.turn_record import TurnRecorder

# The advisor chat sends the last 10 messages as history (app/chat/route.py, _get_history).
HISTORY_LIMIT = 10


class MemoryStore:
    """Stands in for signal_events and decision_state_events during a replay."""

    def __init__(self) -> None:
        self.signals: dict[str, set[str]] = defaultdict(set)
        self.states: dict[str, set[str]] = defaultdict(set)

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
        with patch.object(signal_detector, "get_logged_signals", self.get_logged_signals), \
             patch.object(signal_detector, "log_new_signals", self.log_new_signals), \
             patch.object(pipeline, "get_session_decision_states", self.get_session_decision_states), \
             patch.object(pipeline, "log_decision_state", self.log_decision_state), \
             patch.object(session_memory, "save_answer", lambda *a, **k: None):
            yield


async def run_turn(
    user_id: str,
    session_id: str,
    messages: list[dict],
    profile: ProfileState,
    env: EnvironmentalContext,
    shown: set[str],
) -> tuple[dict, str]:
    """Send one turn through the pipeline. Return the turn record and the reply text.

    Call it inside MemoryStore().in_place_of_supabase(). `shown` collects the
    product ids that the turn shows, so a later turn of the same chat prefers
    new products, as live. Run the turns one at a time: the pipeline prints a
    lot, and the stdout swap that hides it is not safe for parallel tasks.
    """
    recorder = TurnRecorder(user_id, session_id)
    reply = ""
    # A separate id keeps the in-memory pending question of a replay apart from
    # the session it copies.
    replay_id = f"replay-{session_id}"
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            async for line in pipeline.run_concierge_pipeline(
                user_id, replay_id, messages, profile, env,
                shown_product_ids=shown, recorder=recorder,
            ):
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
