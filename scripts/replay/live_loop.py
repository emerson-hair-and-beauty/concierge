"""Run the loop live on the three focus-group cases, and log every model call locally.

docs/REBUILD_PLAN.md, phase 4b ("a live run of 3 scenarios ends with a reply").

Caution: this script calls the real models (o3, gpt-4.1-mini and gpt-4.1) and
costs money, about 10 US cents for each turn. It runs 6 turns: two for each case.

Usage:
    python scripts/replay/live_loop.py            # run the 6 turns
    python scripts/replay/live_loop.py --dry-run  # list the turns; no model calls

It writes a folder data/loop_runs/<time>/:
- transcript.md  the chats, and each model call of each turn: what the code
                 sent to the model, and what the model answered
- calls.jsonl    the same calls in full, one JSON line for each (LLM_LOG_FILE)
- console.log    what the app printed during the run
- turns.json     the turn records

Nothing goes to Supabase: MemoryStore keeps the guest's memory in this process.
The product search and the stock check are live.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.chat.models import TurnContext  # noqa: E402
from app.chat.turn.loop import run_loop  # noqa: E402
from app.chat.turn.turn_record import TurnRecorder  # noqa: E402
from scripts.replay.scenarios import FOCUS_GROUP_CASES  # noqa: E402
from scripts.replay.turn_runner import MemoryStore  # noqa: E402

RUNS = ROOT / "data" / "loop_runs"

# The guest's second message in each case. It gives the facts that a good first
# turn asks for, so the second turn shows how the loop uses its memory.
FOLLOW_UPS = {
    "fg_low_porosity_buildup": "I use shea butter and a thick cream every wash day. I have never used a clarifying shampoo.",
    "fg_clarified_last_week": "I used the clarifying shampoo last Sunday. I live in Dubai and I wash with the tap water.",
    "fg_full_routine": "My hair gets dry and frizzy, and my curls drop by the afternoon.",
}


def _say(text: str) -> None:
    """Progress for the terminal. The app's own prints go to console.log."""
    print(text, file=sys.__stdout__, flush=True)


async def _loop_turn(store: MemoryStore, case: Dict, session_id: str, messages: List[Dict], shown: set) -> Dict:
    user_id = f"live-guest-{case['name']}"
    recorder = TurnRecorder(user_id, session_id, engine="loop")
    ctx = TurnContext(user_id, session_id, messages, case["profile"], case["env"], shown_product_ids=shown,
                      execution_id=recorder.execution_id)
    events, reply = [], ""
    async for line in run_loop(ctx, recorder):
        event = json.loads(line)
        recorder.observe(event)
        events.append(event)
        if event["type"] == "content":
            reply += event["content"]
        elif event["type"] == "clarification":
            reply = event["content"]["question"]
        elif event["type"] == "products":
            shown.update(p["id"] for p in event["content"])
    # The harness saves in the background. The next turn must read those saves.
    await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()])
    record = recorder.finish()
    store.record_turn(session_id, record["status"])
    return {"record": record, "events": events, "reply": reply}


def _lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


async def run(run_dir: Path) -> List[Dict]:
    log = run_dir / "calls.jsonl"
    os.environ["LLM_LOG_FILE"] = str(log)
    store, turns = MemoryStore(), []
    with store.in_place_of_supabase(), open(run_dir / "console.log", "w", encoding="utf-8") as console, \
            contextlib.redirect_stdout(console):
        for case in FOCUS_GROUP_CASES:
            session_id = f"live-{case['name']}-{run_dir.name}"
            history, shown = list(case["history"]), set()
            for number, message in enumerate([case["message"], FOLLOW_UPS[case["name"]]], start=1):
                messages = history + [{"role": "user", "content": message}]
                _say(f"{case['name']}, turn {number}: running...")
                first_call = _lines(log)
                turn = await _loop_turn(store, case, session_id, messages, shown)
                turns.append({"case": case, "number": number, "message": message, "messages": messages,
                              "calls": (first_call, _lines(log)), **turn})
                _say(f"  done in {turn['record']['total_ms'] / 1000:.1f} s, status {turn['record']['status']}")
                history = messages + ([{"role": "assistant", "content": turn["reply"]}] if turn["reply"] else [])
    return turns


