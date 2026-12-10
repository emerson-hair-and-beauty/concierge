"""The evidence reader: a small loop in which a model finds evidence in the Emerson blog for one question.

The model sees the question, the guesses, and the list of posts with their
main topics, from the map of the blog (app/chat/knowledge/blog_map.py). It
opens the points of the posts that bear on the question with read_points, and
names the points that it uses by their short numbers, in groups for each guess.
Code copies the words of each point's lines from the post. Most readings take these two steps. When the points are not
enough, or a post is not in the map yet, the model reads the post's text with
read_post. Each line of the text starts with its number, the model names the
lines that show a finding, and code copies their words. So the model cannot
invent or misquote what Emerson says, and its report is short, because a model
writes much more slowly than it reads. Code keeps a finding only when it names
a point or lines that the model read.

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

from app.chat.knowledge.blog import BlogPost, blog_posts, numbered_lines, post_lines
from app.chat.knowledge.blog_map import BlogPoint, blog_map, post_list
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

Bearing = Literal["supports", "against", "context"]


class ReadPointsArgs(BaseModel):
    post_ids: List[str] = Field(description=READER_FIELD_DESCRIPTIONS["post_ids"])


class ReadArgs(BaseModel):
    post_id: str = Field(description=READER_FIELD_DESCRIPTIONS["post_id"])
    part: int = Field(default=1, ge=1, description=READER_FIELD_DESCRIPTIONS["part"])


class MapGroup(BaseModel):
    """Points that bear on one guess in the same way. A group keeps the report short."""
    guess: str = Field(default="", description=READER_FIELD_DESCRIPTIONS["group_guess"])
    bearing: Bearing
    points: List[str] = Field(description=READER_FIELD_DESCRIPTIONS["points"])


class PostFinding(BaseModel):
    post_id: str
    point: str = Field(description=READER_FIELD_DESCRIPTIONS["point"])
    lines: List[int] = Field(description=READER_FIELD_DESCRIPTIONS["lines"])
    guess: str = Field(default="", description=READER_FIELD_DESCRIPTIONS["guess"])
    bearing: Bearing


class ReportArgs(BaseModel):
    from_map: List[MapGroup] = Field(default=[], description=READER_FIELD_DESCRIPTIONS["from_map"])
    from_posts: List[PostFinding] = Field(default=[], description=READER_FIELD_DESCRIPTIONS["from_posts"])
    not_covered: List[str] = Field(default=[], description=READER_FIELD_DESCRIPTIONS["not_covered"])


class CheckedFinding(PostFinding):
    """A finding that code checked. Code adds the words of its lines, and the link and the date of the post."""
    point_id: str = ""   # the point of the map, when the finding comes from the map
    quote: str = ""      # the words of its lines that no earlier finding quotes; empty when all are quoted
    url: str
    date: str


@dataclass
class Evidence:
    findings: List[CheckedFinding] = field(default_factory=list)
    posts_read: List[str] = field(default_factory=list)
    not_covered: List[str] = field(default_factory=list)
    stopped_by: Optional[str] = None   # the limit that ended the reading, if any


@dataclass
class _Seen:
    """What the model read in one reading. A finding can only cite what is here."""
    posts: List[str] = field(default_factory=list)              # in the order that the model opened them
    lines: Dict[str, Set[int]] = field(default_factory=dict)     # the lines of each post's text that it read
    points: Dict[str, BlogPoint] = field(default_factory=dict)   # the points that it read, by short number
    numbers: Dict[str, str] = field(default_factory=dict)        # the short number of each point, by its id

    def opened(self, post_id: str) -> None:
        if post_id not in self.posts:
            self.posts.append(post_id)

    def number(self, point: BlogPoint) -> str:
        """The short number of a point in this reading, e.g. "P3". A short number keeps the report short."""
        if point.id not in self.numbers:
            self.numbers[point.id] = f"P{len(self.numbers) + 1}"
            self.points[self.numbers[point.id]] = point
        return self.numbers[point.id]


def _schema(name: str, description: str, args) -> Dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": args.model_json_schema()}}


_READ_POINTS = _schema("read_points", READER_TOOL_DESCRIPTIONS["read_points"], ReadPointsArgs)
_READ = _schema("read_post", READER_TOOL_DESCRIPTIONS["read_post"], ReadArgs)
_REPORT = _schema("report", READER_TOOL_DESCRIPTIONS["report"], ReportArgs)


def _first_message(question: str, guesses: List[str], posts: Dict[str, BlogPost],
                   points: Dict[str, List[BlogPoint]]) -> str:
    listed = "\n".join(f"- {g}" for g in guesses) or "- none"
    return f"QUESTION\n{question}\n\nGUESSES TO TEST\n{listed}\n\nTHE POSTS\n{post_list(posts, points)}"


def _read_points(arguments: str, posts: Dict[str, BlogPost], points: Dict[str, List[BlogPoint]],
                 seen: _Seen) -> Dict:
    """Open the points of some posts for the model. A problem comes back as an error to read."""
    try:
        args = ReadPointsArgs.model_validate_json(arguments or "{}")
    except ValidationError as error:
        return {"error": f"The arguments do not fit: {error.errors()[0]['msg']}"}
    opened = []
    for post_id in dict.fromkeys(args.post_ids):
        if post_id not in posts:
            opened.append({"post_id": post_id, "error": "There is no such post. Use an id from the list."})
        elif post_id not in points:
            opened.append({"post_id": post_id, "error": "The post is not in the map yet. Read it with read_post."})
        else:
            seen.opened(post_id)
            listed = "\n".join(f"[{seen.number(p)}] {p.point}" for p in points[post_id])
            opened.append({"post_id": post_id, "title": posts[post_id].title, "date": posts[post_id].date,
                           "points": listed})
    return {"posts": opened}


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


def _read(arguments: str, posts: Dict[str, BlogPost], seen: _Seen) -> Dict:
    """Open one part of one post's text for the model, each line with its number. A problem comes back as an error."""
    try:
        args = ReadArgs.model_validate_json(arguments or "{}")
    except ValidationError as error:
        return {"error": f"The arguments do not fit: {error.errors()[0]['msg']}"}
    post = posts.get(args.post_id)
    if not post:
        return {"error": f"There is no post {args.post_id!r}. Use an id from the list."}
    parts = _parts(post_lines(post))
    if args.part > len(parts):
        return {"error": f"{post.id} has {len(parts)} part(s)."}
    numbers = parts[args.part - 1]
    seen.opened(post.id)
    seen.lines.setdefault(post.id, set()).update(numbers)
    return {"post_id": post.id, "title": post.title, "date": post.date, "part": args.part, "parts": len(parts),
            "text": numbered_lines(post, numbers)}


