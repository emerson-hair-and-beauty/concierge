"""Product attribution, signed redirect links, Shopify orders/paid parsing, and post-turn hooks."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.chat.models import SIGNAL_NAMES
from app.core.database import get_db
from app.tracking.telemetry.klaviyo_sync import (
    COMMERCE_EVENT_METRIC_MAP,
    sync_commerce_event_to_klaviyo,
    sync_theme_to_klaviyo,
)
from app.tracking.telemetry.models import (
    TELEMETRY_SURFACES,
    CommerceOrderRecord,
    normalize_uuid,
)
from app.tracking.telemetry.store import (
    save_commerce_events,
    save_commerce_order,
    save_conversation_telemetry,
)
from app.tracking.telemetry.tagger import build_turn_telemetry_record
from app.tracking.telemetry.team_alerts import (
    notify_new_chat_session,
    notify_product_clicked,
)

_FALLBACK_SIGNING_KEY = secrets.token_hex(32)
_HANDLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_]{0,127}$")
_background_tasks: set = set()


def _signing_secret() -> bytes:
    secret = (
        os.getenv("TELEMETRY_SIGNING_SECRET")
        or os.getenv("SHOPIFY_WEBHOOK_SECRET")
        or os.getenv("SUPABASE_SECRET_KEY")
        or _FALLBACK_SIGNING_KEY
    )
    return secret.encode("utf-8")


def sign_target_url(target_url: str) -> str:
    """Create a short HMAC-SHA256 signature for a server-issued target URL."""
    digest = hmac.new(_signing_secret(), target_url.encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:32]


def verify_target_signature(target_url: str, signature: Optional[str]) -> bool:
    if not target_url or not signature:
        return False
    expected = sign_target_url(target_url)
    return hmac.compare_digest(expected.encode("utf-8"), signature.encode("utf-8"))


def append_query_params(url: str, params: Dict[str, Optional[str]]) -> str:
    """Append non-empty attribution query parameters to an HTTP(S) URL without clobbering existing ones."""
    clean = {k: str(v) for k, v in params.items() if v is not None and str(v) != ""}
    if not clean:
        return url
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return url
    existing = dict(parse_qsl(parts.query, keep_blank_values=True))
    for key, val in clean.items():
        existing.setdefault(key, val)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(existing), parts.fragment))


def _configured_store_origin() -> Optional[Tuple[str, str]]:
    """Return (origin, netloc) of SHOPIFY_STORE_URL if valid HTTPS origin."""
    raw = os.getenv("SHOPIFY_STORE_URL", "").strip().rstrip("/")
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme != "https" or not parts.netloc or parts.path or parts.query or parts.fragment:
        return None
    return raw, parts.netloc.lower()


def resolve_verified_redirect_url(
    *,
    target: Optional[str] = None,
    sig: Optional[str] = None,
    handle: Optional[str] = None,
    attribution_params: Optional[Dict[str, Optional[str]]] = None,
) -> Tuple[Optional[str], Optional[int], Optional[str]]:
    """Validate and build the outbound Shopify destination URL.

    Prevents open redirects:
    - If `target` is supplied, it must be `https://` AND either carry a valid
      server HMAC `sig` OR belong to the configured `SHOPIFY_STORE_URL` host.
    - Otherwise, if `handle` is supplied, builds `{SHOPIFY_STORE_URL}/products/{handle}`.

    Returns `(redirect_url, error_status, error_detail)`.
    """
    store = _configured_store_origin()
    destination: Optional[str] = None

    if target:
        parts = urlsplit(target)
        if parts.scheme != "https" or not parts.netloc:
            return None, 400, "Target URL must be a valid https URL"
        same_store_host = store is not None and parts.netloc.lower() == store[1]
        if not (verify_target_signature(target, sig) or same_store_host):
            return None, 400, "Untrusted redirect target"
        destination = target
    elif handle:
        if not _HANDLE_RE.match(handle):
            return None, 400, "Invalid product handle"
        if store is None:
            return None, 503, "Store URL is not configured"
        destination = f"{store[0]}/products/{handle}"
    else:
        return None, 400, "Either target or handle is required"

    final_url = append_query_params(destination, attribution_params or {})
    return final_url, None, None


def stamp_product_cards(
    cards: List[Dict[str, Any]],
    *,
    user_id: str,
    session_id: str,
    execution_id: Optional[str],
    surface: str = "advisor_chat",
) -> List[Dict[str, Any]]:
    """Enrich product cards with direct attribution params and a signed `/api/telemetry/go` tracking link."""
    public_base = os.getenv("TELEMETRY_PUBLIC_URL", "").strip().rstrip("/")
    redirect_all = os.getenv("TELEMETRY_REDIRECT_CARD_URLS", "0") == "1"

    stamped: List[Dict[str, Any]] = []
    for card in cards:
        item = dict(card)
        raw_url = str(item.get("url") or "").strip()
        product_id = str(item.get("id") or "").strip()

        attribution = {
            "concierge_uid": user_id,
            "concierge_sid": session_id,
            "concierge_eid": execution_id,
            "concierge_surface": surface,
        }

        if raw_url.startswith(("https://", "http://")):
            attributed_shop_url = append_query_params(raw_url, attribution)
            go_query: Dict[str, str] = {
                "surface": surface,
                "uid": user_id,
                "sid": session_id,
            }
            if execution_id:
                go_query["eid"] = execution_id
            if product_id:
                go_query["product_id"] = product_id
            if item.get("name"):
                go_query["product_name"] = str(item["name"])
            if item.get("category"):
                go_query["category"] = str(item["category"])
            if raw_url.startswith("https://"):
                go_query["target"] = raw_url
                go_query["sig"] = sign_target_url(raw_url)

            tracking_path = f"/api/telemetry/go?{urlencode(go_query)}"
            tracking_url = f"{public_base}{tracking_path}" if public_base else tracking_path
            item["tracking_url"] = tracking_url
            item["url"] = tracking_url if (redirect_all and raw_url.startswith("https://")) else attributed_shop_url

        stamped.append(item)
    return stamped


def build_product_shown_rows(
    cards: List[Dict[str, Any]],
    *,
    user_id: str,
    session_id: str,
    execution_id: Optional[str],
    surface: str = "advisor_chat",
) -> List[Dict[str, Any]]:
    """Create deterministic `product_shown` rows for products surfaced on a turn."""
    now_iso = datetime.now(timezone.utc).isoformat()
    norm_exec = normalize_uuid(execution_id)
    anchor = norm_exec or session_id or user_id
    rows: List[Dict[str, Any]] = []

    for index, card in enumerate(cards):
        product_id = str(card.get("id") or f"idx-{index}")
        deterministic_id = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"concierge:product_shown:{anchor}:{product_id}")
        )
        rows.append({
            "id": deterministic_id,
            "event_name": "product_shown",
            "surface": surface if surface in TELEMETRY_SURFACES else "advisor_chat",
            "user_id": user_id,
            "session_id": session_id,
            "execution_id": norm_exec,
            "plan_id": None,
            "product_id": card.get("id"),
            "shopify_id": card.get("shopify_id"),
            "variant_id": card.get("variant_id"),
            "product_name": card.get("name"),
            "category": card.get("category"),
            "routine_step": card.get("routine_step"),
            "order_id": None,
            "quantity": None,
            "price": None,
            "currency": None,
            "props": {
                k: v for k, v in {
                    "brand": card.get("brand"),
                    "primary_focus": card.get("primary_focus"),
                }.items() if v
            },
            "occurred_at": now_iso,
            "received_at": now_iso,
        })
    return rows


# ---------------------------------------------------------------------------
# Shopify orders/paid verification & attribution extraction
# ---------------------------------------------------------------------------

def verify_shopify_hmac(raw_body: bytes, header_hmac: str, secret: str) -> bool:
    if not secret or not header_hmac:
        return False
    expected = base64.b64encode(
        hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    ).decode("utf-8")
    return hmac.compare_digest(expected.encode("utf-8"), header_hmac.encode("utf-8"))


def _lookup_attr(pairs: List[Dict[str, Any]], names: Tuple[str, ...]) -> Optional[str]:
    wanted = set(names)
    for item in pairs:
        if not isinstance(item, dict):
            continue
        key = str(item.get("name") or "").strip()
        val = item.get("value")
        if key in wanted and val is not None and str(val).strip() != "":
            return str(val).strip()
    return None


def parse_shopify_paid_order(
    order: Dict[str, Any],
    *,
    webhook_id: str,
) -> Tuple[CommerceOrderRecord, List[Dict[str, Any]]]:
    """Extract Concierge attribution from Shopify `orders/paid` note_attributes & line properties."""
    order_id = str(order["id"])
    notes = order.get("note_attributes") or []
    if not isinstance(notes, list):
        notes = []

    order_uid = _lookup_attr(notes, ("_concierge_user_id", "concierge_uid", "user_id"))
    order_sid = _lookup_attr(notes, ("_concierge_session_id", "concierge_sid", "session_id"))
    order_eid = normalize_uuid(_lookup_attr(notes, ("_concierge_execution_id", "concierge_eid", "execution_id")))
    order_plan = normalize_uuid(_lookup_attr(notes, ("_plan_id", "plan_id")))
    order_surface = _lookup_attr(notes, ("_concierge_surface", "concierge_surface", "surface")) or "shop"
    if order_surface not in TELEMETRY_SURFACES:
        order_surface = "shop"

    currency = str(order.get("currency") or "").strip() or None
    try:
        total_price = float(order["total_price"]) if order.get("total_price") is not None else None
    except (TypeError, ValueError):
        total_price = None

    now_iso = datetime.now(timezone.utc).isoformat()
    occurred_iso = str(order.get("processed_at") or order.get("created_at") or now_iso)

    attributed_lines: List[Dict[str, Any]] = []
    commerce_events: List[Dict[str, Any]] = []

    for line in order.get("line_items") or []:
        if not isinstance(line, dict):
            continue
        props = line.get("properties") or []
        if not isinstance(props, list):
            props = []

        line_uid = _lookup_attr(props, ("_concierge_user_id", "concierge_uid", "user_id")) or order_uid
        line_sid = _lookup_attr(props, ("_concierge_session_id", "concierge_sid", "session_id")) or order_sid
        line_eid = normalize_uuid(
            _lookup_attr(props, ("_concierge_execution_id", "concierge_eid", "execution_id"))
        ) or order_eid
        line_plan = normalize_uuid(_lookup_attr(props, ("_plan_id", "plan_id"))) or order_plan
        line_surface = _lookup_attr(props, ("_concierge_surface", "concierge_surface", "surface")) or order_surface
        if line_surface not in TELEMETRY_SURFACES:
            line_surface = order_surface

        has_attribution = any((line_uid, line_sid, line_eid, line_plan))
        if not has_attribution:
            continue

        line_id = str(line.get("id") or len(attributed_lines))
        shopify_id = str(line["product_id"]) if line.get("product_id") is not None else None
        variant_id = str(line["variant_id"]) if line.get("variant_id") is not None else None
        sku = str(line.get("sku") or "").strip() or None
        title = str(line.get("title") or "").strip() or None
        quantity = int(line.get("quantity") or 1)
        try:
            line_price = float(line["price"]) if line.get("price") is not None else None
        except (TypeError, ValueError):
            line_price = None

        attributed_lines.append({
            "line_id": line_id,
            "shopify_id": shopify_id,
            "variant_id": variant_id,
            "sku": sku,
            "title": title,
            "quantity": quantity,
            "price": line_price,
            "user_id": line_uid,
            "session_id": line_sid,
            "execution_id": line_eid,
            "plan_id": line_plan,
            "surface": line_surface,
        })

        event_uuid = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"shopify:order_paid:{order_id}:{line_id}")
        )
        commerce_events.append({
            "id": event_uuid,
            "event_name": "order_paid",
            "surface": line_surface,
            "user_id": line_uid,
            "session_id": line_sid,
            "execution_id": line_eid,
            "plan_id": line_plan,
            "product_id": sku,
            "shopify_id": shopify_id,
            "variant_id": variant_id,
            "product_name": title,
            "category": None,
            "routine_step": None,
            "order_id": order_id,
            "quantity": quantity,
            "price": line_price,
            "currency": currency,
            "props": {"webhook_id": webhook_id, "line_id": line_id},
            "occurred_at": occurred_iso,
            "received_at": now_iso,
        })

    resolved_uid = order_uid or next((i["user_id"] for i in attributed_lines if i.get("user_id")), None)
    resolved_sid = order_sid or next((i["session_id"] for i in attributed_lines if i.get("session_id")), None)
    resolved_eid = order_eid or next((i["execution_id"] for i in attributed_lines if i.get("execution_id")), None)
    resolved_plan = order_plan or next((i["plan_id"] for i in attributed_lines if i.get("plan_id")), None)

    order_record = CommerceOrderRecord(
        order_id=order_id,
        webhook_id=webhook_id,
        user_id=resolved_uid,
        session_id=resolved_sid,
        execution_id=resolved_eid,
        plan_id=resolved_plan,
        surface=order_surface,
        total_price=total_price,
        currency=currency,
        line_items=attributed_lines,
    )
    return order_record, commerce_events


# ---------------------------------------------------------------------------
# Background pipelines for chat turns & commerce event sync
# ---------------------------------------------------------------------------

def _extract_turn_facts(turn_record: Dict[str, Any]) -> Tuple[Optional[str], List[str]]:
    """Extract decision_state and active signal names from a finished TurnRecorder dict."""
    decision_state: Optional[str] = None
    active_signals: List[str] = []

    for action in turn_record.get("actions") or []:
        kind = action.get("action_type")
        output = action.get("output")
        if kind == "detect_signals" and isinstance(output, dict):
            signals = output.get("signals") or {}
            if isinstance(signals, dict):
                active_signals = [
                    name for name in list(SIGNAL_NAMES) + ["mineral_buildup"]
                    if signals.get(name) is True
                ]
        elif kind == "build_strategy" and isinstance(output, dict):
            if output.get("decision_state"):
                decision_state = str(output["decision_state"])
        elif kind == "tool_call" and isinstance(output, dict):
            # In loop mode, build_strategy is recorded inside tool_call traces or advice actions.
            if output.get("tool") == "build_strategy" and output.get("decision_state"):
                decision_state = str(output["decision_state"])

    return decision_state, sorted(set(active_signals))


async def record_chat_turn_telemetry(
    *,
    user_id: str,
    session_id: str,
    messages: List[Dict[str, str]],
    turn_record: Dict[str, Any],
    shown_cards: List[Dict[str, Any]],
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Persist product_shown events, classify turn themes, and sync to Klaviyo if consented."""
    execution_id = turn_record.get("id")
    turn_status = str(turn_record.get("status") or "completed")
    decision_state, active_signals = _extract_turn_facts(turn_record)
    product_ids = [str(c["id"]) for c in shown_cards if c.get("id")]

    if shown_cards:
        shown_rows = build_product_shown_rows(
            shown_cards,
            user_id=user_id,
            session_id=session_id,
            execution_id=execution_id,
            surface="advisor_chat",
        )
        await asyncio.to_thread(save_commerce_events, shown_rows)

    user_turn_count = sum(1 for m in messages if m.get("role") == "user")
    is_first_turn = user_turn_count <= 1

    telemetry_record = await build_turn_telemetry_record(
        user_id=user_id,
        session_id=session_id,
        messages=messages,
        execution_id=execution_id,
        surface="advisor_chat",
        decision_state=decision_state,
        active_signals=active_signals,
        products_shown=product_ids,
        turn_status=turn_status,
        source="live",
    )
    await asyncio.to_thread(save_conversation_telemetry, telemetry_record)
    await asyncio.gather(
        asyncio.to_thread(sync_theme_to_klaviyo, telemetry_record, metadata),
        asyncio.to_thread(
            notify_new_chat_session,
            telemetry_record,
            is_first_turn=is_first_turn,
            location=(metadata or {}).get("location"),
        ),
    )


