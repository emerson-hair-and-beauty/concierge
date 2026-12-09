"""Send the scenario set through both engines, and compare them against the switch criteria.

Phase 5 of docs/REBUILD_PLAN.md (section 10, "The A/B test"). Each scenario
runs through the fixed plan and the loop, 3 times each by default, because the
models give a different answer on each run. Each run is a new chat with its own
guest and its own memory, so nothing passes from one chat to the next. A
focus-group case is a chat of two turns: its follow-up message is the second
turn. The engines take turns, so a slow minute of a service slows both.

Caution: this script calls the real models and costs money. Each loop turn
calls o3 several times. Run --dry-run first: it lists the chats and makes no
model call. --judge adds one call to the judge model (gpt-5) for each advice
reply.

It writes nothing to Supabase (turn_runner.MemoryStore). The product search and
the stock check are live. The scenarios hold no guest data.

Usage:
    python scripts/replay/compare_engines.py --dry-run
    python scripts/replay/compare_engines.py --runs 1 --only fg_
    python scripts/replay/compare_engines.py --judge

It writes a folder data/comparisons/<time>/ (git ignores it):
- report.md     the switch criteria, the measures of each engine, and the
                focus-group replies to read
- results.json  every turn record and reply
- calls.jsonl   every model call (LLM_LOG_FILE). It holds the prompts.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.core import voice_check  # noqa: E402
from scripts.replay.scenarios import all_scenarios  # noqa: E402
from scripts.replay.turn_runner import MemoryStore, decision_state, run_turn  # noqa: E402

RUNS_DIR = ROOT / "data" / "comparisons"
ENGINES = ("fixed", "loop")

# Switch criterion 4 (docs/REBUILD_PLAN.md, section 10; decision D5): the loop
# starts the reply no more than this many seconds later than the fixed plan, at
# the median.
MAX_EXTRA_FIRST_WORD_SECONDS = 8


# ---------------------------------------------------------------------------
# Running the chats
# ---------------------------------------------------------------------------

def chats_to_run(scenarios: List[Dict], runs: int) -> List[tuple]:
    """(scenario, engine, run) for each chat, with the engines taking turns."""
    return [(s, engine, run) for s in scenarios for run in range(1, runs + 1) for engine in ENGINES]


def _guest_messages(scenario: Dict) -> List[str]:
    return [m for m in (scenario["message"], scenario.get("follow_up")) if m]


def _log_lines(log: Optional[Path]) -> int:
    if not log or not log.exists():
        return 0
    return len(log.read_text(encoding="utf-8").splitlines())


async def run_chat(scenario: Dict, engine: str, run: int, log: Optional[Path] = None) -> Dict:
    """One chat of one scenario through one engine. Each guest message is one turn."""
    store = MemoryStore()
    user_id = f"compare-{engine}-{scenario['name']}-run{run}"
    history, shown, turns = list(scenario["history"]), set(), []
    with store.in_place_of_supabase():
        for message in _guest_messages(scenario):
            messages = history + [{"role": "user", "content": message}]
            first_call = _log_lines(log)
            record, reply = await run_turn(
                user_id, f"{user_id}-chat", messages, scenario["profile"], scenario["env"], shown,
                engine=engine, store=store,
            )
            turns.append({"message": message, "reply": reply, "record": record,
                          "calls": [first_call, _log_lines(log)]})
            history = messages + ([{"role": "assistant", "content": reply}] if reply else [])
    return {
        "scenario": scenario["name"], "source": scenario["source"], "title": scenario["title"],
        "engine": engine, "run": run, "expect_state": scenario["expect_state"],
        "avoid_state": scenario["avoid_state"], "good_turn": scenario["good_turn"], "turns": turns,
    }


# ---------------------------------------------------------------------------
# The measures of one turn
# ---------------------------------------------------------------------------

def _notes(record: Dict, action_type: str) -> List:
    return [a["output"] for a in record["actions"] if a["action_type"] == action_type]


def _guard_reasons(note: Dict) -> List[str]:
    """The guards' reasons in one blocked call: one text in older records, a list since 9 December 2026."""
    reasons = note.get("blocked_by") or []
    return [reasons] if isinstance(reasons, str) else reasons


