"""Phase 4a check: the situation records fill, and the detector gives the same labels as before.

docs/REBUILD_PLAN.md, phase 4a, "done when". For each scenario of the set, it
runs get_history and detect_signals as the fixed plan does. The harness then
saves the labels as situation records, in memory (turn_runner.MemoryStore). The
script writes nothing to Supabase.

It reports:
- the labels of each scenario against the labels of the phase 0 baseline
  (data/baselines/scenarios_fixed_*.json, 3 runs each). The detector prompt now
  asks for a quote for each label, so the labels must stay the same,
- each saved record, with its quote and its source,
- each label that is on but has no record: the guest's words did not show it,
  word for word.

Cost: for each scenario, one signal detector call and one intent call
(gpt-4.1-mini), and a fallback call when the first call finds nothing. The set
has about 35 scenarios. Run it only when the owner agrees to the cost.

Usage:
    python scripts/replay/check_situation.py --dry-run
    python scripts/replay/check_situation.py
    python scripts/replay/check_situation.py --only fg_
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import glob
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from app.chat.models import TurnContext  # noqa: E402
from app.chat.tools.detect_signals import tool as detect_signals  # noqa: E402
from app.chat.tools.detect_signals.signal_detector import LABEL_NAMES  # noqa: E402
from app.chat.tools.get_history import tool as get_history  # noqa: E402
from app.chat.turn import harness  # noqa: E402
from scripts.replay.scenarios import all_scenarios  # noqa: E402
from scripts.replay.turn_runner import MemoryStore  # noqa: E402

BASELINES = PROJECT_ROOT / "data" / "baselines"


def _baseline_labels() -> dict[str, list[list[str]]]:
    """The labels of each scenario in the newest baseline: one list for each run."""
    files = sorted(glob.glob(str(BASELINES / "scenarios_fixed_*.json")))
    if not files:
        return {}
    labels = {}
    for scenario in json.loads(Path(files[-1]).read_text(encoding="utf-8"))["scenarios"]:
        labels[scenario["name"]] = [
            sorted(k for k in LABEL_NAMES if action["output"]["signals"].get(k))
            for run in scenario["runs"]
            for action in run["actions"] if action["action_type"] == "detect_signals"
        ]
    return labels


async def _check(scenario: dict, store: MemoryStore) -> dict:
    name = scenario["name"]
    ctx = TurnContext(
        user_id=f"situation-check-{name}",
        session_id=f"situation-check-{name}",
        messages=scenario["history"] + [{"role": "user", "content": scenario["message"]}],
        profile=scenario["profile"],
        env=scenario["env"],
        execution_id=f"situation-check-{name}",
    )
    with contextlib.redirect_stdout(io.StringIO()):
        history = await get_history.run(get_history.Input(), ctx)
        detection = await detect_signals.run(detect_signals.Input(), ctx)
        harness.remember_observations(ctx, detection.signals, detection.quotes, detection.corrections,
                                      history.situation)
        # Wait for the background saves of this scenario.
        await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()])
    records = store.get_active_records(ctx.user_id)
    on = sorted(k for k in LABEL_NAMES if getattr(detection.signals, k))
    return {
        "name": name,
        "labels": on,
        "records": [{"field": r.field, "value": r.value, "quote": r.quote, "source": r.source} for r in records],
        "labels_without_a_record": sorted(set(on) - {r.field for r in records}),
    }


async def check_all(scenarios: list[dict]) -> list[dict]:
    store = MemoryStore()
    results = []
    with store.in_place_of_supabase():
        for scenario in scenarios:
            results.append(await _check(scenario, store))
    return results


def report(results: list[dict], baseline: dict[str, list[list[str]]]) -> None:
    same = 0
    for result in results:
        runs = baseline.get(result["name"], [])
        matches = result["labels"] in runs
        same += matches
        print(f"  {result['name']:<38} {'same' if matches else 'DIFFERS':<8} now {result['labels']}"
              + ("" if matches else f"  baseline {runs}"))
        for record in result["records"]:
            print(f"      record {record['field']} = {record['value']}  quote: {record['quote']!r}  source: {record['source']}")
        if result["labels_without_a_record"]:
            print(f"      no record (no quote in the guest's words): {result['labels_without_a_record']}")
    print(f"\n{same} of {len(results)} scenarios have the same labels as a baseline run.")
    saved = sum(len(r["records"]) for r in results)
    missing = sum(len(r["labels_without_a_record"]) for r in results)
    print(f"{saved} records saved, each with a quote and a source. {missing} labels had no quote to save.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--only", help="run only the scenarios whose name starts with this text")
    parser.add_argument("--dry-run", action="store_true", help="list the scenarios; call no model")
    args = parser.parse_args()

    scenarios = [s for s in all_scenarios() if not args.only or s["name"].startswith(args.only)]
    baseline = _baseline_labels()
    print(f"{len(scenarios)} scenarios. Baseline labels found for {sum(s['name'] in baseline for s in scenarios)}.")
    if args.dry_run:
        for scenario in scenarios:
            print(f"  {scenario['name']}")
        print(f"About {2 * len(scenarios)} to {3 * len(scenarios)} gpt-4.1-mini calls.")
        return

    results = asyncio.run(check_all(scenarios))
    report(results, baseline)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = BASELINES / f"situation_check_{stamp}.json"
    out.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {out.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
