"""Live Klaviyo event sync for consented Concierge profiles.

Follows the safety rules established in scripts/enrichment/klaviyo.py:
1. History goes on Klaviyo events (never overwritten), while profile properties
   hold only current summary tags.
2. Nothing leaves the server unless TELEMETRY_KLAVIYO_SYNC=1 and a private key
   (starting with `pk_`) is configured.
3. Strict consent & identity check: requires `marketing_consent` to be truthy on
   the user's metadata AND a valid email or E.164 phone number, preventing
   unmergeable duplicate profiles or non-consented marketing profiles.
4. No raw private chat quotes are written to Klaviyo profile properties.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.core.behaviour.switches import TELEMETRY_KLAVIYO_SYNC
from app.core.resilience import record_degraded_call
from app.tracking.telemetry.models import (
    CONTEXT_TAG_LABELS,
    JOB_LABELS,
    SIGNAL_LABELS,
    ConversationTelemetryRecord,
)

KLAVIYO_BASE_URL = "https://a.klaviyo.com/api"
KLAVIYO_EVENTS_URL = f"{KLAVIYO_BASE_URL}/events"
KLAVIYO_PROFILE_URL = f"{KLAVIYO_BASE_URL}/profile-import"

_KEY_ENV_NAMES = ("KLAVIYO_PRIVATE_API_KEY", "KLAVIYO_API_KEY")
_EMAIL_CHECK_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MIN_PHONE_DIGITS, _MAX_PHONE_DIGITS = 8, 15

COMMERCE_EVENT_METRIC_MAP: Dict[str, str] = {
    "product_viewed": "Concierge Product Viewed",
    "product_clicked": "Concierge Product Clicked",
    "product_added_to_cart": "Concierge Added To Cart",
    "order_paid": "Concierge Order Attributed",
}


def normalise_e164_phone(raw: Any) -> Optional[str]:
    if not raw or not isinstance(raw, str):
        return None
    digits = re.sub(r"\D", "", raw)
    if not (_MIN_PHONE_DIGITS <= len(digits) <= _MAX_PHONE_DIGITS):
        return None
    return f"+{digits}"


def normalise_email(raw: Any) -> Optional[str]:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower()
    return cleaned if _EMAIL_CHECK_RE.match(cleaned) else None


def has_marketing_consent(metadata: Optional[Dict[str, Any]]) -> bool:
    """Check whether the user explicitly granted marketing consent."""
    if not metadata:
        return False
    raw = metadata.get("marketing_consent")
    if raw is None:
        raw = metadata.get("klaviyo_consent")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "opted_in", "consented"}
    return False


def extract_consented_profile(metadata: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """Return Klaviyo profile attributes if the user consented and has email or phone."""
    if not has_marketing_consent(metadata):
        return None
    meta = metadata or {}
    email = normalise_email(meta.get("email"))
    phone = normalise_e164_phone(meta.get("phone") or meta.get("phone_number"))
    if not email and not phone:
        return None

    profile: Dict[str, str] = {}
    if email:
        profile["email"] = email
    if phone:
        profile["phone_number"] = phone
    first_name = str(meta.get("first_name") or "").strip()
    if first_name:
        profile["first_name"] = first_name
    return profile


def _private_api_key(override_key: Optional[str] = None) -> Optional[str]:
    key = override_key or next((os.getenv(name) for name in _KEY_ENV_NAMES if os.getenv(name)), None)
    if not key or not key.startswith("pk_"):
        return None
    return key


def _headers(api_key: str) -> Dict[str, str]:
    revision = os.getenv("KLAVIYO_REVISION", "2026-07-15")
    return {
        "Authorization": f"Klaviyo-API-Key {api_key}",
        "revision": revision,
        "Content-Type": "application/vnd.api+json",
        "Accept": "application/vnd.api+json",
    }


def build_theme_klaviyo_event(
    record: ConversationTelemetryRecord,
    profile_attrs: Dict[str, str],
) -> Dict[str, Any]:
    """Build the JSON:API payload for `Concierge Theme Detected`."""
    metric_name = os.getenv("KLAVIYO_THEME_METRIC", "Concierge Theme Detected")
    occurred = (record.created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)

    properties: Dict[str, Any] = {
        "primary_job": record.primary_job,
        "primary_job_label": JOB_LABELS.get(record.primary_job, record.primary_job),
        "secondary_jobs": record.secondary_jobs,
        "context_tags": record.context_tags,
        "context_labels": [CONTEXT_TAG_LABELS.get(t, t) for t in record.context_tags],
        "emergent_themes": record.emergent_themes,
        "topic_summary": record.topic_summary,
        "decision_state": record.decision_state,
        "active_signals": [SIGNAL_LABELS.get(s, s) for s in record.active_signals],
        "products_shown": record.products_shown,
        "unmet_need": record.unmet_need,
        "gap_type": record.gap_type,
        "session_id": record.session_id,
        "surface": record.surface,
        "source": "concierge_app",
    }
    if record.execution_id:
        properties["execution_id"] = record.execution_id
    if record.gap_detail:
        properties["gap_detail"] = record.gap_detail

    return {
        "data": {
            "type": "event",
            "attributes": {
                "metric": {"data": {"type": "metric", "attributes": {"name": metric_name}}},
                "profile": {"data": {"type": "profile", "attributes": dict(profile_attrs)}},
                "properties": properties,
                "time": occurred.isoformat(),
            },
        }
    }


def build_profile_upsert_payload(
    record: ConversationTelemetryRecord,
    profile_attrs: Dict[str, str],
) -> Dict[str, Any]:
    """Build a lightweight profile upsert with human-readable hair context tags."""
    stamp = (record.created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    attrs: Dict[str, Any] = dict(profile_attrs)
    props: Dict[str, Any] = {
        "Concierge Last Active": stamp.date().isoformat(),
        "Concierge Last Intent": JOB_LABELS.get(record.primary_job, record.primary_job),
    }
    if record.active_signals:
        props["Hair Concerns"] = sorted(SIGNAL_LABELS.get(s, s) for s in record.active_signals)
        props["Hair Concerns Updated"] = stamp.date().isoformat()
    if record.context_tags:
        props["Concierge Hair Context"] = sorted(
            CONTEXT_TAG_LABELS.get(t, t) for t in record.context_tags
        )
    attrs["properties"] = props
    return {"data": {"type": "profile", "attributes": attrs}}


def build_commerce_klaviyo_event(
    event_row: Dict[str, Any],
    profile_attrs: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    """Build a JSON:API Klaviyo event for product views, clicks, cart adds, or paid orders."""
    event_name = str(event_row.get("event_name") or "")
    metric_name = COMMERCE_EVENT_METRIC_MAP.get(event_name)
    if not metric_name:
        return None

    properties: Dict[str, Any] = {
        "event_id": event_row.get("id"),
        "surface": event_row.get("surface") or "app",
        "product_id": event_row.get("product_id"),
        "shopify_id": event_row.get("shopify_id"),
        "variant_id": event_row.get("variant_id"),
        "product_name": event_row.get("product_name"),
        "category": event_row.get("category"),
        "routine_step": event_row.get("routine_step"),
        "session_id": event_row.get("session_id"),
        "execution_id": event_row.get("execution_id"),
        "order_id": event_row.get("order_id"),
        "quantity": event_row.get("quantity"),
        "price": event_row.get("price"),
        "currency": event_row.get("currency"),
        "source": "concierge_app",
    }
    clean_props = {k: v for k, v in properties.items() if v is not None}

    attributes: Dict[str, Any] = {
        "metric": {"data": {"type": "metric", "attributes": {"name": metric_name}}},
        "profile": {"data": {"type": "profile", "attributes": dict(profile_attrs)}},
        "properties": clean_props,
    }
    if event_row.get("occurred_at"):
        attributes["time"] = str(event_row["occurred_at"])

    return {"data": {"type": "event", "attributes": attributes}}


def _post_klaviyo(url: str, payload: Dict[str, Any], api_key: str, timeout: float = 10.0) -> httpx.Response:
    response = httpx.post(url, json=payload, headers=_headers(api_key), timeout=timeout)
    response.raise_for_status()
    return response


def sync_theme_to_klaviyo(
    record: ConversationTelemetryRecord,
    metadata: Optional[Dict[str, Any]],
    *,
    api_key: Optional[str] = None,
    enabled: Optional[bool] = None,
) -> bool:
    """Send a consented theme telemetry record to Klaviyo. Safe to call in background threads."""
    is_enabled = TELEMETRY_KLAVIYO_SYNC if enabled is None else enabled
    if not is_enabled:
        return False

    key = _private_api_key(api_key)
    profile_attrs = extract_consented_profile(metadata)
    if not key or not profile_attrs:
        return False

    try:
        profile_resp = _post_klaviyo(
            KLAVIYO_PROFILE_URL,
            build_profile_upsert_payload(record, profile_attrs),
            key,
        )
        list_id = os.getenv("KLAVIYO_LIST_ID", "").strip()
        if list_id:
            try:
                profile_id = profile_resp.json()["data"]["id"]
            except Exception:
                profile_id = None
            if profile_id:
                _post_klaviyo(
                    f"{KLAVIYO_BASE_URL}/lists/{list_id}/relationships/profiles",
                    {"data": [{"type": "profile", "id": profile_id}]},
                    key,
                )
        _post_klaviyo(KLAVIYO_EVENTS_URL, build_theme_klaviyo_event(record, profile_attrs), key)
        return True
    except Exception as error:
        record_degraded_call(
            source="telemetry.klaviyo_sync.sync_theme_to_klaviyo",
            detail=f"Could not sync theme telemetry to Klaviyo for session={record.session_id!r}.",
            error=error,
            subsystem="Klaviyo",
            consequence="Local telemetry was saved; only the Klaviyo marketing event was skipped.",
        )
        return False


def sync_commerce_event_to_klaviyo(
    event_row: Dict[str, Any],
    metadata: Optional[Dict[str, Any]],
    *,
    api_key: Optional[str] = None,
    enabled: Optional[bool] = None,
) -> bool:
    """Send a consented product view/click/cart/order event to Klaviyo."""
    is_enabled = TELEMETRY_KLAVIYO_SYNC if enabled is None else enabled
    if not is_enabled:
        return False

    key = _private_api_key(api_key)
    profile_attrs = extract_consented_profile(metadata)
    if not key or not profile_attrs:
        return False

    payload = build_commerce_klaviyo_event(event_row, profile_attrs)
    if not payload:
        return False

    try:
        _post_klaviyo(KLAVIYO_EVENTS_URL, payload, key)
        return True
    except Exception as error:
        record_degraded_call(
            source="telemetry.klaviyo_sync.sync_commerce_event_to_klaviyo",
            detail=f"Could not sync commerce event {event_row.get('event_name')!r} to Klaviyo.",
            error=error,
            subsystem="Klaviyo",
            consequence="Commerce event was saved in Supabase; only Klaviyo sync failed.",
        )
        return False