# ---------------------------------------------------------------------------
# The transcript
# ---------------------------------------------------------------------------

FENCE = "~~~~"


def _block(text: str, language: str = "text") -> str:
    return f"{FENCE}{language}\n{text}\n{FENCE}"


def _folded(summary: str, text: str, language: str = "text") -> str:
    return f"<details><summary>{summary}</summary>\n\n{_block(text, language)}\n\n</details>"


def _pretty(value) -> str:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return value
    return json.dumps(value, indent=2, ensure_ascii=False)


def _purpose(entry: Dict) -> str:
    request = entry["request"]
    if entry["kind"] == "generate_json":
        prompt = request["prompt"]
        if "Signal Definitions:" in prompt:
            return "the signal detector"
        if "Signals to reason against:" in prompt:
            return "the signal detector, second check (used only when the first finds nothing)"
        if "conversation analyst" in prompt:
            return "the intent detector"
        return "a JSON call"
    if entry["kind"] == "call_with_tools":
        system = request["messages"][0]["content"]
        return "the blog reader" if system.startswith("You read the Emerson blog") else "the loop model"
    return {
        "stream_text": "the reply writer",
        "generate_reasoning_json": "the thesis step (the fixed plan, after a fallback)",
        "embed": "an embedding for the product search",
    }.get(entry["kind"], entry["kind"])


def _message(message: Dict) -> str:
    role = message["role"]
    if role == "assistant":
        calls = "\n".join(f"- {c['function']['name']}: {c['function']['arguments']}" for c in message.get("tool_calls", []))
        return f"**assistant (the model's earlier tool calls):**\n{calls}"
    content = message.get("content") or ""
    label = "tool result" if role == "tool" else role
    if len(content) > 1500:
        return _folded(f"<b>{label}</b> ({len(content):,} characters)", _pretty(content), "json" if role == "tool" else "text")
    return f"**{label}:**\n\n{_block(_pretty(content), 'json' if role == 'tool' else 'text')}"


def _tool_call_entry(entry: Dict, sent: Dict[str, int], system_prompts: Dict[str, str]) -> List[str]:
    messages = entry["request"]["messages"]
    system = messages[0]["content"]
    conversation = system[:40] + (messages[1]["content"][:200] if len(messages) > 1 else "")
    start = sent.get(conversation, 0)
    sent[conversation] = len(messages)
    out = []
    if start == 0:
        name = "the blog reader" if system.startswith("You read the Emerson blog") else "the loop model"
        system_prompts[name] = system
        out.append(f"*The system prompt of {name} is at the end of this file.*")
        start = 1
    out.append(f"**Sent:** the tools {', '.join(entry['request']['tools'])}, and these new messages:")
    out += [_message(m) for m in messages[start:]]
    response = entry["response"]
    if "error" in response:
        out.append(f"**Answer: an error.** {response['error']}")
        return out
    calls = "\n\n".join(f"`{c['name']}`\n\n{_block(_pretty(c['arguments']), 'json')}" for c in response["tool_calls"])
    usage = response.get("usage") or {}
    out.append(f"**Answer** ({usage.get('prompt_tokens', 0):,} tokens in, {usage.get('completion_tokens', 0):,} out):"
               f"\n\n{calls or '(no tool call)'}")
    if response.get("content"):
        out.append(_block(response["content"]))
    return out


def _entry(number: int, entry: Dict, sent: Dict[str, int], system_prompts: Dict[str, str]) -> str:
    head = f"#### {number}. {_purpose(entry)} ({entry['model']}, {entry['ms']:,} ms)"
    response, request = entry["response"], entry["request"]
    if entry["kind"] == "call_with_tools":
        body = _tool_call_entry(entry, sent, system_prompts)
    elif entry["kind"] == "embed":
        body = [f"**Sent:** {_block(request['text'])}", f"**Answer:** a vector of {response.get('dimensions')} numbers"]
    elif entry["kind"] == "stream_text":
        usage = response.get("usage") or {}
        body = [_folded(f"Sent: the writer's prompt ({len(request['prompt']):,} characters)", request["prompt"]),
                f"**Answer** ({usage.get('prompt_tokens', 0):,} tokens in, {usage.get('completion_tokens', 0):,} out):",
                _block(response.get("text", "") + (f"\n\nERROR: {response['error']}" if "error" in response else ""))]
    else:
        body = [_folded(f"Sent: the prompt ({len(request['prompt']):,} characters)", request["prompt"]),
                "**Answer:**", _block(_pretty(response), "json")]
    return "\n\n".join([head] + body)