def _add_quotes(findings: List[CheckedFinding], posts: Dict[str, BlogPost]) -> List[CheckedFinding]:
    """Copy the words of each finding's lines from its post. Each line goes to the loop once.

    One paragraph often shows several points. Until 10 December 2026, each of
    them quoted the whole paragraph, and the loop read it again and again.
    """
    quoted: Dict[str, Set[int]] = {}
    for finding in findings:
        lines = post_lines(posts[finding.post_id])
        done = quoted.setdefault(finding.post_id, set())
        finding.quote = "\n".join(lines[n - 1] for n in finding.lines if n not in done)
        done.update(finding.lines)
    return findings


def _from_map(groups: List[MapGroup], posts: Dict[str, BlogPost], seen: _Seen) -> List[CheckedFinding]:
    kept, given = [], set()
    for group in groups:
        for number in group.points:
            point = seen.points.get(number)
            if not point:
                print(f"[Evidence] A finding names {number!r}, a point that the reader did not read, dropped.")
                continue
            if point.id in given:
                continue
            given.add(point.id)
            post = posts[point.post_id]
            kept.append(CheckedFinding(
                post_id=post.id, point=point.point, lines=list(point.lines), guess=group.guess,
                bearing=group.bearing, point_id=point.id, url=post.url, date=post.date,
            ))
    return kept


def _from_posts(found: List[PostFinding], posts: Dict[str, BlogPost], seen: _Seen) -> List[CheckedFinding]:
    kept = []
    for finding in found:
        numbers = sorted(set(finding.lines))
        if not numbers or not set(numbers) <= seen.lines.get(finding.post_id, set()):
            print(f"[Evidence] A finding names lines of {finding.post_id!r} that the reader did not read, dropped.")
            continue
        post = posts[finding.post_id]
        kept.append(CheckedFinding(**dict(finding.model_dump(), lines=numbers), url=post.url, date=post.date))
    return kept


def _evidence(report: ReportArgs, posts: Dict[str, BlogPost], seen: _Seen,
              stopped_by: Optional[str] = None) -> Evidence:
    findings = _from_map(report.from_map, posts, seen) + _from_posts(report.from_posts, posts, seen)
    return Evidence(_add_quotes(findings, posts), list(seen.posts), report.not_covered, stopped_by)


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


def _out_of_time(seen: _Seen) -> Evidence:
    print(f"[Evidence] The reader ran out of time after {len(seen.posts)} post(s), before its report.")
    return Evidence(posts_read=list(seen.posts), stopped_by="the time limit")


async def find_evidence(question: str, guesses: List[str]) -> Evidence:
    """Find evidence in the blog for the question: the points of the map first, a post's text when they are not enough."""
    posts = blog_posts()
    points = blog_map()
    messages = [
        {"role": "system", "content": READER_SYSTEM_PROMPT},
        {"role": "user", "content": _first_message(question, guesses, posts, points)},
    ]
    seen = _Seen()
    stop_reading = time.monotonic() + READ_SECONDS
    # Any step can be the report, so each step gets the report's seconds too.
    # Until 10 December 2026, a step cut off at READ_SECONDS lost every finding.
    give_up = stop_reading + REPORT_SECONDS

    stopped_by = f"{MAX_STEPS} steps"
    for _ in range(MAX_STEPS):
        if time.monotonic() >= stop_reading:
            stopped_by = "the time limit"
            break
        step = await _step(messages, [_READ_POINTS, _READ, _REPORT], give_up)
        if step is None:
            return _out_of_time(seen)
        messages.append(_assistant_message(step))
        for call in step["tool_calls"]:
            if call["name"] == "report":
                try:
                    report = ReportArgs.model_validate_json(call["arguments"] or "{}")
                except ValidationError as error:
                    observation = {"error": f"The report does not fit: {error.errors()[0]['msg']}"}
                else:
                    return _evidence(report, posts, seen)
            elif call["name"] == "read_points":
                observation = _read_points(call["arguments"], posts, points, seen)
            elif call["name"] == "read_post":
                observation = _read(call["arguments"], posts, seen)
            else:
                observation = {"error": f"There is no tool {call['name']!r}. Use read_points, read_post or report."}
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(observation)})

    # A limit ended the reading. The model reports what it found in the points and the posts that it read.
    messages.append({"role": "user", "content": READER_STOP_MESSAGE})
    step = await _step(messages, [_REPORT], give_up)
    if step is None:
        return _out_of_time(seen)
    for call in step["tool_calls"]:
        if call["name"] == "report":
            try:
                report = ReportArgs.model_validate_json(call["arguments"] or "{}")
            except ValidationError:
                break
            return _evidence(report, posts, seen, stopped_by)
    return Evidence(posts_read=list(seen.posts), stopped_by=stopped_by)
