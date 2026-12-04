"""generate_thesis: test the engine's path, and ask one question when the cause is not clear.

Step 3 of the chat (docs/REBUILD_PLAN.md, section 4.4). Only the fixed plan calls
it. In the loop of phase 4b, the model makes the guess itself.
"""
from typing import Optional

from pydantic import BaseModel

from app.chat.models import ClarificationRequest, TurnContext
from app.chat.tools.generate_thesis import thesis_reasoner
from app.chat.tools.generate_thesis.thesis_reasoner import ThesisReasoning


class Input(BaseModel):
    # The engine's path. It is the thesis that the step tests.
    decision_state: Optional[str] = None


class Output(BaseModel):
    # The model's reasoning. None when the step did not run, or the model failed.
    reasoning: Optional[ThesisReasoning] = None
    # The question for the guest. None when the concierge gives advice.
    question: Optional[ClarificationRequest] = None


async def run(inp: Input, ctx: TurnContext) -> Output:
    reasoning, question = await thesis_reasoner.run_thesis_step(
        ctx.session_id, ctx.messages, ctx.profile, ctx.env, inp.decision_state,
    )
    return Output(reasoning=reasoning or None, question=question)