def _turn_summary(turn: Dict) -> Dict:
    record = turn["record"]
    actions = record["actions"]
    fallback = next((a["output"] for a in actions if a["action_type"] == "fallback"), None)
    strategy = next((e["content"]["decision_state"] for e in reversed(turn["events"]) if e["type"] == "strategy"), None)
    ended = "error" if record["status"] == "error" else "fixed plan (fallback)" if fallback else \
        "a question" if record["status"] == "clarification" else "advice"
    return {
        "ended": ended,
        "decision_state": strategy or "-",
        "engine_pick": next((a["output"] for a in actions if a["action_type"] == "engine_pick"), "-"),
        "steps": sum(1 for a in actions if a["action_type"] == "loop_model"),
        "first_word_s": (record["first_content_ms"] or record["total_ms"]) / 1000,
        "fallback": fallback,
    }


def write_transcript(run_dir: Path, turns: List[Dict]) -> Path:
    entries = [json.loads(line) for line in (run_dir / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    sent: Dict[str, int] = {}
    system_prompts: Dict[str, str] = {}
    out = [f"# Live loop run, {run_dir.name}", "",
           "The loop ran on the three focus-group cases, two turns each, with the real models. "
           "Nothing was saved to Supabase.", "",
           "| Case | Turn | Ended with | Decision state | Engine's own pick | Model steps | Seconds before the reply |",
           "|---|---|---|---|---|---|---|"]
    for turn in turns:
        s = _turn_summary(turn)
        out.append(f"| {turn['case']['name']} | {turn['number']} | {s['ended']} | {s['decision_state']} | "
                   f"{s['engine_pick']} | {s['steps']} | {s['first_word_s']:.1f} |")

    for turn in turns:
        s = _turn_summary(turn)
        case = turn["case"]
        out += ["", "---", "", f"## {case['name']}, turn {turn['number']}", "", f"*{case['title']}.* "
                f"A good turn: {case['good_turn']}", "", "### The chat so far", ""]
        out += [f"- **{'Guest' if m['role'] == 'user' else 'Concierge'}:** {m['content']}" for m in turn["messages"]]
        out += ["", "### The model calls of this turn", ""]
        first, last = turn["calls"]
        out += [_entry(n, entries[i], sent, system_prompts) + "\n" for n, i in enumerate(range(first, last), start=1)]
        out += ["### What the website got", ""]
        for event in turn["events"]:
            if event["type"] in ("status", "trace", "thesis", "strategy", "products", "clarification", "fallback", "error"):
                content = event["content"]
                if event["type"] == "strategy":
                    content = content["decision_state"]
                elif event["type"] == "products":
                    content = ", ".join(p["name"] for p in content)
                out.append(f"- `{event['type']}`: {json.dumps(content, ensure_ascii=False) if isinstance(content, dict) else content}")
        out += ["", "### The reply", "", _block(turn["reply"] or "(no reply)")]
        if s["fallback"]:
            out += ["", f"**The fixed plan took the turn:** {s['fallback']}"]

    out += ["", "---", "", "## The system prompts", ""]
    for name, prompt in system_prompts.items():
        out += [_folded(f"The system prompt of {name} ({len(prompt):,} characters)", prompt), ""]
    path = run_dir / "transcript.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list the turns; no model calls")
    if parser.parse_args().dry_run:
        for case in FOCUS_GROUP_CASES:
            print(f"{case['name']}:\n  turn 1: {case['message']}\n  turn 2: {FOLLOW_UPS[case['name']]}")
        print("No model calls were made.")
        return
    run_dir = RUNS / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True)
    turns = asyncio.run(run(run_dir))
    (run_dir / "turns.json").write_text(json.dumps(
        [{"case": t["case"]["name"], "number": t["number"], "reply": t["reply"], "record": t["record"]} for t in turns],
        indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    _say(f"Transcript: {write_transcript(run_dir, turns)}")


if __name__ == "__main__":
    main()
