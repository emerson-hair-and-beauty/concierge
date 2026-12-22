"""FastAPI routes for telemetry event ingestion, product click redirects, Shopify webhooks, and summaries."""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import ValidationError

from app.tracking.telemetry.attribution import (
    parse_shopify_paid_order,
    persist_and_sync_commerce_events,
    resolve_verified_redirect_url,
    sync_commerce_events_klaviyo_only,
    verify_shopify_hmac,
)
from app.tracking.telemetry.models import (
    TELEMETRY_SURFACES,
    CommerceEventBatch,
    normalize_uuid,
)
from app.tracking.telemetry.store import (
    build_overview_report,
    fetch_commerce_events,
    fetch_commerce_orders,
    fetch_conversation_telemetry,
    save_commerce_events,
    save_commerce_order,
    summarize_gaps,
    summarize_jobs,
    summarize_product_funnel,
    summarize_themes,
)
from app.tracking.telemetry.team_alerts import (
    get_team_alert_status,
    notify_order_paid,
    send_test_team_alert,
)

router = APIRouter(tags=["telemetry"])

MAX_EVENTS_BODY_BYTES = 128_000
MAX_WEBHOOK_BODY_BYTES = 2_000_000


async def _read_body_limited(request: Request, limit: int) -> bytes:
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > limit:
            raise HTTPException(status_code=413, detail="Request payload is too large")
    return bytes(buf)


def _require_admin_token(request: Request) -> None:
    expected = os.getenv("TELEMETRY_ADMIN_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Telemetry admin token is not configured")
    supplied = request.headers.get("authorization", "")
    expected_header = f"Bearer {expected}"
    if not hmac.compare_digest(supplied.encode("utf-8"), expected_header.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid telemetry credentials")


# ---------------------------------------------------------------------------
# 1. App & web commerce/interaction event ingestion (POST /api/telemetry/events)
# ---------------------------------------------------------------------------

@router.post("/events", status_code=202)
async def ingest_events(request: Request, tasks: BackgroundTasks):
    """Accept a batch of product/routine events (`application/json` or `text/plain` beacon)."""
    raw = await _read_body_limited(request, MAX_EVENTS_BODY_BYTES)
    try:
        batch = CommerceEventBatch.model_validate_json(raw)
    except ValidationError as error:
        # Return locations and messages only — never echo user/request payloads back.
        raise HTTPException(
            status_code=422,
            detail=[{"loc": e["loc"], "msg": e["msg"]} for e in error.errors()],
        ) from None

    rows = batch.to_db_rows()
    tasks.add_task(persist_and_sync_commerce_events, rows)
    return Response(status_code=202)


# ---------------------------------------------------------------------------
# 2. Signed outbound product link redirector (GET /api/telemetry/go)
# ---------------------------------------------------------------------------

@router.get("/go")
async def redirect_product_click(
    tasks: BackgroundTasks,
    target: Optional[str] = None,
    sig: Optional[str] = None,
    handle: Optional[str] = None,
    product_id: Optional[str] = None,
    shopify_id: Optional[str] = None,
    variant_id: Optional[str] = None,
    product_name: Optional[str] = None,
    category: Optional[str] = None,
    routine_step: Optional[str] = None,
    surface: str = "advisor_chat",
    uid: Optional[str] = None,
    sid: Optional[str] = None,
    eid: Optional[str] = None,
    plan_id: Optional[str] = None,
):
    """Record a `product_clicked` event and 302-redirect to the verified Shopify product page."""
    clean_surface = surface if surface in TELEMETRY_SURFACES else "advisor_chat"
    norm_eid = normalize_uuid(eid)
    norm_plan = normalize_uuid(plan_id)

    destination, err_code, err_detail = resolve_verified_redirect_url(
        target=target,
        sig=sig,
        handle=handle,
        attribution_params={
            "concierge_uid": uid,
            "concierge_sid": sid,
            "concierge_eid": norm_eid,
            "concierge_surface": clean_surface,
            "plan_id": norm_plan,
        },
    )
    if err_code or not destination:
        raise HTTPException(status_code=err_code or 400, detail=err_detail or "Invalid redirect")

    now_iso = datetime.now(timezone.utc).isoformat()
    click_row = {
        "id": str(uuid.uuid4()),
        "event_name": "product_clicked",
        "surface": clean_surface,
        "user_id": uid,
        "session_id": sid,
        "execution_id": norm_eid,
        "plan_id": norm_plan,
        "product_id": product_id,
        "shopify_id": shopify_id,
        "variant_id": variant_id,
        "product_name": product_name,
        "category": category,
        "routine_step": routine_step,
        "order_id": None,
        "quantity": None,
        "price": None,
        "currency": None,
        "props": {"handle": handle} if handle else {},
        "occurred_at": now_iso,
        "received_at": now_iso,
    }
    tasks.add_task(persist_and_sync_commerce_events, [click_row])
    return RedirectResponse(url=destination, status_code=302)


# ---------------------------------------------------------------------------
# 3. Shopify orders/paid webhook (POST /api/telemetry/webhooks/shopify/orders-paid)
# ---------------------------------------------------------------------------

@router.post("/webhooks/shopify/orders-paid")
async def shopify_orders_paid(request: Request, tasks: BackgroundTasks):
    """Verify and attribute a paid Shopify order back to Concierge sessions, turns, and users."""
    secret = os.getenv("SHOPIFY_WEBHOOK_SECRET", "").strip()
    if not secret:
        raise HTTPException(status_code=503, detail="Shopify webhook secret is not configured")

    raw = await _read_body_limited(request, MAX_WEBHOOK_BODY_BYTES)
    signature = request.headers.get("x-shopify-hmac-sha256", "")
    if not verify_shopify_hmac(raw, signature, secret):
        raise HTTPException(status_code=401, detail="Invalid Shopify webhook signature")

    if request.headers.get("x-shopify-topic") != "orders/paid":
        raise HTTPException(status_code=400, detail="Unexpected Shopify webhook topic")

    try:
        order_payload = json.loads(raw)
        if not isinstance(order_payload, dict) or "id" not in order_payload:
            raise ValueError("Missing order id")
        webhook_id = request.headers.get("x-shopify-webhook-id") or str(order_payload["id"])
        order_record, commerce_rows = parse_shopify_paid_order(order_payload, webhook_id=webhook_id)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid Shopify order payload") from None

    # Only persist orders that carry at least one Concierge attribution signal.
    has_order_attribution = any((
        order_record.user_id,
        order_record.session_id,
        order_record.execution_id,
        order_record.plan_id,
        order_record.line_items,
    ))
    if has_order_attribution:
        await asyncio.to_thread(save_commerce_order, order_record)
        tasks.add_task(notify_order_paid, order_record)
        if commerce_rows:
            await asyncio.to_thread(save_commerce_events, commerce_rows)
            tasks.add_task(sync_commerce_events_klaviyo_only, commerce_rows)

    return Response(status_code=200)


# ---------------------------------------------------------------------------
# 4. Protected read-only summary endpoints for internal analytics
# ---------------------------------------------------------------------------

@router.get("/summary")
async def get_telemetry_summary(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=20, ge=1, le=100),
):
    _require_admin_token(request)
    telemetry_rows, commerce_rows, order_rows = await asyncio.gather(
        asyncio.to_thread(fetch_conversation_telemetry, days),
        asyncio.to_thread(fetch_commerce_events, days),
        asyncio.to_thread(fetch_commerce_orders, days),
    )
    return build_overview_report(
        telemetry_rows,
        commerce_rows,
        order_rows,
        days=days,
        limit=limit,
    )


