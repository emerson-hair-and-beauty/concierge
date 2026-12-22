"""Backfill conversation themes from `chat_messages` and print usage & commerce reports.

Safe by default:
- `--backfill` classifies historical turns and prints/exports the rollup without
  writing to Supabase unless `--persist` is explicitly passed.
- `--report` summarizes live `conversation_telemetry`, `commerce_events`, and
  `commerce_orders` (or a local `--from-jsonl` file) as Markdown.

Usage examples:
    python -m scripts.telemetry.backfill_and_report --backfill --days 14 --limit 50
    python -m scripts.telemetry.backfill_and_report --backfill --days 30 --persist
    python -m scripts.telemetry.backfill_and_report --report --days 30
    python -m scripts.telemetry.backfill_and_report --report --from-jsonl data/reports/telemetry_backfill.jsonl
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.behaviour.limits import TELEMETRY_WINDOW  # noqa: E402
from app.core.supabase import get_secret_supabase, get_supabase  # noqa: E402
from app.tracking.telemetry.models import ConversationTelemetryRecord  # noqa: E402
from app.tracking.telemetry.store import (  # noqa: E402
    CONVERSATION_TELEMETRY_TABLE,
    build_overview_report,
    fetch_commerce_events,
    fetch_commerce_orders,
    fetch_conversation_telemetry,
    save_conversation_telemetry,
)
from app.tracking.telemetry.tagger import build_turn_telemetry_record  # noqa: E402


def _parse_timestamp(raw: Any) -> Optional[datetime]:
    if not raw or not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def extract_session_turns(
    rows: List[Dict[str, Any]],
    *,
    window: int = TELEMETRY_WINDOW,
) -> List[Dict[str, Any]]:
    """Reconstruct each user turn's message window (plus assistant reply when present)."""
    user_id = next((str(r["user_id"]) for r in rows if r.get("user_id")), "unknown")
    session_id = next((str(r["session_id"]) for r in rows if r.get("session_id")), "unknown")

    turns: List[Dict[str, Any]] = []
    turn_index = 0
    for idx, row in enumerate(rows):
        if row.get("role") != "user":
            continue
        content = str(row.get("content") or "").strip()
        if not content:
            continue
        turn_index += 1

        prior = [
            {"role": str(r.get("role") or "user"), "content": str(r.get("content") or "")}
            for r in rows[:idx]
            if str(r.get("content") or "").strip()
        ]
        window_msgs = prior[-(max(1, window - 1)):] + [{"role": "user", "content": content}]

        assistant_reply = next(
            (str(r.get("content") or "").strip() for r in rows[idx + 1:] if r.get("role") == "assistant"),
            "",
        )
        if assistant_reply:
            window_msgs = window_msgs[-(max(1, window - 1)):] + [{"role": "assistant", "content": assistant_reply}]

        turns.append({
            "user_id": str(row.get("user_id") or user_id),
            "session_id": session_id,
            "turn_index": turn_index,
            "messages": window_msgs,
            "created_at": _parse_timestamp(row.get("created_at")),
        })
    return turns


def load_historical_sessions(
    *,
    days: int = 30,
    session_prefixes: Optional[List[str]] = None,
    max_rows: int = 10000,
) -> Dict[str, List[Dict[str, Any]]]:
    """Load `chat_messages` rows from the last `days` days grouped by `session_id`."""
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, days))).isoformat()
    try:
        client = get_secret_supabase()
    except Exception:
        client = get_supabase()

    rows = (
        client.table("chat_messages")
        .select("session_id, user_id, role, content, created_at")
        .gte("created_at", since)
        .order("created_at", desc=False)
        .limit(max_rows)
        .execute()
        .data
        or []
    )
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        sid = str(row.get("session_id") or "")
        if not sid:
            continue
        if session_prefixes and not any(sid.startswith(prefix) for prefix in session_prefixes):
            continue
        grouped[sid].append(row)

    return {
        sid: msgs
        for sid, msgs in grouped.items()
        if any(m.get("role") == "user" for m in msgs)
    }


def load_existing_turn_keys(session_ids: Iterable[str]) -> Set[Tuple[str, int]]:
    """Return `(session_id, turn_index)` pairs already tagged in `conversation_telemetry`."""
    sids = [s for s in session_ids if s]
    if not sids:
        return set()
    try:
        rows = (
            get_secret_supabase()
            .table(CONVERSATION_TELEMETRY_TABLE)
            .select("session_id, turn_index")
            .in_("session_id", sids[:500])
            .execute()
            .data
            or []
        )
    except Exception:
        return set()

    return {
        (str(r["session_id"]), int(r["turn_index"]))
        for r in rows
        if r.get("session_id") and r.get("turn_index") is not None
    }


