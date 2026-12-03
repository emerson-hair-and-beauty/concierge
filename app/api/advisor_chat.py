"""
Advisor Chat — HTTP surface for the decision-state pipeline.

`app/concierge/pipeline.py`'s `run_concierge_pipeline` already
implements the full signal-detection -> intent -> decision-engine -> JTE ->
product-search -> response-composer chain as a ready-to-stream async
generator (the same one `dashboard.py` exercises by hand for internal
testing). This module is the thin HTTP wrapper that was missing: it builds
`ProfileState` / `EnvironmentalContext` from a user's stored profile and
hands everything else straight to that generator, unchanged.

Streaming follows the same newline-delimited-JSON convention
`run_concierge_pipeline` already yields (one `json.dumps(...) + "\\n"` line
per event), matching `/orchestrator/run-orchestrator`'s existing streaming
style rather than introducing a second framing convention.
"""

import asyncio
import json
import traceback
from collections import defaultdict
from typing import Dict, List, Set

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.concierge.tools.get_history.profile import build_environment_context, build_profile
from app.concierge.pipeline import run_concierge_pipeline
from app.concierge.turn_record import TurnRecorder, save_turn_in_background
from app.core.database import get_db

router = APIRouter(tags=["advisor_chat"])

# In-memory chat history for this surface. It is process-local,
# so a cold process reads the saved transcript back from chat_messages.
_advisor_history_cache: Dict[str, List[Dict[str, str]]] = defaultdict(list)

# Product ids already shown per session, so later turns surface fresh products
# (same freshness rule dashboard.py applies via shown_product_ids).
_advisor_shown_products: Dict[str, Set[str]] = defaultdict(set)


class AdvisorChatRequest(BaseModel):
    user_id: str
    session_id: str
    message: str


def _get_history(session_id: str, limit: int = 10) -> List[Dict[str, str]]:
    history = _advisor_history_cache.get(session_id, [])
    if history:
        return history[-limit:] if limit else history
    # A cold process has no memory of this session. Read the saved transcript,
    # so a restart or a Render spin-down does not cost the guest their history.
    try:
        rows = get_db().get_chat_history(session_id, limit=limit)
    except Exception:
        rows = []
    history = [{"role": r["role"], "content": r["message"]} for r in rows]
    _advisor_history_cache[session_id] = history
    return history


def _append_history(session_id: str, role: str, content: str) -> None:
    _advisor_history_cache[session_id].append({"role": role, "content": content})


def _persist_message(session_id: str, role: str, content: str, user_id: str) -> None:
    """Save one message to chat_messages. A save failure must never break the
    reply, so this runs in a thread and swallows errors."""
    try:
        get_db().append_chat_message(session_id, role, content, user_id=user_id)
    except Exception as e:
        print(f"[AdvisorChat] Could not save {role} message for session {session_id}: {e}")


@router.post("/chat/stream")
async def advisor_chat_stream(request: AdvisorChatRequest):
    history = _get_history(request.session_id)
    _append_history(request.session_id, "user", request.message)
    messages = history + [{"role": "user", "content": request.message}]
    # The user's message saves to chat_messages before the pipeline runs, so a
    # mid-stream crash still leaves a record of what the guest said.
    await asyncio.to_thread(_persist_message, request.session_id, "user", request.message, request.user_id)

    async def event_generator():
        db = get_db()
        # The Supabase client blocks. Run it in a thread so other users are not held up.
        metadata = await asyncio.to_thread(db.get_user_metadata, request.user_id) or {}
        profile = build_profile(metadata)
        env = build_environment_context(metadata)

        full_reply = ""
        shown = _advisor_shown_products[request.session_id]
        recorder = TurnRecorder(request.user_id, request.session_id)
        try:
            async for line in run_concierge_pipeline(
                request.user_id, request.session_id, messages, profile, env,
                shown_product_ids=shown, recorder=recorder,
            ):
                event = json.loads(line)
                recorder.observe(event)
                if event.get("type") == "content":
                    full_reply += event.get("content", "")
                elif event.get("type") == "clarification":
                    # Save the question, so the next turn knows what the guest's answer refers to.
                    full_reply = event["content"].get("question", "")
                elif event.get("type") == "products":
                    shown.update(p["id"] for p in event.get("content", []) if p.get("id"))
                yield line
        except Exception:
            # The HTTP status is already 200 by the time any line has been
            # yielded (streaming has started), so a mid-stream failure here
            # cannot surface as a 5xx — it would otherwise just kill the
            # connection silently. Log the real cause server-side and send
            # the client one clean, parseable event instead.
            print(f"[AdvisorChat] Pipeline failed for session {request.session_id}:")
            print(traceback.format_exc())
            recorder.observe({"type": "error", "content": traceback.format_exc(limit=3)})
            save_turn_in_background(recorder.finish())
            yield json.dumps({
                "type": "error",
                "content": "Something went wrong generating a response. Please try again.",
            }) + "\n"
            return

        save_turn_in_background(recorder.finish())

        if full_reply:
            _append_history(request.session_id, "assistant", full_reply)
            await asyncio.to_thread(_persist_message, request.session_id, "assistant", full_reply, request.user_id)

    return StreamingResponse(event_generator(), media_type="text/plain")