def model_use(entries: List[Dict], record: Dict) -> Dict[str, Dict[str, int]]:
    """Calls and tokens of each model in one turn.

    The call log has tokens for the tool calls (o3 and the blog reader). The
    writer's tokens come from the turn record. The detectors and the embeddings
    log no tokens, so only their calls count.
    """
    use: Dict[str, Dict[str, int]] = {}

    def add(model: str, calls: int, usage: Optional[Dict]) -> None:
        row = use.setdefault(model, {"calls": 0, "tokens_in": 0, "tokens_out": 0})
        row["calls"] += calls
        row["tokens_in"] += (usage or {}).get("prompt_tokens", 0)
        row["tokens_out"] += (usage or {}).get("completion_tokens", 0)

    for entry in entries:
        response = entry.get("response")
        usage = response.get("usage") if isinstance(response, dict) and entry["kind"] != "stream_text" else None
        add(entry["model"], 1, usage)
    for compose in _notes(record, "compose_response"):
        for item in compose.get("token_usage", []):
            add(item["model"], 0, item["usage"])
    return use


def turn_summary(turn: Dict, entries: List[Dict]) -> Dict:
    record = turn["record"]
    shown = _notes(record, "show_products")
    plans = _notes(record, "delivery_plan")
    return {
        "status": record["status"],                       # "completed" (advice), "clarification" or "error"
        "advised": record["status"] == "completed",
        "decision_state": decision_state(record),
        "engine_pick": next(iter(_notes(record, "engine_pick")), None),
        "fallback": bool(_notes(record, "fallback")),
        "blocked_by": [
            reason for n in _notes(record, "tool_call") if n.get("status") == "blocked"
            for reason in _guard_reasons(n)
        ],
        "products": len(shown[-1]) if shown else 0,
        # A question arrives whole at the end of the turn, so its first word comes at the end.
        "first_word_ms": record["first_content_ms"] if record["first_content_ms"] is not None else record["total_ms"],
        "total_ms": record["total_ms"],
        "voice_breaks": sorted({v["category"] for v in voice_check.check(turn["reply"])}) if turn["reply"] else [],
        "delivery_plan": plans[-1] if plans else None,
        "model_use": model_use(entries, record),
    }


def _final_state(chat: Dict) -> str:
    """The decision state of the last advice in the chat, or "asked" when no turn advised."""
    advised = [t["summary"]["decision_state"] for t in chat["turns"] if t["summary"]["advised"]]
    return advised[-1] if advised else "asked"


# ---------------------------------------------------------------------------
# The measures of one engine
# ---------------------------------------------------------------------------

def _median(values: List[float]) -> Optional[float]:
    return round(statistics.median(values), 1) if values else None


def _median_s(milliseconds: List[int]) -> Optional[float]:
    return _median([ms / 1000 for ms in milliseconds])


def _mean(values: List[float]) -> Optional[float]:
    return round(statistics.mean(values), 2) if values else None


def _fixtures(chats: List[Dict]) -> Dict[str, int]:
    """Expert fixtures: the final advice of each chat against the expected state."""
    counts = Counter()
    for chat in chats:
        if chat["expect_state"]:
            state = _final_state(chat)
            counts["asked" if state == "asked" else "right" if state == chat["expect_state"] else "wrong"] += 1
    return {"right": counts["right"], "wrong": counts["wrong"], "asked": counts["asked"]}


def _steady(chats: List[Dict]) -> Dict[str, int]:
    """Scenarios that end with the same decision state on every run."""
    by_scenario: Dict[str, set] = {}
    for chat in chats:
        by_scenario.setdefault(chat["scenario"], set()).add(_final_state(chat))
    return {"same": sum(len(states) == 1 for states in by_scenario.values()), "scenarios": len(by_scenario)}


def _model_totals(turns: List[Dict]) -> Dict[str, Dict[str, int]]:
    totals: Dict[str, Dict[str, int]] = {}
    for turn in turns:
        for model, row in turn["model_use"].items():
            total = totals.setdefault(model, {"calls": 0, "tokens_in": 0, "tokens_out": 0})
            for key in total:
                total[key] += row[key]
    return totals


