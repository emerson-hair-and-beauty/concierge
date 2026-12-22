"""Supabase persistence and rollups for conversation telemetry and commerce events.

All writes use `safe_call` so telemetry failures never take down a live request.
Both the read-only summary API and the CLI report script share the rollup
calculators here to maintain a single source of truth.
"""
from __future__ import annotations

import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations
from typing import Any, Dict, Iterable, List, Optional

from app.core.resilience import safe_call
from app.core.supabase import _client, get_secret_supabase
from app.tracking.telemetry.models import (
    CONTEXT_TAG_LABELS,
    JOB_LABELS,
    CommerceOrderRecord,
    ConversationTelemetryRecord,
)

CONVERSATION_TELEMETRY_TABLE = "conversation_telemetry"
COMMERCE_EVENTS_TABLE = "commerce_events"
COMMERCE_ORDERS_TABLE = "commerce_orders"


def _telemetry_supabase():
    """Return the service-role Supabase client (`SUPABASE_SECRET_KEY` or `SUPABASE_SERVICE_ROLE_KEY`)."""
    if not os.getenv("SUPABASE_SECRET_KEY") and os.getenv("SUPABASE_SERVICE_ROLE_KEY"):
        return _client("service_role_instance", "SUPABASE_SERVICE_ROLE_KEY")
    return get_secret_supabase()


def save_conversation_telemetry(record: ConversationTelemetryRecord) -> bool:
    """Persist one tagged turn idempotently to `conversation_telemetry`."""
    row = record.to_db_row()

    def _write() -> bool:
        table = _telemetry_supabase().table(CONVERSATION_TELEMETRY_TABLE)
        if row.get("execution_id"):
            table.upsert(row, on_conflict="execution_id", returning="minimal").execute()
        elif row.get("turn_index") is not None:
            table.upsert(row, on_conflict="session_id,turn_index", returning="minimal").execute()
        else:
            table.insert(row, returning="minimal").execute()
        return True

    return safe_call(
        _write,
        fallback=False,
        source="telemetry.store.save_conversation_telemetry",
        detail=f"Could not save conversation telemetry for session={record.session_id!r}.",
    )


def save_commerce_events(rows: List[Dict[str, Any]]) -> int:
    """Insert a batch of commerce events idempotently (ignoring duplicate event IDs)."""
    if not rows:
        return 0

    def _write() -> int:
        (
            _telemetry_supabase()
            .table(COMMERCE_EVENTS_TABLE)
            .upsert(rows, on_conflict="id", ignore_duplicates=True, returning="minimal")
            .execute()
        )
        return len(rows)

    return safe_call(
        _write,
        fallback=0,
        source="telemetry.store.save_commerce_events",
        detail=f"Could not save {len(rows)} commerce telemetry events.",
    )


def save_commerce_order(order: CommerceOrderRecord) -> bool:
    """Persist a deduplicated Shopify order attribution record."""
    row = order.to_db_row()

    def _write() -> bool:
        (
            _telemetry_supabase()
            .table(COMMERCE_ORDERS_TABLE)
            .upsert(row, on_conflict="order_id", ignore_duplicates=True, returning="minimal")
            .execute()
        )
        return True

    return safe_call(
        _write,
        fallback=False,
        source="telemetry.store.save_commerce_order",
        detail=f"Could not save attributed order={order.order_id!r}.",
    )


# ---------------------------------------------------------------------------
# Reads for summary endpoints & CLI reports
# ---------------------------------------------------------------------------

def _since_iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=max(1, days))).isoformat()


