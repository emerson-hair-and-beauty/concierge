"""Replay real chat sessions from Supabase through today's pipeline, and record each turn.

Phase 0 of docs/REBUILD_PLAN.md needs a starting point: what today's chat
decides for real guest messages. This script reads the sessions of one day from
chat_messages, sends each guest message through the same pipeline that the
advisor chat runs, and records each turn with the same TurnRecorder that the
live chat uses (app/services/decision_state/turn_record.py).

Each turn replays on the real transcript. The history is what the guest saw,
with the replies they really got, cut to the last 10 messages as the live chat
does. So each replayed turn gets the same input as the live turn did. The
profile and the environment come from the guest's stored profile, as live.

It writes nothing to Supabase. The pipeline normally saves the signals, the
decision states, and the thesis answers so that the next turn can read them.
During a replay those saves go to memory instead.

The output holds guest messages, so it goes to data/baselines/, which git
ignores. Do not commit it.

Cost: one full pipeline run for each guest message, which is several model calls.

Usage:
    python scripts/replay_sessions.py --date 2026-11-29 --dry-run
    python scripts/replay_sessions.py --date 2026-11-29
    python scripts/replay_sessions.py --date 2026-11-29 --session 2312b678 --limit 5
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.api.advisor_chat import _build_environmental_context, _build_profile  # noqa: E402
from app.services.db_service import get_db  # noqa: E402
from app.services.decision_state import pipeline  # noqa: E402
from app.services.decision_state.turn_record import TurnRecorder  # noqa: E402
from app.services.session_signal import session_signal_service  # noqa: E402
from app.services.session_signal.signal_detector import SIGNAL_NAMES  # noqa: E402
from app.services.supabase_service import get_supabase  # noqa: E402
from app.services.thesis import thesis_answers  # noqa: E402

# The advisor chat sends the last 10 messages as history (advisor_chat.py, _get_history).
HISTORY_LIMIT = 10


def load_sessions(day: date, prefixes: list[str]) -> dict[str, list[dict]]:
    """Every chat session with at least one guest message on `day` (UTC)."""
    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    rows = (
        get_supabase().table("chat_messages")
        .select("session_id, role, content, user_id, created_at")
        .gte("created_at", start.isoformat())
        .lt("created_at", (start + timedelta(days=1)).isoformat())
        .order("created_at")
        .limit(10000)
        .execute()
        .data
        or []
    )
    sessions: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if prefixes and not any(row["session_id"].startswith(p) for p in prefixes):
            continue
        sessions[row["session_id"]].append(row)
    return {sid: msgs for sid, msgs in sessions.items() if any(m["role"] == "user" for m in msgs)}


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
        with patch.object(session_signal_service, "get_logged_signals", self.get_logged_signals), \
             patch.object(session_signal_service, "log_new_signals", self.log_new_signals), \
             patch.object(pipeline, "get_session_decision_states", self.get_session_decision_states), \
             patch.object(pipeline, "log_decision_state", self.log_decision_state), \
             patch.object(thesis_answers, "save_answer", lambda *a, **k: None):
            yield


async def replay_session(session_id: str, rows: list[dict], budget: list[int]) -> dict:
    user_id = next((r["user_id"] for r in rows if r.get("user_id")), None)
    metadata = (await asyncio.to_thread(get_db().get_user_metadata, user_id) if user_id else None) or {}
    profile, env = _build_profile(metadata), _build_environmental_context(metadata)
    # A separate id keeps the in-memory pending question apart from any live session.
    replay_id = f"replay-{session_id}"
    shown: set[str] = set()
    turns = []

    for i, row in enumerate(rows):
        if row["role"] != "user" or budget[0] <= 0:
            continue
        budget[0] -= 1
        history = [{"role": r["role"], "content": r["content"]} for r in rows[:i]][-HISTORY_LIMIT:]
        messages = history + [{"role": "user", "content": row["content"]}]
        original = next((r["content"] for r in rows[i + 1:] if r["role"] == "assistant"), None)

        recorder = TurnRecorder(user_id or "unknown", session_id)
        reply = ""
        try:
            # The pipeline prints a lot. Keep it out of the summary.
            with contextlib.redirect_stdout(io.StringIO()):
                async for line in pipeline.run_concierge_pipeline(
                    user_id or "unknown", replay_id, messages, profile, env,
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

        record = recorder.finish()
        record.update({
            "replay": True,
            "turn": len(turns) + 1,
            "guest_message": row["content"],
            "original_reply": original,
            "replay_reply": reply,
        })
        turns.append(record)
        state = next((a["output"].get("decision_state") for a in record["actions"]
                      if a["action_type"] == "build_strategy"), None)
        print(f"  {session_id[:8]} turn {record['turn']:>2}  {record['status']:<13} "
              f"{state or '-':<30} {record['total_ms'] / 1000:5.1f}s")

    return {"session_id": session_id, "user_id": user_id, "turns": turns}


def summarise(sessions: list[dict]) -> None:
    turns = [t for s in sessions for t in s["turns"]]
    if not turns:
        print("No turns were replayed.")
        return

    def outputs(turn, action_type):
        return [a["output"] for a in turn["actions"] if a["action_type"] == action_type]

    states = Counter(o.get("decision_state") for t in turns for o in outputs(t, "build_strategy"))
    statuses = Counter(t["status"] for t in turns)
    searched = [len(o) for t in turns for o in outputs(t, "search_products")]
    shown = [len(o) for t in turns for o in outputs(t, "show_products")]
    first = [t["first_content_ms"] for t in turns if t["first_content_ms"] is not None]

    print(f"\n{len(sessions)} sessions, {len(turns)} guest turns: {dict(statuses)}")
    print("decision states:")
    for state, count in states.most_common():
        print(f"  {count:>3}  {state}")
    if searched:
        print(f"products from each search: {statistics.mean(searched):.1f} on average")
    if shown:
        print(f"turns that showed products: {len(shown)}, {statistics.mean(shown):.1f} products each")
    else:
        print("turns that showed products: 0")
    if first:
        print(f"time to the first word: median {statistics.median(first) / 1000:.1f}s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay real chat sessions through the pipeline.")
    parser.add_argument("--date", required=True, type=date.fromisoformat, help="Day to replay, YYYY-MM-DD (UTC).")
    parser.add_argument("--session", action="append", default=[], help="Session id prefix. Repeat for more.")
    parser.add_argument("--limit", type=int, default=10_000, help="Stop after this many guest turns.")
    parser.add_argument("--dry-run", action="store_true", help="List the sessions only. No model calls.")
    args = parser.parse_args()

    sessions = load_sessions(args.date, args.session)
    guest_turns = sum(1 for rows in sessions.values() for r in rows if r["role"] == "user")
    print(f"{len(sessions)} sessions, {guest_turns} guest messages on {args.date}")
    if args.dry_run:
        for sid, rows in sessions.items():
            print(f"  {sid[:8]}  {sum(r['role'] == 'user' for r in rows):>3} guest  "
                  f"{sum(r['role'] == 'assistant' for r in rows):>3} replies")
        return 0

    async def replay_all() -> list[dict]:
        # One event loop for every session: the model clients are bound to the
        # loop that first used them.
        budget = [args.limit]
        done = []
        for sid, rows in sessions.items():
            if budget[0] <= 0:
                break
            done.append(await replay_session(sid, rows, budget))
        return done

    with MemoryStore().in_place_of_supabase():
        results = asyncio.run(replay_all())

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                            text=True, cwd=PROJECT_ROOT).stdout.strip()
    target = PROJECT_ROOT / "data" / "baselines"
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = target / f"replay_{args.date}_{stamp}.json"
    path.write_text(json.dumps({
        "source": "chat_messages",
        "date": str(args.date),
        "commit": commit,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sessions": results,
    }, indent=1, ensure_ascii=False), encoding="utf-8")

    summarise(results)
    print(f"\nsaved -> {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
