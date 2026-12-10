"""The evidence reader: a small loop in which a model reads the Emerson blog for one question.

It works like the main loop. The model sees the question, the guesses, and
the list of posts. It opens the posts that can bear on the question, reads
them, and opens more where the posts point. It stops when no other post can
add evidence, and it reports its findings. It does not read every post: a
post that cannot bear on the question stays closed.

Each line of a post that the model opens starts with its number. The model
names the lines that show a finding, and code copies their words. So the
model cannot invent or misquote what Emerson says, and its report is short,
because a model writes much more slowly than it reads. Code keeps a finding
only when the model read its lines.

Two limits stop a reading that does not end: MAX_STEPS model steps and
READ_SECONDS. At a limit, the model must report what it found so far.
REPORT_SECONDS after READ_SECONDS, the reading ends, with or without a report,
so a slow model cannot hold up the chat. The prompts are in
app/core/behaviour/prompts/blog_reader.py, the model in ai_models.py, and the
limits in limits.py, in the same folder.
"""
import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional, Set

from pydantic import BaseModel, Field, ValidationError

from app.chat.knowledge.blog import BlogPost, blog_posts, contents
from app.core.behaviour.ai_models import EVIDENCE_EFFORT, EVIDENCE_MODEL
from app.core.behaviour.limits import (
    READER_MAX_STEPS as MAX_STEPS,
    READER_PART_CHARS as PART_CHARS,
    READER_READ_SECONDS as READ_SECONDS,
    READER_REPORT_SECONDS as REPORT_SECONDS,
)
from app.core.behaviour.prompts.blog_reader import (
    READER_FIELD_DESCRIPTIONS,
    READER_STOP_MESSAGE,
    READER_SYSTEM_PROMPT,
    READER_TOOL_DESCRIPTIONS,
)
from app.core.llm import call_with_tools


class ReadArgs(BaseModel):
    post_id: str = Field(description=READER_FIELD_DESCRIPTIONS["post_id"])
    part: int = Field(default=1, ge=1, description=READER_FIELD_DESCRIPTIONS["part"])


class Finding(BaseModel):
    post_id: str
    point: str = Field(description=READER_FIELD_DESCRIPTIONS["point"])
    lines: List[int] = Field(description=READER_FIELD_DESCRIPTIONS["lines"])
    guess: str = Field(default="", description=READER_FIELD_DESCRIPTIONS["guess"])
    bearing: Literal["supports", "against", "context"]


class ReportArgs(BaseModel):
    findings: List[Finding] = []
    not_covered: List[str] = Field(default=[], description=READER_FIELD_DESCRIPTIONS["not_covered"])


class CheckedFinding(Finding):
    """A finding on lines that the model read. Code adds the words of the lines, and the link and the date of the post."""
    quote: str
    url: str
    date: str


@dataclass
class Evidence:
    findings: List[CheckedFinding] = field(default_factory=list)
    posts_read: List[str] = field(default_factory=list)
    not_covered: List[str] = field(default_factory=list)
    stopped_by: Optional[str] = None   # the limit that ended the reading, if any


# The numbers of the lines that the model saw, by post, in the order that it opened the posts.
Shown = Dict[str, Set[int]]


def _schema(name: str, description: str, args) -> Dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": args.model_json_schema()}}


_READ = _schema("read_post", READER_TOOL_DESCRIPTIONS["read_post"], ReadArgs)
_REPORT = _schema("report", READER_TOOL_DESCRIPTIONS["report"], ReportArgs)


def _first_message(question: str, guesses: List[str], posts: Dict[str, BlogPost]) -> str:
    listed = "\n".join(f"- {g}" for g in guesses) or "- none"
    return f"QUESTION\n{question}\n\nGUESSES TO TEST\n{listed}\n\nTHE POSTS\n{contents(posts)}"


def _lines(post: BlogPost) -> List[str]:
    """The lines of a post. Line n is at index n - 1."""
    return post.text.split("\n")


def _parts(lines: List[str]) -> List[range]:
    """The line numbers of each part of a post. A part ends at the end of a line."""
    parts, start, size = [], 1, 0
    for number, line in enumerate(lines, start=1):
        if size and size + len(line) > PART_CHARS:
            parts.append(range(start, number))
            start, size = number, 0
        size += len(line) + 1
    parts.append(range(start, len(lines) + 1))
    return parts