def fetch_conversation_telemetry(days: int = 30, limit: int = 5000) -> List[Dict[str, Any]]:
    def _read() -> List[Dict[str, Any]]:
        response = (
            _telemetry_supabase()
            .table(CONVERSATION_TELEMETRY_TABLE)
            .select("*")
            .gte("created_at", _since_iso(days))
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return response.data or []

    return safe_call(
        _read,
        fallback=[],
        source="telemetry.store.fetch_conversation_telemetry",
        detail=f"Could not read conversation_telemetry for last {days} days.",
    )


def fetch_commerce_events(days: int = 30, limit: int = 10000) -> List[Dict[str, Any]]:
    def _read() -> List[Dict[str, Any]]:
        response = (
            _telemetry_supabase()
            .table(COMMERCE_EVENTS_TABLE)
            .select("*")
            .gte("occurred_at", _since_iso(days))
            .order("occurred_at", desc=True)
            .limit(limit)
            .execute()
        )
        return response.data or []

    return safe_call(
        _read,
        fallback=[],
        source="telemetry.store.fetch_commerce_events",
        detail=f"Could not read commerce_events for last {days} days.",
    )


def fetch_commerce_orders(days: int = 30, limit: int = 2000) -> List[Dict[str, Any]]:
    def _read() -> List[Dict[str, Any]]:
        response = (
            _telemetry_supabase()
            .table(COMMERCE_ORDERS_TABLE)
            .select("*")
            .gte("received_at", _since_iso(days))
            .order("received_at", desc=True)
            .limit(limit)
            .execute()
        )
        return response.data or []

    return safe_call(
        _read,
        fallback=[],
        source="telemetry.store.fetch_commerce_orders",
        detail=f"Could not read commerce_orders for last {days} days.",
    )


# ---------------------------------------------------------------------------
# Pure rollup calculators (shared by API routes and CLI report script)
# ---------------------------------------------------------------------------

def summarize_jobs(telemetry_rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    counts: Counter[str] = Counter()
    sessions_by_job: Dict[str, set] = defaultdict(set)
    users_by_job: Dict[str, set] = defaultdict(set)
    unmet_by_job: Counter[str] = Counter()
    products_by_job: Counter[str] = Counter()
    total = 0

    for row in telemetry_rows:
        job = str(row.get("primary_job") or "other")
        total += 1
        counts[job] += 1
        if row.get("session_id"):
            sessions_by_job[job].add(row["session_id"])
        if row.get("user_id"):
            users_by_job[job].add(row["user_id"])
        if row.get("unmet_need"):
            unmet_by_job[job] += 1
        if row.get("products_shown"):
            products_by_job[job] += 1

    items: List[Dict[str, Any]] = []
    for job, turn_count in counts.most_common():
        items.append({
            "job": job,
            "label": JOB_LABELS.get(job, job),
            "turns": turn_count,
            "share_pct": round(100.0 * turn_count / total, 1) if total else 0.0,
            "unique_sessions": len(sessions_by_job[job]),
            "unique_users": len(users_by_job[job]),
            "turns_with_products": products_by_job[job],
            "unmet_turns": unmet_by_job[job],
        })
    return items


def summarize_themes(
    telemetry_rows: Iterable[Dict[str, Any]],
    *,
    limit: int = 25,
) -> Dict[str, List[Dict[str, Any]]]:
    context_counts: Counter[str] = Counter()
    context_users: Dict[str, set] = defaultdict(set)
    context_sessions: Dict[str, set] = defaultdict(set)

    emergent_counts: Counter[str] = Counter()
    emergent_users: Dict[str, set] = defaultdict(set)
    emergent_sessions: Dict[str, set] = defaultdict(set)

    pair_counts: Counter[tuple[str, str]] = Counter()

    for row in telemetry_rows:
        uid = row.get("user_id")
        sid = row.get("session_id")
        ctx_tags = sorted(set(row.get("context_tags") or []))
        em_tags = sorted(set(row.get("emergent_themes") or []))

        for tag in ctx_tags:
            context_counts[tag] += 1
            if uid:
                context_users[tag].add(uid)
            if sid:
                context_sessions[tag].add(sid)

        for tag in em_tags:
            emergent_counts[tag] += 1
            if uid:
                emergent_users[tag].add(uid)
            if sid:
                emergent_sessions[tag].add(sid)

        combined = sorted(set(ctx_tags) | set(em_tags))
        for left, right in combinations(combined, 2):
            pair_counts[(left, right)] += 1

    context_list = [
        {
            "tag": tag,
            "label": CONTEXT_TAG_LABELS.get(tag, tag),
            "mentions": count,
            "unique_sessions": len(context_sessions[tag]),
            "unique_users": len(context_users[tag]),
        }
        for tag, count in context_counts.most_common(limit)
    ]
    emergent_list = [
        {
            "theme": tag,
            "mentions": count,
            "unique_sessions": len(emergent_sessions[tag]),
            "unique_users": len(emergent_users[tag]),
        }
        for tag, count in emergent_counts.most_common(limit)
    ]
    co_occurrences = [
        {"pair": [left, right], "count": count}
        for (left, right), count in pair_counts.most_common(limit)
    ]
    return {
        "context_tags": context_list,
        "emergent_themes": emergent_list,
        "co_occurrences": co_occurrences,
    }


def summarize_gaps(
    telemetry_rows: Iterable[Dict[str, Any]],
    *,
    limit: int = 25,
) -> List[Dict[str, Any]]:
    grouped: Counter[tuple[str, str, str]] = Counter()
    users_by_gap: Dict[tuple[str, str, str], set] = defaultdict(set)

    for row in telemetry_rows:
        if not row.get("unmet_need"):
            continue
        key = (
            str(row.get("gap_type") or "catalog_gap"),
            str(row.get("primary_job") or "other"),
            str(row.get("gap_detail") or "(unspecified)"),
        )
        grouped[key] += 1
        if row.get("user_id"):
            users_by_gap[key].add(row["user_id"])

    return [
        {
            "gap_type": gap_type,
            "primary_job": job,
            "gap_detail": detail,
            "occurrences": count,
            "unique_users": len(users_by_gap[(gap_type, job, detail)]),
        }
        for (gap_type, job, detail), count in grouped.most_common(limit)
    ]


def summarize_product_funnel(
    commerce_rows: Iterable[Dict[str, Any]],
    *,
    limit: int = 25,
) -> Dict[str, Any]:
    totals: Counter[str] = Counter()
    by_surface: Counter[str] = Counter()
    by_product: Dict[str, Dict[str, Any]] = {}

    for row in commerce_rows:
        event_name = str(row.get("event_name") or "")
        surface = str(row.get("surface") or "app")
        totals[event_name] += 1
        by_surface[surface] += 1

        product_key = row.get("product_id") or row.get("shopify_id")
        if not product_key:
            continue
        key = str(product_key)
        entry = by_product.setdefault(key, {
            "product_key": key,
            "product_id": row.get("product_id"),
            "shopify_id": row.get("shopify_id"),
            "product_name": row.get("product_name"),
            "category": row.get("category"),
            "shown": 0,
            "viewed": 0,
            "clicked": 0,
            "added_to_cart": 0,
            "purchased": 0,
            "units_sold": 0,
        })
        if not entry["product_name"] and row.get("product_name"):
            entry["product_name"] = row.get("product_name")
        if not entry["category"] and row.get("category"):
            entry["category"] = row.get("category")

        if event_name == "product_shown":
            entry["shown"] += 1
        elif event_name == "product_viewed":
            entry["viewed"] += 1
        elif event_name == "product_clicked":
            entry["clicked"] += 1
        elif event_name == "product_added_to_cart":
            entry["added_to_cart"] += 1
        elif event_name == "order_paid":
            entry["purchased"] += 1
            entry["units_sold"] += int(row.get("quantity") or 1)

    ranked_products = sorted(
        by_product.values(),
        key=lambda item: (item["purchased"], item["added_to_cart"], item["clicked"], item["viewed"], item["shown"]),
        reverse=True,
    )[:limit]

    return {
        "event_totals": dict(totals),
        "events_by_surface": dict(by_surface),
        "products": ranked_products,
    }


def summarize_theme_conversions(
    telemetry_rows: Iterable[Dict[str, Any]],
    commerce_rows: Iterable[Dict[str, Any]],
    *,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Join conversation themes to commerce events by session_id to surface which themes convert."""
    session_events: Dict[str, set] = defaultdict(set)
    for event in commerce_rows:
        sid = event.get("session_id")
        name = event.get("event_name")
        if sid and name:
            session_events[str(sid)].add(str(name))

    theme_sessions: Dict[str, set] = defaultdict(set)
    for row in telemetry_rows:
        sid = row.get("session_id")
        if not sid:
            continue
        tags = set(row.get("context_tags") or []) | set(row.get("emergent_themes") or [])
        for tag in tags:
            theme_sessions[str(tag)].add(str(sid))

    conversions: List[Dict[str, Any]] = []
    for theme, sessions in theme_sessions.items():
        engaged = sum(
            1 for s in sessions
            if session_events.get(s, set()) & {"product_viewed", "product_clicked"}
        )
        carted = sum(1 for s in sessions if "product_added_to_cart" in session_events.get(s, set()))
        purchased = sum(1 for s in sessions if "order_paid" in session_events.get(s, set()))
        conversions.append({
            "theme": theme,
            "sessions": len(sessions),
            "sessions_engaged_product": engaged,
            "sessions_added_to_cart": carted,
            "sessions_purchased": purchased,
        })

    conversions.sort(
        key=lambda item: (
            item["sessions_purchased"],
            item["sessions_added_to_cart"],
            item["sessions_engaged_product"],
            item["sessions"],
        ),
        reverse=True,
    )
    return conversions[:limit]


def build_overview_report(
    telemetry_rows: List[Dict[str, Any]],
    commerce_rows: List[Dict[str, Any]],
    order_rows: List[Dict[str, Any]],
    *,
    days: int = 30,
    limit: int = 20,
) -> Dict[str, Any]:
    """Assemble the complete telemetry & ecosystem funnel summary."""
    unique_sessions = {r["session_id"] for r in telemetry_rows if r.get("session_id")}
    unique_users = {r["user_id"] for r in telemetry_rows if r.get("user_id")}
    unmet_turns = sum(1 for r in telemetry_rows if r.get("unmet_need"))
    no_clinical_signal_turns = sum(1 for r in telemetry_rows if not (r.get("active_signals") or []))

    return {
        "window_days": days,
        "overview": {
            "tagged_turns": len(telemetry_rows),
            "unique_sessions": len(unique_sessions),
            "unique_users": len(unique_users),
            "unmet_need_turns": unmet_turns,
            "turns_outside_clinical_signals": no_clinical_signal_turns,
            "commerce_events": len(commerce_rows),
            "attributed_orders": len(order_rows),
        },
        "jobs_to_be_done": summarize_jobs(telemetry_rows),
        "themes": summarize_themes(telemetry_rows, limit=limit),
        "unmet_gaps": summarize_gaps(telemetry_rows, limit=limit),
        "product_funnel": summarize_product_funnel(commerce_rows, limit=limit),
        "theme_conversions": summarize_theme_conversions(telemetry_rows, commerce_rows, limit=limit),
    }
