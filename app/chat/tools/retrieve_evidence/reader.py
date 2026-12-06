"""The evidence reader: a small loop in which a model reads the Emerson blog for one question.

It works like the main loop. The model sees the question, the guesses, and
the list of posts. It opens the posts that can bear on the question, reads
them, and opens more where the posts point. It stops when no other post can
add evidence, and it reports its findings. It does not read every post: a
post that cannot bear on the question stays closed.

Code keeps a finding only when its quote is in the post, word for word, so the
model cannot invent what Emerson says. Two limits stop a reading that does
not end: MAX_STEPS model steps and READ_SECONDS. At a limit, the model must
report what it found so far. The prompts are in
app/core/behaviour/prompts/blog_reader.py, the model in ai_models.py, and the
limits in limits.py, in the same folder.
"""
import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from app.chat.knowledge.blog import BlogPost, blog_posts, contents
from app.core.behaviour.ai_models import EVIDENCE_MODEL
from app.core.behaviour.limits import (
    READER_MAX_STEPS as MAX_STEPS,
    READER_PART_CHARS as PART_CHARS,
    READER_READ_SECONDS as READ_SECONDS,
    READER_REPORT_SECONDS as REPORT_SECONDS,
)
from app.core.behaviour.prompts.blog_reader import (
    READER_STOP_MESSAGE,
    READER_SYSTEM_PROMPT,
    READER_TOOL_DESCRIPTIONS,
)
from app.core.llm import call_with_tools
from app.core.text import quote_in


class ReadArgs(BaseModel):
    post_id: str = Field(description="The id of a post from the list, e.g. blog:curl-detox-guide.")
    part: int = Field(default=1, ge=1, description="The part of a long post. Part 1 says how many parts it has.")


class Finding(BaseModel):
    post_id: str
    point: str = Field(description="What the post says that bears on the question, in plain words.")
    quote: str = Field(description="The post's exact words that show the point, copied word for word.")
    guess: str = Field(default="", description="The guess that the finding bears on. Empty for context.")
    bearing: Literal["supports", "against", "context"]


class ReportArgs(BaseModel):
    findings: List[Finding] = []
    not_covered: List[str] = Field(default=[], description="What the question needs that the blog does not say.")


class CheckedFinding(Finding):
    """A finding whose quote is in its post. Code adds the link and the date of the post."""
    url: str
    date: str


@dataclass
class Evidence:
    findings: List[CheckedFinding] = field(default_factory=list)
    posts_read: List[str] = field(default_factory=list)
    not_covered: List[str] = field(default_factory=list)
    stopped_by: Optional[str] = None   # the limit that ended the reading, if any


def _schema(name: str, description: str, args) -> Dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": args.model_json_schema()}}


_READ = _schema("read_post", READER_TOOL_DESCRIPTIONS["read_post"], ReadArgs)
_REPORT = _schema("report", READER_TOOL_DESCRIPTIONS["report"], ReportArgs)


def _first_message(question: str, guesses: List[str], posts: Dict[str, BlogPost]) -> str:
    listed = "\n".join(f"- {g}" for g in guesses) or "- none"
    return f"QUESTION\n{question}\n\nGUESSES TO TEST\n{listed}\n\nTHE POSTS\n{contents(posts)}"


def _read(arguments: str, posts: Dict[str, BlogPost], read: List[str]) -> Dict:
    """Open one part of one post for the model. A problem comes back as an error to read."""
    try:
        args = ReadArgs.model_validate_json(arguments or "{}")
    except ValidationError as error:
        return {"error": f"The arguments do not fit: {error.errors()[0]['msg']}"}
    post = posts.get(args.post_id)
    if not post:
        return {"error": f"There is no post {args.post_id!r}. Use an id from the list."}
    parts = max(1, -(-len(post.text) // PART_CHARS))
    if args.part > parts:
        return {"error": f"{post.id} has {parts} part(s)."}
    if post.id not in read:
        read.append(post.id)
    start = (args.part - 1) * PART_CHARS
    return {"post_id": post.id, "title": post.title, "date": post.date, "part": args.part, "parts": parts,
            "text": post.text[start:start + PART_CHARS]}


def _checked(report: ReportArgs, posts: Dict[str, BlogPost]) -> List[CheckedFinding]:
    kept = []
    for finding in report.findings:
        post = posts.get(finding.post_id)
        if post and quote_in(finding.quote, post.text):
            kept.append(CheckedFinding(**finding.model_dump(), url=post.url, date=post.date))
        else:
            print(f"[Evidence] A finding quotes words that are not in {finding.post_id!r}, dropped.")
    return kept


def _assistant_message(step: Dict) -> Dict:
    return {
        "role": "assistant",
        "content": step.get("content"),
        "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
            for c in step["tool_calls"]
        ],
    }


async def _step(messages: List[Dict], tools: List[Dict], seconds: float) -> Dict:
    return await asyncio.wait_for(
        call_with_tools(messages, tools, model=EVIDENCE_MODEL, effort=None), timeout=max(seconds, 1),
    )


async def find_evidence(question: str, guesses: List[str]) -> Evidence:
    """Read the blog for the question until no other post can add evidence. Returns the checked findings."""
    posts = blog_posts()
    messages = [
        {"role": "system", "content": READER_SYSTEM_PROMPT},
        {"role": "user", "content": _first_message(question, guesses, posts)},
    ]
    read: List[str] = []
    deadline = time.monotonic() + READ_SECONDS

    stopped_by = f"{MAX_STEPS} steps"
    for _ in range(MAX_STEPS):
        if time.monotonic() >= deadline:
            stopped_by = "the time limit"
            break
        step = await _step(messages, [_READ, _REPORT], deadline - time.monotonic())
        messages.append(_assistant_message(step))
        for call in step["tool_calls"]:
            if call["name"] == "report":
                try:
                    report = ReportArgs.model_validate_json(call["arguments"] or "{}")
                except ValidationError as error:
                    observation = {"error": f"The report does not fit: {error.errors()[0]['msg']}"}
                else:
                    return Evidence(_checked(report, posts), read, report.not_covered)
            elif call["name"] == "read_post":
                observation = _read(call["arguments"], posts, read)
            else:
                observation = {"error": f"There is no tool {call['name']!r}. Use read_post or report."}
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(observation)})

    # A limit ended the reading. The model reports what it found in the posts that it read.
    messages.append({"role": "user", "content": READER_STOP_MESSAGE})
    step = await _step(messages, [_REPORT], REPORT_SECONDS)
    for call in step["tool_calls"]:
        if call["name"] == "report":
            try:
                report = ReportArgs.model_validate_json(call["arguments"] or "{}")
            except ValidationError:
                break
            return Evidence(_checked(report, posts), read, report.not_covered, stopped_by)
    return Evidence(posts_read=read, stopped_by=stopped_by)