def _read(arguments: str, posts: Dict[str, BlogPost], shown: Shown) -> Dict:
    """Open one part of one post for the model, each line with its number. A problem comes back as an error to read."""
    try:
        args = ReadArgs.model_validate_json(arguments or "{}")
    except ValidationError as error:
        return {"error": f"The arguments do not fit: {error.errors()[0]['msg']}"}
    post = posts.get(args.post_id)
    if not post:
        return {"error": f"There is no post {args.post_id!r}. Use an id from the list."}
    lines = _lines(post)
    parts = _parts(lines)
    if args.part > len(parts):
        return {"error": f"{post.id} has {len(parts)} part(s)."}
    numbers = parts[args.part - 1]
    shown.setdefault(post.id, set()).update(numbers)
    return {"post_id": post.id, "title": post.title, "date": post.date, "part": args.part, "parts": len(parts),
            "text": "\n".join(f"[{n}] {lines[n - 1]}" for n in numbers)}


def _checked(report: ReportArgs, posts: Dict[str, BlogPost], shown: Shown) -> List[CheckedFinding]:
    kept = []
    for finding in report.findings:
        numbers = sorted(set(finding.lines))
        if not numbers or not set(numbers) <= shown.get(finding.post_id, set()):
            print(f"[Evidence] A finding names lines of {finding.post_id!r} that the reader did not read, dropped.")
            continue
        post = posts[finding.post_id]
        lines = _lines(post)
        quote = "\n".join(lines[n - 1] for n in numbers)
        kept.append(CheckedFinding(**finding.model_dump(), quote=quote, url=post.url, date=post.date))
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


async def _step(messages: List[Dict], tools: List[Dict], end: float) -> Optional[Dict]:
    """One model step that must end by `end` (time.monotonic). None when it does not."""
    try:
        return await asyncio.wait_for(
            call_with_tools(messages, tools, model=EVIDENCE_MODEL, effort=EVIDENCE_EFFORT),
            timeout=max(end - time.monotonic(), 1),
        )
    except asyncio.TimeoutError:
        return None


def _out_of_time(shown: Shown) -> Evidence:
    print(f"[Evidence] The reader ran out of time after {len(shown)} post(s), before its report.")
    return Evidence(posts_read=list(shown), stopped_by="the time limit")


async def find_evidence(question: str, guesses: List[str]) -> Evidence:
    """Read the blog for the question until no other post can add evidence. Returns the checked findings."""
    posts = blog_posts()
    messages = [
        {"role": "system", "content": READER_SYSTEM_PROMPT},
        {"role": "user", "content": _first_message(question, guesses, posts)},
    ]
    shown: Shown = {}
    stop_reading = time.monotonic() + READ_SECONDS
    # Any step can be the report, so each step gets the report's seconds too.
    # Until 10 December 2026, a step cut off at READ_SECONDS lost every finding.
    give_up = stop_reading + REPORT_SECONDS

    stopped_by = f"{MAX_STEPS} steps"
    for _ in range(MAX_STEPS):
        if time.monotonic() >= stop_reading:
            stopped_by = "the time limit"
            break
        step = await _step(messages, [_READ, _REPORT], give_up)
        if step is None:
            return _out_of_time(shown)
        messages.append(_assistant_message(step))
        for call in step["tool_calls"]:
            if call["name"] == "report":
                try:
                    report = ReportArgs.model_validate_json(call["arguments"] or "{}")
                except ValidationError as error:
                    observation = {"error": f"The report does not fit: {error.errors()[0]['msg']}"}
                else:
                    return Evidence(_checked(report, posts, shown), list(shown), report.not_covered)
            elif call["name"] == "read_post":
                observation = _read(call["arguments"], posts, shown)
            else:
                observation = {"error": f"There is no tool {call['name']!r}. Use read_post or report."}
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(observation)})

    # A limit ended the reading. The model reports what it found in the posts that it read.
    messages.append({"role": "user", "content": READER_STOP_MESSAGE})
    step = await _step(messages, [_REPORT], give_up)
    if step is None:
        return _out_of_time(shown)
    for call in step["tool_calls"]:
        if call["name"] == "report":
            try:
                report = ReportArgs.model_validate_json(call["arguments"] or "{}")
            except ValidationError:
                break
            return Evidence(_checked(report, posts, shown), list(shown), report.not_covered, stopped_by)
    return Evidence(posts_read=list(shown), stopped_by=stopped_by)
