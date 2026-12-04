"""POST /api/advisor/chat/stream: the customer chat.

The route stays thin. It saves the guest's message, picks the engine, and
streams the turn:

- the harness (app/chat/turn/harness.py) does the work that every turn needs,
- the fixed plan (app/chat/turn/fixed_plan.py) runs the steps of the chat.

The stream sends one JSON object on each line, the same framing as
/orchestrator/run-orchestrator.
"""
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.chat.turn import harness
from app.chat.turn.fixed_plan import run_fixed_plan

router = APIRouter(tags=["advisor_chat"])


class AdvisorChatRequest(BaseModel):
    user_id: str
    session_id: str
    message: str


@router.post("/chat/stream")
async def advisor_chat_stream(request: AdvisorChatRequest):
    messages = await harness.open_turn(request.user_id, request.session_id, request.message)
    return StreamingResponse(
        harness.stream_turn(request.user_id, request.session_id, messages, engine=run_fixed_plan),
        media_type="text/plain",
    )