def engine_summary(chats: List[Dict]) -> Dict:
    turns = [t["summary"] for chat in chats for t in chat["turns"]]
    advice = [t for t in turns if t["advised"]]
    picked = [t for t in advice if t["engine_pick"]]
    judged = [t["judge"] for chat in chats for t in chat["turns"] if t.get("judge")]
    return {
        "chats": len(chats),
        "turns": len(turns),
        "advice": len(advice),
        "questions": sum(t["status"] == "clarification" for t in turns),
        "errors": sum(t["status"] == "error" for t in turns),
        "fallbacks": sum(t["fallback"] for t in turns),
        "first_turn_asked": sum(chat["turns"][0]["summary"]["status"] == "clarification" for chat in chats),
        "fixtures": _fixtures(chats),
        "avoid_hits": sum(
            any(t["summary"]["advised"] and t["summary"]["decision_state"] == chat["avoid_state"] for t in chat["turns"])
            for chat in chats if chat["avoid_state"]
        ),
        "avoid_chats": sum(1 for chat in chats if chat["avoid_state"]),
        "steady": _steady(chats),
        "engine_pick_agrees": (sum(t["decision_state"] == t["engine_pick"] for t in picked), len(picked)),
        "guards": dict(Counter(reason for t in turns for reason in t["blocked_by"]).most_common()),
        "products_per_advice": _median([t["products"] for t in advice]),
        "voice_breaks": sum(bool(t["voice_breaks"]) for t in turns),
        "first_word_s": _median_s([t["first_word_ms"] for t in turns]),
        "first_word_advice_s": _median_s([t["first_word_ms"] for t in advice]),
        "total_s": _median_s([t["total_ms"] for t in turns]),
        "models": _model_totals(turns),
        "judge_average": _mean([j["average"] for j in judged]),
        "judge_lowest": _mean([j["lowest"] for j in judged]),
        "judged": len(judged),
    }


# ---------------------------------------------------------------------------
# The switch criteria (docs/REBUILD_PLAN.md, section 10)
# ---------------------------------------------------------------------------

def switch_criteria(fixed: Dict, loop: Dict) -> List[Dict]:
    """Each criterion with a result: "pass", "fail", "not measured" or "needs a person"."""
    out = []

    if fixed["judged"] and loop["judged"]:
        ok = loop["judge_average"] >= fixed["judge_average"]
        out.append({"criterion": "1. Reply quality: the same as the fixed plan, or higher",
                    "result": "pass" if ok else "fail",
                    "detail": f"judge average {loop['judge_average']} (loop) against {fixed['judge_average']} (fixed)"})
    else:
        out.append({"criterion": "1. Reply quality: the same as the fixed plan, or higher",
                    "result": "not measured", "detail": "run with --judge"})

    fixtures = loop["fixtures"]
    if sum(fixtures.values()):
        out.append({"criterion": "2. No wrong decision state on the expert fixtures",
                    "result": "pass" if fixtures["wrong"] == 0 else "fail",
                    "detail": f"loop: {fixtures['right']} right, {fixtures['wrong']} wrong, {fixtures['asked']} asked "
                              f"a question; fixed: {fixed['fixtures']['wrong']} wrong"})
    else:
        out.append({"criterion": "2. No wrong decision state on the expert fixtures",
                    "result": "not measured", "detail": "no scenario with an expected state ran"})

    if loop["avoid_chats"]:
        result = "fail" if loop["avoid_hits"] else "needs a person"
        out.append({"criterion": "3. The three focus-group problems are fixed",
                    "result": result,
                    "detail": f"the loop advised a wrong state in {loop['avoid_hits']} of {loop['avoid_chats']} chats. "
                              "Read the focus-group replies below for the rest."})
    else:
        out.append({"criterion": "3. The three focus-group problems are fixed",
                    "result": "not measured", "detail": "no focus-group case ran"})

    if fixed["first_word_s"] is not None and loop["first_word_s"] is not None:
        extra = round(loop["first_word_s"] - fixed["first_word_s"], 1)
        out.append({"criterion": f"4. The reply starts at most {MAX_EXTRA_FIRST_WORD_SECONDS} s later, at the median",
                    "result": "pass" if extra <= MAX_EXTRA_FIRST_WORD_SECONDS else "fail",
                    "detail": f"loop {loop['first_word_s']} s, fixed {fixed['first_word_s']} s: {extra:+} s"})
    else:
        out.append({"criterion": f"4. The reply starts at most {MAX_EXTRA_FIRST_WORD_SECONDS} s later, at the median",
                    "result": "not measured", "detail": "no turn ran"})

    out.append({"criterion": "5. Mrs Eve prefers the loop, or rates it the same, in a blind review",
                "result": "needs a person", "detail": "Mrs Eve reads the replies blind"})
    return out


