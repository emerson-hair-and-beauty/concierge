"""Direct Resend delivery for customer emails: the curl routine and the check-in."""
from __future__ import annotations

import asyncio
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Optional, Tuple

import httpx

from app.core.behaviour.switches import ROUTINE_EMAIL_ENABLED
from app.core.resilience import record_degraded_call
from app.routine.email.models import CheckInEmailPayload, RoutineEmailPayload
from app.routine.email.renderer import render_check_in_email, render_routine_email
from app.routine.email.send_limit import claim_send
from app.tracking.telemetry.store import save_commerce_events

RESEND_EMAILS_URL = "https://api.resend.com/emails"
DEFAULT_CUSTOMER_FROM = "Emerson Hair & Beauty <onboarding@resend.dev>"
_ANGLE_ADDR_RE = re.compile(r"<([^<>@\s]+@[^<>@\s]+)>")
_PLAIN_ADDR_RE = re.compile(r"^[^<>@\s]+@[^<>@\s]+$")
SEND_LIMIT_REACHED = "The limit of routine emails for this address or user is reached"
_background_tasks: set = set()


def resolve_customer_sender() -> str:
    """Resolve the customer-facing `From` header, using `noreply@<domain>` when `ROUTINE_EMAIL_FROM` is unset."""
    explicit = os.getenv("ROUTINE_EMAIL_FROM", "").strip()
    if explicit:
        return explicit

    # Extract only the verified domain from TEAM_ALERT_EMAIL_FROM (never the
    # personal mailbox local-part, such as armstrong@) and send as noreply@<domain>.
    team_from = os.getenv("TEAM_ALERT_EMAIL_FROM", "").strip()
    if team_from:
        angle_match = _ANGLE_ADDR_RE.search(team_from)
        addr = angle_match.group(1) if angle_match else (team_from if _PLAIN_ADDR_RE.match(team_from) else "")
        if "@" in addr:
            domain = addr.split("@", 1)[1].strip()
            if domain and domain != "resend.dev":
                return f"Emerson Hair & Beauty <noreply@{domain}>"

    return DEFAULT_CUSTOMER_FROM


def send_routine_email(
    payload: RoutineEmailPayload,
    *,
    api_key: Optional[str] = None,
    enabled: Optional[bool] = None,
    timeout: float = 12.0,
) -> Tuple[bool, str]:
    """Send a customer's personalized routine email via Resend. Returns `(ok, message_id_or_error)`."""
    ok, detail = _deliver(
        payload.email, payload.user_id, render_routine_email(payload),
        api_key=api_key, enabled=enabled, timeout=timeout,
    )
    if ok:
        _record_routine_emailed_telemetry(payload, detail)
    return ok, detail


def send_check_in_email(payload: CheckInEmailPayload) -> Tuple[bool, str]:
    """Send a check-in via Resend. Returns `(ok, message_id_or_error)`."""
    return _deliver(payload.email, payload.user_id, render_check_in_email(payload))


def _deliver(
    email: str,
    user_id: Optional[str],
    rendered: Tuple[str, str, str],
    *,
    api_key: Optional[str] = None,
    enabled: Optional[bool] = None,
    timeout: float = 12.0,
) -> Tuple[bool, str]:
    """Send one rendered `(subject, text, html)` email, inside the daily limit."""
    is_enabled = ROUTINE_EMAIL_ENABLED if enabled is None else enabled
    if not is_enabled:
        return False, "Routine email delivery is disabled"

    key = (api_key or os.getenv("RESEND_API_KEY", "")).strip()
    if not key:
        return False, "RESEND_API_KEY is not configured"

    if not claim_send(email, user_id):
        print(f"[RoutineEmail] Send limit reached for user={user_id!r}")
        return False, SEND_LIMIT_REACHED

    sender = resolve_customer_sender()
    reply_to = os.getenv("ROUTINE_EMAIL_REPLY_TO", "").strip()
    subject, text_body, html_body = rendered

    body = {
        "from": sender,
        "to": [email],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }
    if reply_to:
        body["reply_to"] = reply_to

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    try:
        response = httpx.post(RESEND_EMAILS_URL, json=body, headers=headers, timeout=timeout)
        if (
            response.status_code == 403
            and "domain is not verified" in response.text.lower()
            and sender != DEFAULT_CUSTOMER_FROM
        ):
            response = httpx.post(
                RESEND_EMAILS_URL,
                json={**body, "from": DEFAULT_CUSTOMER_FROM},
                headers=headers,
                timeout=timeout,
            )

        if 200 <= response.status_code < 300:
            try:
                msg_id = str(response.json().get("id") or "sent")
            except Exception:
                msg_id = "sent"
            return True, msg_id

        err_msg = f"Resend HTTP {response.status_code}: {response.text[:300]}"
        record_degraded_call(
            source="routine.email.sender",
            detail=f"Resend rejected a customer email for user={user_id!r}.",
            error=RuntimeError(err_msg),
            subsystem="Resend",
            consequence="The customer email could not be delivered.",
        )
        return False, err_msg
    except Exception as error:
        record_degraded_call(
            source="routine.email.sender",
            detail=f"Could not send a customer email for user={user_id!r}.",
            error=error,
            subsystem="Resend",
            consequence="The customer email could not be delivered.",
        )
        return False, str(error)


def _record_routine_emailed_telemetry(payload: RoutineEmailPayload, message_id: str) -> None:
    """Record a `routine_saved` event in `commerce_events` (without storing customer email PII)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    save_commerce_events([{
        "id": str(uuid.uuid4()),
        "event_name": "routine_saved",
        "surface": payload.surface,
        "user_id": payload.user_id,
        "session_id": payload.session_id,
        "execution_id": payload.execution_id if _is_uuid(payload.execution_id) else None,
        "plan_id": None,
        "product_id": None,
        "shopify_id": None,
        "variant_id": None,
        "product_name": None,
        "category": None,
        "routine_step": None,
        "order_id": None,
        "quantity": None,
        "price": None,
        "currency": None,
        "props": {
            "channel": "resend_email",
            "focus_title": payload.focus_title,
            "step_count": len(payload.steps),
            "resend_id": message_id,
        },
        "occurred_at": now_iso,
        "received_at": now_iso,
    }])


def _is_uuid(val: Optional[str]) -> bool:
    if not val:
        return False
    try:
        uuid.UUID(str(val))
        return True
    except (ValueError, TypeError):
        return False


def send_routine_email_in_background(payload: RoutineEmailPayload) -> None:
    """Fire-and-forget worker task for sending a customer routine email off the streaming path."""
    task = asyncio.create_task(asyncio.to_thread(send_routine_email, payload))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
