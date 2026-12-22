"""POST /api/advisor/chat/stream: the customer chat.

The route stays thin. It saves the guest's message, picks the engine, and
streams the turn:

- the harness (app/chat/turn/harness.py) does the work that every turn needs,
- the engine runs the steps of the chat: the fixed plan
  (app/chat/turn/fixed_plan.py), or the loop (app/chat/turn/loop.py).

CONCIERGE_ENGINE sets the engine, "loop" by default. A request can ask for
another engine, for internal testers.

The first message of a chat can carry `intake`: the profile builder's answers
that change from chat to chat (app/chat/turn/intake.py). The harness saves
them as facts.

The stream sends one JSON object on each line, the same framing as
/orchestrator/run-orchestrator.
"""
from typing import Literal, Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.chat.turn import harness
from app.chat.turn.fixed_plan import run_fixed_plan
from app.chat.turn.intake import Intake
from app.chat.turn.loop import run_loop
from app.core.behaviour.switches import CONCIERGE_ENGINE, TELEMETRY_ENABLED

router = APIRouter(tags=["advisor_chat"])

ENGINES = {"fixed": run_fixed_plan, "loop": run_loop}


class AdvisorChatRequest(BaseModel):
    user_id: str
    session_id: str
    message: str
    # For internal testers. Empty: CONCIERGE_ENGINE decides.
    engine: Optional[Literal["fixed", "loop"]] = None
    # The intake answers, on the first message after the profile builder.
    intake: Optional[Intake] = None


def pick_engine(requested: Optional[str]) -> str:
    """The engine for this turn. An unknown CONCIERGE_ENGINE value gives the fixed plan."""
    name = requested or CONCIERGE_ENGINE
    return name if name in ENGINES else "fixed"


@router.post("/chat/stream")
async def advisor_chat_stream(request: AdvisorChatRequest):
    messages = await harness.open_turn(request.user_id, request.session_id, request.message)
    engine = pick_engine(request.engine)
    return StreamingResponse(
        harness.stream_turn(
            request.user_id, request.session_id, messages,
            engine=ENGINES[engine], engine_name=engine, intake=request.intake,
            record_telemetry=TELEMETRY_ENABLED,
        ),
        media_type="text/plain",
    )