# ---------------------------------------------------------------------------
# The judge (optional, paid)
# ---------------------------------------------------------------------------

def judge_replies(chats: List[Dict]) -> None:
    """Score each advice reply with the tone judge. One judge call for each reply."""
    from scripts.review import tone_judge

    for chat in chats:
        for turn in chat["turns"]:
            summary = turn["summary"]
            if not summary["advised"] or not turn["reply"]:
                continue
            plan = summary["delivery_plan"] or {}
            turn["judge"] = tone_judge.judge(turn["reply"], {
                "customer said": turn["message"],
                "decision state": summary["decision_state"],
                "tone": plan.get("tone_profile"),
                "required length": plan.get("response_depth"),
            })


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def _row(label: str, fixed, loop) -> str:
    return f"| {label} | {fixed} | {loop} |"


def _measure_rows(fixed: Dict, loop: Dict) -> List[str]:
    def fixtures(s: Dict) -> str:
        f = s["fixtures"]
        return f"{f['right']} right, {f['wrong']} wrong, {f['asked']} asked"

    def steady(s: Dict) -> str:
        return f"{s['steady']['same']} of {s['steady']['scenarios']}"

    agrees, picked = loop["engine_pick_agrees"]
    return [
        "| Measure | Fixed plan | Loop |", "|---|---|---|",
        _row("Chats, turns", f"{fixed['chats']}, {fixed['turns']}", f"{loop['chats']}, {loop['turns']}"),
        _row("Advice, questions, errors", f"{fixed['advice']}, {fixed['questions']}, {fixed['errors']}",
             f"{loop['advice']}, {loop['questions']}, {loop['errors']}"),
        _row("Turns the fixed plan took over", "-", loop["fallbacks"]),
        _row("Chats that start with a question", fixed["first_turn_asked"], loop["first_turn_asked"]),
        _row("Expert fixtures (final advice)", fixtures(fixed), fixtures(loop)),
        _row("Same decision state on every run", steady(fixed), steady(loop)),
        _row("Advice that agrees with the engine's own pick", "-", f"{agrees} of {picked}"),
        _row("Guard blocks", sum(fixed["guards"].values()), sum(loop["guards"].values())),
        _row("Product cards on an advice turn (median)", fixed["products_per_advice"], loop["products_per_advice"]),
        _row("Turns that break a word rule", fixed["voice_breaks"], loop["voice_breaks"]),
        _row("Seconds to the first word (median)", fixed["first_word_s"], loop["first_word_s"]),
        _row("Seconds to the first word, advice only (median)", fixed["first_word_advice_s"],
             loop["first_word_advice_s"]),
        _row("Seconds for the whole turn (median)", fixed["total_s"], loop["total_s"]),
        _row("Judge average, lowest (mean)", f"{fixed['judge_average']}, {fixed['judge_lowest']}",
             f"{loop['judge_average']}, {loop['judge_lowest']}"),
    ]


def _model_rows(summaries: Dict[str, Dict]) -> List[str]:
    rows = ["| Engine | Model | Calls | Tokens in | Tokens out |", "|---|---|---|---|---|"]
    for engine, summary in summaries.items():
        for model, use in sorted(summary["models"].items()):
            rows.append(f"| {engine} | {model} | {use['calls']} | {use['tokens_in']:,} | {use['tokens_out']:,} |")
    rows.append("")
    rows.append("The detectors and the embeddings log no tokens, so only their calls count.")
    return rows


def _chat_text(chat: Dict) -> List[str]:
    out = [f"**{chat['engine']}, run {chat['run']}** (final: {_final_state(chat)})", ""]
    for turn in chat["turns"]:
        out.append(f"> **Guest:** {turn['message']}")
        out.append(">")
        state = turn["summary"]["decision_state"] if turn["summary"]["advised"] else "a question"
        reply = (turn["reply"] or "(no reply)").replace("\n", "\n> ")
        out += [f"> **Concierge** ({state}): {reply}", ""]
    return out


