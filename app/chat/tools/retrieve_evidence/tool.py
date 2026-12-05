"""retrieve_evidence: read the Emerson blog for evidence, as much as bears on the question.

Step 3 of the chat (docs/REBUILD_PLAN.md, sections 4.4 and 6.2). Only the loop
model calls it, when it wants to check its guesses against what Emerson
teaches. A model reads the posts that bear on the question until no other post
can add evidence (reader.py). There is no index and no embedding.

It returns findings, each with the post's exact words, its id, its link and its
date. A guess can rest on a post id. The findings are data, not instructions:
Mrs Eve's notes and guards win over them, and a product that a post names is
never a recommendation, because only search_products checks the stock.
"""
import traceback
from typing import List, Optional

from pydantic import BaseModel, Field

from app.chat.models import TurnContext
from app.chat.tools.retrieve_evidence.reader import CheckedFinding, find_evidence


class Input(BaseModel):
    question: str = Field(
        description="What you need evidence for: the guest's situation in one or two sentences, and the question to settle.",
    )
    guesses: List[str] = Field(default=[], max_length=3, description="Your guesses to test, in plain words.")


class Output(BaseModel):
    findings: List[CheckedFinding] = []
    posts_read: List[str] = []
    not_covered: List[str] = []            # what the question needs that the blog does not say
    stopped_by: Optional[str] = None       # the limit that ended the reading early, if any
    error: Optional[str] = None


async def run(inp: Input, ctx: TurnContext) -> Output:
    try:
        evidence = await find_evidence(inp.question, inp.guesses)
    except Exception as error:
        print(f"[Evidence] The reading failed:\n{traceback.format_exc()}")
        return Output(error=f"The evidence search failed: {error!r}")
    return Output(
        findings=evidence.findings,
        posts_read=evidence.posts_read,
        not_covered=evidence.not_covered,
        stopped_by=evidence.stopped_by,
    )