@router.get("/themes")
async def get_theme_summary(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=25, ge=1, le=100),
):
    _require_admin_token(request)
    telemetry_rows = await asyncio.to_thread(fetch_conversation_telemetry, days)
    return {
        "window_days": days,
        "tagged_turns": len(telemetry_rows),
        "jobs_to_be_done": summarize_jobs(telemetry_rows),
        "themes": summarize_themes(telemetry_rows, limit=limit),
    }


@router.get("/products")
async def get_product_funnel(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=25, ge=1, le=100),
):
    _require_admin_token(request)
    commerce_rows = await asyncio.to_thread(fetch_commerce_events, days)
    return {
        "window_days": days,
        **summarize_product_funnel(commerce_rows, limit=limit),
    }


@router.get("/gaps")
async def get_unmet_gaps(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=25, ge=1, le=100),
):
    _require_admin_token(request)
    telemetry_rows = await asyncio.to_thread(fetch_conversation_telemetry, days)
    return {
        "window_days": days,
        "unmet_gaps": summarize_gaps(telemetry_rows, limit=limit),
    }


@router.get("/alerts/status")
async def get_alerts_diagnostics(request: Request):
    """Return non-secret configuration and last email delivery status for team alerts."""
    _require_admin_token(request)
    return get_team_alert_status()


@router.post("/alerts/test")
async def trigger_test_team_alert(request: Request):
    """Send a diagnostic team alert email and return the exact transport outcome."""
    _require_admin_token(request)
    return await asyncio.to_thread(send_test_team_alert)