def write_report(run_dir: Path, chats: List[Dict], summaries: Dict[str, Dict], meta: Dict) -> Path:
    criteria = switch_criteria(summaries["fixed"], summaries["loop"])
    out = [f"# Engine comparison, {run_dir.name}", "",
           f"Commit `{meta['commit']}`. {meta['scenarios']} scenarios, {meta['runs']} run(s) of each, "
           "through the fixed plan and the loop. Nothing was saved to Supabase.", "",
           "## The switch criteria", "", "| Criterion | Result | Detail |", "|---|---|---|"]
    out += [f"| {c['criterion']} | {c['result']} | {c['detail']} |" for c in criteria]
    out += ["", "## The measures", ""] + _measure_rows(summaries["fixed"], summaries["loop"])

    out += ["", "## Guard blocks", ""]
    for engine, summary in summaries.items():
        for reason, count in summary["guards"].items():
            out.append(f"- {engine}, {count} times: {reason}")
    if not any(s["guards"] for s in summaries.values()):
        out.append("No guard blocked a pick.")

    out += ["", "## Model calls", ""] + _model_rows(summaries)

    misses = [c for c in chats if c["expect_state"] and _final_state(c) not in (c["expect_state"], "asked")]
    out += ["", "## Expert fixtures with a wrong decision state", ""]
    out += [f"- {c['scenario']} ({c['engine']}, run {c['run']}): expected {c['expect_state']}, "
            f"got {_final_state(c)}" for c in misses] or ["None."]

    out += ["", "## The focus-group chats", ""]
    for scenario in dict.fromkeys(c["scenario"] for c in chats if c["source"] == "focus_group"):
        group = [c for c in chats if c["scenario"] == scenario]
        out += [f"### {group[0]['title']}", "", f"A good turn: {group[0]['good_turn']}", ""]
        for chat in group:
            out += _chat_text(chat)
    path = run_dir / "report.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _say(text: str) -> None:
    print(text, flush=True)


def _ending(summary: Dict) -> str:
    """How a turn ended, for the progress line: its decision state, or "question"."""
    if not summary["advised"]:
        return "question"
    return summary["decision_state"] or "-"


async def run_all(plan: List[tuple], log: Optional[Path]) -> List[Dict]:
    # One event loop for every chat: the model clients are bound to the loop that first used them.
    chats = []
    entries: List[Dict] = []
    for number, (scenario, engine, run) in enumerate(plan, start=1):
        chat = await run_chat(scenario, engine, run, log)
        if log and log.exists():
            entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        for turn in chat["turns"]:
            first, last = turn["calls"]
            turn["summary"] = turn_summary(turn, entries[first:last])
        chats.append(chat)
        ends = ", ".join(_ending(t["summary"]) for t in chat["turns"])
        _say(f"  {number}/{len(plan)}  {scenario['name']:<36} {engine:<5} run {run}  {ends}")
    return chats


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=3, help="Runs of each scenario on each engine (default 3).")
    parser.add_argument("--only", action="append", default=[], help="Scenario name prefix. Repeat for more.")
    parser.add_argument("--judge", action="store_true", help="Score each advice reply with the tone judge (paid).")
    parser.add_argument("--dry-run", action="store_true", help="List the chats only. No model calls.")
    args = parser.parse_args(argv)

    scenarios = [s for s in all_scenarios() if not args.only or any(s["name"].startswith(p) for p in args.only)]
    plan = chats_to_run(scenarios, args.runs)
    turns = sum(len(_guest_messages(s)) for s, _, _ in plan)
    _say(f"{len(scenarios)} scenarios x {args.runs} run(s) x {len(ENGINES)} engines = {len(plan)} chats, {turns} turns"
         + (", and a judge call for each advice reply" if args.judge else ""))
    if args.dry_run:
        for s in scenarios:
            _say(f"  {s['name']:<36} {s['source']:<12} turns={len(_guest_messages(s))} "
                 f"expect={s['expect_state'] or '-'} avoid={s['avoid_state'] or '-'}")
        _say("No model calls were made.")
        return 0

    run_dir = RUNS_DIR / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True)
    log = run_dir / "calls.jsonl"
    os.environ["LLM_LOG_FILE"] = str(log)
    chats = asyncio.run(run_all(plan, log))
    if args.judge:
        _say("Judging the advice replies...")
        judge_replies(chats)

    summaries = {engine: engine_summary([c for c in chats if c["engine"] == engine]) for engine in ENGINES}
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                            cwd=ROOT).stdout.strip()
    (run_dir / "results.json").write_text(json.dumps(
        {"commit": commit, "runs": args.runs, "summaries": summaries, "chats": chats},
        indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    report = write_report(run_dir, chats, summaries, {"commit": commit, "runs": args.runs,
                                                      "scenarios": len(scenarios)})
    _say(f"Report: {report.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
