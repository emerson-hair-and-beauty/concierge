"""One record for each chat turn: what the pipeline decided, and how long it took.

The advisor chat saves each record to the `executions` table
(scripts/sql/create_executions.sql). scripts/replay/replay_sessions.py writes the same records
to a file. Both use TurnRecorder, so a live turn and a replayed turn can be
compared field by field.

The table and its fields follow the Execution entity of the design
(docs/REBUILD_PLAN.md, section 5.2). Each step of the turn is one item in
`actions`, which stands in for the InvestigationAction entity for now.

The record holds no message text. The text is already in chat_messages.

A failed save never stops a reply: the record is optional, the reply is not.
"""

import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from app.chat.situation.read import EXECUTION_TABLE
from app.core.resilience import safe_call
from app.core.supabase import get_supabase

TABLE = EXECUTION_TABLE

# Saves that the guest does not wait for. A reference stops the task being
# collected before it ends.
_background: set = set()


class TurnRecorder:
    def __init__(self, user_id: str, session_id: str, engine: str = "fixed"):
        # Set here, not by the database, so the situation records of the turn
        # can point to it before the record is saved.
        self.execution_id = str(uuid.uuid4())
        self.user_id = user_id
        self.session_id = session_id
        self.engine = engine
        self.status = "completed"
        self.actions: List[Dict[str, Any]] = []
        self.first_content_ms: int | None = None
        self.reply_chars = 0
        self.token_usage: List[Dict[str, Any]] = []
        self._started_at = datetime.now(timezone.utc)
        self._clock = time.monotonic()

    def _ms(self) -> int:
        return int((time.monotonic() - self._clock) * 1000)

    def note(self, action_type: str, output: Any) -> None:
        """Add one step of the turn, with the time since the turn started."""
        self.actions.append({"action_type": action_type, "at_ms": self._ms(), "output": output})

    def observe(self, event: Dict[str, Any]) -> None:
        """Read one event of the stream that the pipeline sends to the website."""
        kind = event.get("type")
        content = event.get("content")
        # The "strategy" event is skipped on purpose. The pipeline notes the
        # strategy itself, because a question turn ends before that event.
        if kind == "delivery_plan":
            self.note("delivery_plan", content)
        elif kind == "thesis":
            self.note("generate_thesis", content)
        elif kind == "clarification":
            self.status = "clarification"
            self.note("ask_customer", content)
        elif kind == "products":
            self.note("show_products", [
                {"id": p.get("id"), "name": p.get("name")} for p in (content or [])
            ])
        elif kind == "content":
            if self.first_content_ms is None:
                self.first_content_ms = self._ms()
            self.reply_chars += len(content or "")
        elif kind == "token_usage":
            self.token_usage.append({"model": event.get("model"), "usage": event.get("usage")})
        elif kind == "trace":
            # The loop sends one trace event for each tool call.
            self.note("tool_call", content)
        elif kind == "alert":
            self.note("alert", {
                "alert_type": event.get("alert_type"),
                "scenario": event.get("scenario"),
                "source_type": event.get("source_type"),
            })
        elif kind == "error":
            self.status = "error"
            self.note("error", content)

    def finish(self) -> Dict[str, Any]:
        """Close the turn and return the record."""
        if self.reply_chars:
            self.note("compose_response", {
                "reply_chars": self.reply_chars,
                "token_usage": self.token_usage,
            })
        return {
            "id": self.execution_id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "execution_type": "chat_turn",
            "engine": self.engine,
            "status": self.status,
            "started_at": self._started_at.isoformat(),
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "first_content_ms": self.first_content_ms,
            "total_ms": self._ms(),
            "actions": self.actions,
        }


def save_turn(record: Dict[str, Any]) -> None:
    def _write() -> None:
        # minimal: the app may add rows but cannot read the table back
        # (scripts/sql/create_executions.sql).
        get_supabase().table(TABLE).insert(record, returning="minimal").execute()

    safe_call(
        _write,
        fallback=None,
        source="turn_record.save_turn",
        detail=(
            f"Could not save the turn record for session={record.get('session_id')!r}. "
            "The reply was not affected. Only the record of this turn is lost."
        ),
    )


def save_turn_in_background(record: Dict[str, Any]) -> None:
    """Save the record in a thread. The guest does not wait for it."""
    task = asyncio.create_task(asyncio.to_thread(save_turn, record))
    _background.add(task)
    task.add_done_callback(_background.discard)