async def backfill_turns(
    turns: List[Dict[str, Any]],
    *,
    concurrency: int = 5,
    persist: bool = False,
) -> List[ConversationTelemetryRecord]:
    """Classify a batch of historical turns with bounded concurrency."""
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def _process_one(item: Dict[str, Any]) -> ConversationTelemetryRecord:
        async with semaphore:
            record = await build_turn_telemetry_record(
                user_id=item["user_id"],
                session_id=item["session_id"],
                turn_index=item["turn_index"],
                messages=item["messages"],
                surface="advisor_chat",
                source="backfill",
                created_at=item.get("created_at"),
            )
            if persist:
                await asyncio.to_thread(save_conversation_telemetry, record)
            return record

    return list(await asyncio.gather(*(_process_one(turn) for turn in turns)))


def format_markdown_report(report: Dict[str, Any]) -> str:
    """Format an overview report dictionary as clean Markdown."""
    ov = report.get("overview") or {}
    lines = [
        f"# Emerson Concierge Telemetry Report (Last {report.get('window_days', 30)} Days)",
        "",
        "## Overview",
        f"- **Tagged turns:** {ov.get('tagged_turns', 0)}",
        f"- **Unique sessions:** {ov.get('unique_sessions', 0)}",
        f"- **Unique users:** {ov.get('unique_users', 0)}",
        f"- **Turns outside clinical signals:** {ov.get('turns_outside_clinical_signals', 0)}",
        f"- **Unmet-need turns:** {ov.get('unmet_need_turns', 0)}",
        f"- **Commerce events:** {ov.get('commerce_events', 0)}",
        f"- **Attributed Shopify orders:** {ov.get('attributed_orders', 0)}",
        "",
        "## What People Are Using the App To Do (Jobs-To-Be-Done)",
    ]

    jobs = report.get("jobs_to_be_done") or []
    if not jobs:
        lines.append("_No tagged conversation turns in this window._")
    else:
        lines.append("| Job | Share | Turns | Sessions | Users | Unmet |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for item in jobs:
            lines.append(
                f"| {item['label']} (`{item['job']}`) | {item['share_pct']}% | "
                f"{item['turns']} | {item['unique_sessions']} | {item['unique_users']} | {item['unmet_turns']} |"
            )

    themes = report.get("themes") or {}
    lines.extend(["", "## Recurring Context & Lifestyle Tags"])
    ctx_tags = themes.get("context_tags") or []
    if not ctx_tags:
        lines.append("_No context tags recorded._")
    else:
        for item in ctx_tags:
            lines.append(
                f"- **{item['label']}** (`{item['tag']}`): {item['mentions']} turns "
                f"across {item['unique_users']} users"
            )

    lines.extend(["", "## Emergent Recurring Themes"])
    emergent = themes.get("emergent_themes") or []
    if not emergent:
        lines.append("_No emergent themes recorded._")
    else:
        for item in emergent:
            lines.append(
                f"- `{item['theme']}`: {item['mentions']} turns across {item['unique_users']} users"
            )

    co_occ = themes.get("co_occurrences") or []
    if co_occ:
        lines.extend(["", "## Common Tag Combinations"])
        for item in co_occ[:10]:
            left, right = item["pair"]
            lines.append(f"- `{left}` + `{right}`: {item['count']} turns")

    lines.extend(["", "## Unmet Needs & Catalog / Concierge Gaps"])
    gaps = report.get("unmet_gaps") or []
    if not gaps:
        lines.append("_No unmet needs flagged._")
    else:
        for item in gaps:
            lines.append(
                f"- **[{item['gap_type']}]** {item['gap_detail']} "
                f"(job: `{item['primary_job']}`, {item['occurrences']}x)"
            )

    funnel = report.get("product_funnel") or {}
    products = funnel.get("products") or []
    lines.extend(["", "## Product View-to-Purchase Funnel"])
    if not products:
        lines.append("_No product interaction events recorded._")
    else:
        lines.append("| Product | Shown | Viewed | Clicked | Cart | Purchased |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for prod in products:
            label = prod.get("product_name") or prod.get("product_key")
            lines.append(
                f"| {label} | {prod['shown']} | {prod['viewed']} | "
                f"{prod['clicked']} | {prod['added_to_cart']} | {prod['purchased']} |"
            )

    conversions = report.get("theme_conversions") or []
    if conversions:
        lines.extend(["", "## Themes Driving Product Engagement & Purchases"])
        lines.append("| Theme | Sessions | Viewed/Clicked | Added to Cart | Purchased |")
        lines.append("|---|---:|---:|---:|---:|")
        for conv in conversions:
            lines.append(
                f"| `{conv['theme']}` | {conv['sessions']} | "
                f"{conv['sessions_engaged_product']} | {conv['sessions_added_to_cart']} | "
                f"{conv['sessions_purchased']} |"
            )

    return "\n".join(lines) + "\n"


def _write_jsonl(records: List[ConversationTelemetryRecord], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record.to_db_row(), ensure_ascii=False, default=str) + "\n")


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Concierge telemetry backfill and reporting CLI.")
    parser.add_argument("--backfill", action="store_true", help="Tag historical turns from chat_messages.")
    parser.add_argument("--report", action="store_true", help="Print Markdown summary report.")
    parser.add_argument("--days", type=int, default=30, help="Lookback window in days (default: 30).")
    parser.add_argument("--limit", type=int, default=100, help="Max historical turns to tag in backfill mode.")
    parser.add_argument("--session", action="append", default=[], help="Filter backfill by session_id prefix.")
    parser.add_argument("--concurrency", type=int, default=5, help="Parallel LLM calls during backfill.")
    parser.add_argument("--persist", action="store_true", help="Save backfilled rows to Supabase.")
    parser.add_argument("--force", action="store_true", help="Re-tag turns even if already in conversation_telemetry.")
    parser.add_argument("--jsonl-out", type=Path, help="Optional local JSONL output path for backfilled rows.")
    parser.add_argument("--from-jsonl", type=Path, help="Build report from a local JSONL file instead of Supabase.")
    parser.add_argument("--markdown-out", type=Path, help="Optional path to write the Markdown report.")
    args = parser.parse_args(argv)

    if not args.backfill and not args.report:
        parser.error("Pass --backfill, --report, or both.")

    backfilled_rows: Optional[List[Dict[str, Any]]] = None

    if args.backfill:
        sessions = load_historical_sessions(days=args.days, session_prefixes=args.session or None)
        existing = set() if args.force else load_existing_turn_keys(sessions.keys())

        candidate_turns: List[Dict[str, Any]] = []
        for sid, msgs in sessions.items():
            for turn in extract_session_turns(msgs):
                if (sid, turn["turn_index"]) not in existing:
                    candidate_turns.append(turn)
                    if len(candidate_turns) >= args.limit:
                        break
            if len(candidate_turns) >= args.limit:
                break

        mode_label = "PERSISTING to Supabase" if args.persist else "DRY-RUN (pass --persist to save)"
        print(
            f"[Telemetry Backfill] Found {len(sessions)} sessions, tagging {len(candidate_turns)} turns — {mode_label}"
        )
        records = asyncio.run(
            backfill_turns(candidate_turns, concurrency=args.concurrency, persist=args.persist)
        )
        if args.jsonl_out:
            _write_jsonl(records, args.jsonl_out)
            print(f"[Telemetry Backfill] Wrote {len(records)} rows to {args.jsonl_out}")
        backfilled_rows = [r.to_db_row() for r in records]

    if args.report or backfilled_rows is not None:
        if args.from_jsonl:
            telemetry_rows = _read_jsonl(args.from_jsonl)
            commerce_rows, order_rows = [], []
        elif backfilled_rows is not None and not args.persist:
            telemetry_rows = backfilled_rows
            commerce_rows, order_rows = [], []
        else:
            telemetry_rows = fetch_conversation_telemetry(days=args.days)
            commerce_rows = fetch_commerce_events(days=args.days)
            order_rows = fetch_commerce_orders(days=args.days)

        overview = build_overview_report(
            telemetry_rows,
            commerce_rows,
            order_rows,
            days=args.days,
        )
        markdown = format_markdown_report(overview)
        if args.markdown_out:
            args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_out.write_text(markdown, encoding="utf-8")
            print(f"[Telemetry Report] Wrote Markdown report to {args.markdown_out}")
        print(markdown)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