def record_chat_turn_telemetry_in_background(
    *,
    user_id: str,
    session_id: str,
    messages: List[Dict[str, str]],
    turn_record: Dict[str, Any],
    shown_cards: List[Dict[str, Any]],
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Schedule post-turn telemetry tagging and persistence off the guest's stream."""
    task = asyncio.create_task(
        record_chat_turn_telemetry(
            user_id=user_id,
            session_id=session_id,
            messages=list(messages),
            turn_record=turn_record,
            shown_cards=list(shown_cards),
            metadata=dict(metadata) if metadata else None,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def sync_commerce_events_klaviyo_only(rows: List[Dict[str, Any]]) -> None:
    """Sync eligible commerce events to Klaviyo without re-saving to Supabase."""
    klaviyo_candidates = [
        r for r in rows
        if r.get("user_id") and r.get("event_name") in COMMERCE_EVENT_METRIC_MAP
    ]
    if not klaviyo_candidates:
        return

    metadata_cache: Dict[str, Dict[str, Any]] = {}
    for row in klaviyo_candidates:
        uid = str(row["user_id"])
        if uid not in metadata_cache:
            try:
                metadata_cache[uid] = get_db().get_user_metadata(uid) or {}
            except Exception:
                metadata_cache[uid] = {}
        sync_commerce_event_to_klaviyo(row, metadata_cache[uid])


def persist_and_sync_commerce_events(rows: List[Dict[str, Any]]) -> None:
    """Synchronous worker helper (safe for FastAPI BackgroundTasks / threads): save rows, sync Klaviyo & alert team."""
    if not rows:
        return
    save_commerce_events(rows)
    sync_commerce_events_klaviyo_only(rows)
    for row in rows:
        if row.get("event_name") == "product_clicked":
            notify_product_clicked(row)
