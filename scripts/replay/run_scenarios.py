"""Send the scenario set through today's pipeline several times, and record each turn.

Phase 0 of docs/REBUILD_PLAN.md: the baseline. Each scenario runs 3 times by
default, because the models give a different answer on each run. Each run is a
new chat. The turns run one at a time, so the time of each turn is not slowed by
the other turns.

It writes nothing to Supabase (see turn_runner.py). The scenarios hold no guest
data. The output goes to data/baselines/ with the replays, which git ignores.

Cost: one full pipeline run for each scenario and run, which is several model
calls. 35 scenarios x 3 runs is about 105 turns.

Usage:
    python scripts/replay/run_scenarios.py --dry-run
    python scripts/replay/run_scenarios.py
    python scripts/replay/run_scenarios.py --runs 1 --only fg_
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.replay.scenarios import all_scenarios  # noqa: E402
from scripts.replay.turn_runner import MemoryStore, decision_state, run_turn  # noqa: E402

ENGINE = "fixed"   # today's order. Phase 4b adds the loop.


async def run_all(scenarios: list[dict], runs: int) -> list[dict]:
    # One event loop for every turn: the model clients are bound to the loop
    # that first used them.
    results = []
    for scenario in scenarios:
        records = []
        for run in range(1, runs + 1):
            messages = scenario["history"] + [{"role": "user", "content": scenario["message"]}]
            session_id = f"scenario-{scenario['name']}-run{run}"
            record, reply = await run_turn(
                "scenario-runner", session_id, messages, scenario["profile"], scenario["env"], set(),
            )
            record.update({"run": run, "reply": reply})
            records.append(record)
            print(f"  {scenario['name']:<38} run {run}  {record['status']:<13} "
                  f"{decision_state(record) or '-':<30} {record['total_ms'] / 1000:5.1f}s", flush=True)
        results.append({
            "name": scenario["name"],
            "source": scenario["source"],
            "title": scenario["title"],
            "message": scenario["message"],
            "expect_state": scenario["expect_state"],
            "avoid_state": scenario["avoid_state"],
            "good_turn": scenario["good_turn"],
            "runs": records,
        })
    return results


def summarise(results: list[dict]) -> None:
    records = [r for s in results for r in s["runs"]]
    if not records:
        print("No turns were run.")
        return

    statuses = Counter(r["status"] for r in records)
    print(f"\n{len(results)} scenarios, {len(records)} turns: {dict(statuses)}")

    expected = [(s, r) for s in results if s["expect_state"] for r in s["runs"]]
    if expected:
        hits = sum(decision_state(r) == s["expect_state"] for s, r in expected)
        print(f"expected decision state: {hits}/{len(expected)} turns")

    steady = sum(len({decision_state(r) for r in s["runs"]}) == 1 for s in results)
    print(f"same decision state on every run: {steady}/{len(results)} scenarios")

    for s in results:
        if s["avoid_state"]:
            wrong = sum(decision_state(r) == s["avoid_state"] for r in s["runs"])
            print(f"{s['name']}: {s['avoid_state']} on {wrong}/{len(s['runs'])} runs (it must not be)")

    first = [r["first_content_ms"] for r in records if r["first_content_ms"] is not None]
    total = [r["total_ms"] for r in records]
    if first:
        print(f"time to the first word: median {statistics.median(first) / 1000:.1f}s, "
              f"slowest {max(first) / 1000:.1f}s")
    print(f"time for the whole turn: median {statistics.median(total) / 1000:.1f}s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the scenario set through the pipeline.")
    parser.add_argument("--runs", type=int, default=3, help="Runs of each scenario (default 3).")
    parser.add_argument("--only", action="append", default=[], help="Scenario name prefix. Repeat for more.")
    parser.add_argument("--dry-run", action="store_true", help="List the scenarios only. No model calls.")
    args = parser.parse_args()

    scenarios = [s for s in all_scenarios()
                 if not args.only or any(s["name"].startswith(p) for p in args.only)]
    print(f"{len(scenarios)} scenarios x {args.runs} runs = {len(scenarios) * args.runs} turns")
    if args.dry_run:
        for s in scenarios:
            print(f"  {s['name']:<38} {s['source']:<12} expect={s['expect_state'] or '-'}")
        return 0

    with MemoryStore().in_place_of_supabase():
        results = asyncio.run(run_all(scenarios, args.runs))

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                            text=True, cwd=PROJECT_ROOT).stdout.strip()
    target = PROJECT_ROOT / "data" / "baselines"
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = target / f"scenarios_{ENGINE}_{stamp}.json"
    path.write_text(json.dumps({
        "source": "scenarios",
        "engine": ENGINE,
        "runs": args.runs,
        "commit": commit,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "scenarios": results,
    }, indent=1, ensure_ascii=False), encoding="utf-8")

    summarise(results)
    print(f"\nsaved -> {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
