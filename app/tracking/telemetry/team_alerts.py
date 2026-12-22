"""Team email alerts for new Concierge sessions and high-value milestones.

Supports two zero-extra-dependency transports:
1. Resend HTTP API (`RESEND_API_KEY`, recommended on cloud hosts like Render)
2. Standard SMTP / STARTTLS / SMTPS (`TEAM_ALERT_SMTP_HOST`, `TEAM_ALERT_SMTP_PORT`,
   `TEAM_ALERT_SMTP_USER`, `TEAM_ALERT_SMTP_PASSWORD`)

Alert policy (non-spammy, high signal):
- Once per new chat session (includes first-turn theme & job-to-be-done summary)
- Quiz routine generated (`POST /orchestrator/run-orchestrator`)
- Product clicked (deduplicated per session/user + product)
- Attributed Shopify order paid (deduplicated per order_id)

Never includes raw private chat transcripts, customer emails, or payment details.
A failed email alert never interrupts or slows down a customer request.
"""
from __future__ import annotations

import asyncio
import html
import os
import smtplib
import ssl
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.behaviour.limits import TEAM_ALERT_DEDUPE_CACHE_SIZE
from app.core.behaviour.switches import TEAM_ALERTS_ENABLED
from app.core.resilience import record_degraded_call
from app.tracking.telemetry.models import (
    CONTEXT_TAG_LABELS,
    JOB_LABELS,
    SIGNAL_LABELS,
    CommerceOrderRecord,
    ConversationTelemetryRecord,
)

RESEND_EMAILS_URL = "https://api.resend.com/emails"
DEFAULT_RESEND_FROM = "Concierge Alerts <onboarding@resend.dev>"

_dedupe_lock = threading.Lock()
_sent_keys: "OrderedDict[Tuple[str, ...], str]" = OrderedDict()
_background_tasks: set = set()
_last_delivery: Dict[str, Any] = {}


def reset_dedupe_cache() -> None:
    """Clear in-process deduplication keys and last delivery status (used by unit tests)."""
    with _dedupe_lock:
        _sent_keys.clear()
        _last_delivery.clear()


def _record_delivery(*, ok: bool, provider: Optional[str], subject: str, detail: str = "") -> None:
    with _dedupe_lock:
        _last_delivery.clear()
        _last_delivery.update({
            "ok": ok,
            "at": datetime.now(timezone.utc).isoformat(),
            "provider": provider,
            "subject": subject,
            "detail": detail[:300] if detail else "",
        })


def get_team_alert_status() -> Dict[str, Any]:
    """Return non-secret configuration and last delivery diagnostics for team alerts."""
    provider = _select_provider()
    recipients = _recipient_list()
    with _dedupe_lock:
        last = dict(_last_delivery) if _last_delivery else None
    return {
        "enabled": TEAM_ALERTS_ENABLED,
        "provider": provider,
        "sender": _sender_address(provider or "resend"),
        "recipient_count": len(recipients),
        "recipients_configured": bool(recipients),
        "has_resend_key": bool(os.getenv("RESEND_API_KEY", "").strip()),
        "has_smtp_host": bool(os.getenv("TEAM_ALERT_SMTP_HOST", "").strip()),
        "last_delivery": last,
    }


def _claim_alert_key(*parts: str) -> bool:
    """Return True the first time `parts` is seen; False on duplicates."""
    key = tuple(str(p) for p in parts)
    with _dedupe_lock:
        if key in _sent_keys:
            return False
        _sent_keys[key] = datetime.now(timezone.utc).isoformat()
        while len(_sent_keys) > TEAM_ALERT_DEDUPE_CACHE_SIZE:
            _sent_keys.popitem(last=False)
        return True


def _recipient_list() -> List[str]:
    raw = os.getenv("TEAM_ALERT_EMAIL_TO", "")
    return [addr.strip() for addr in raw.split(",") if "@" in addr.strip()]


def _select_provider() -> Optional[str]:
    configured = os.getenv("TEAM_ALERT_EMAIL_PROVIDER", "auto").strip().lower()
    has_resend = bool(os.getenv("RESEND_API_KEY", "").strip())
    has_smtp = bool(os.getenv("TEAM_ALERT_SMTP_HOST", "").strip())

    if configured == "resend":
        return "resend" if has_resend else None
    if configured == "smtp":
        return "smtp" if has_smtp else None
    if has_resend:
        return "resend"
    if has_smtp:
        return "smtp"
    return None


def _sender_address(provider: str) -> str:
    explicit = os.getenv("TEAM_ALERT_EMAIL_FROM", "").strip()
    if explicit:
        return explicit
    if provider == "smtp":
        smtp_user = os.getenv("TEAM_ALERT_SMTP_USER", "").strip()
        if smtp_user:
            return smtp_user
    return DEFAULT_RESEND_FROM


def _send_via_resend(
    *,
    sender: str,
    recipients: List[str],
    subject: str,
    text_body: str,
    html_body: str,
    timeout: float = 10.0,
) -> str:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "from": sender,
        "to": recipients,
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }
    response = httpx.post(RESEND_EMAILS_URL, json=payload, headers=headers, timeout=timeout)
    if 200 <= response.status_code < 300:
        try:
            return str(response.json().get("id") or "sent")
        except Exception:
            return "sent"

    fallback_note = ""
    if (
        response.status_code == 403
        and "domain is not verified" in response.text.lower()
        and sender != DEFAULT_RESEND_FROM
    ):
        payload = {**payload, "from": DEFAULT_RESEND_FROM}
        fallback_note = "unverified_domain_fallback_to_onboarding; "
        response = httpx.post(RESEND_EMAILS_URL, json=payload, headers=headers, timeout=timeout)
        if 200 <= response.status_code < 300:
            try:
                msg_id = str(response.json().get("id") or "sent")
            except Exception:
                msg_id = "sent"
            return f"{fallback_note}{msg_id}"

    body_text = response.text[:300]
    # On Resend's unverified sandbox sender, one non-owner recipient in a multi-recipient
    # list rejects the entire batch with 403. Fall back to individual sends so valid
    # recipients still receive the alert while surfacing the warning.
    if response.status_code == 403 and len(recipients) > 1:
        delivered = []
        errors = []
        for single in recipients:
            sub_resp = httpx.post(
                RESEND_EMAILS_URL,
                json={**payload, "to": [single]},
                headers=headers,
                timeout=timeout,
            )
            if 200 <= sub_resp.status_code < 300:
                delivered.append(single)
            else:
                errors.append(f"{sub_resp.status_code}: {sub_resp.text[:160]}")
        if delivered:
            return f"{fallback_note}partial ({len(delivered)}/{len(recipients)} delivered; skipped: {'; '.join(errors)})"

    raise RuntimeError(f"Resend HTTP {response.status_code}: {body_text}")


def _send_via_smtp(
    *,
    sender: str,
    recipients: List[str],
    subject: str,
    text_body: str,
    html_body: str,
    timeout: float = 10.0,
) -> None:
    host = os.getenv("TEAM_ALERT_SMTP_HOST", "").strip()
    port = int(os.getenv("TEAM_ALERT_SMTP_PORT", "587"))
    username = os.getenv("TEAM_ALERT_SMTP_USER", "").strip()
    password = os.getenv("TEAM_ALERT_SMTP_PASSWORD", "")
    use_ssl = os.getenv("TEAM_ALERT_SMTP_SSL", "").strip() == "1" or port == 465
    use_starttls = os.getenv("TEAM_ALERT_SMTP_STARTTLS", "1").strip() != "0"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=timeout, context=context) as server:
            if username:
                server.login(username, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=timeout) as server:
            if use_starttls:
                server.starttls(context=context)
            if username:
                server.login(username, password)
            server.send_message(msg)


def _render_alert_email(
    title: str,
    badge: str,
    rows: List[Tuple[str, str]],
    highlight: Optional[str] = None,
) -> Tuple[str, str]:
    """Build matched plain-text and HTML bodies from `(label, value)` rows."""
    clean_rows = [(k, v) for k, v in rows if v]
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    text_lines = [f"{title} [{badge}]", f"Time: {stamp}", ""]
    if highlight:
        text_lines.extend([f"NOTE: {highlight}", ""])
    for label, val in clean_rows:
        text_lines.append(f"- {label}: {val}")
    text_body = "\n".join(text_lines)

    esc_title = html.escape(title)
    esc_badge = html.escape(badge)
    html_parts = [
        '<div style="font-family:system-ui,-apple-system,sans-serif;max-width:560px;color:#1f2937;">',
        f'<p style="margin:0 0 4px;font-size:12px;color:#6b7280;text-transform:uppercase;">{esc_badge}</p>',
        f'<h2 style="margin:0 0 12px;font-size:18px;">{esc_title}</h2>',
    ]
    if highlight:
        esc_hi = html.escape(highlight)
        html_parts.append(
            f'<div style="padding:10px 12px;margin-bottom:12px;background:#fef3c7;border-radius:6px;font-size:14px;">'
            f"{esc_hi}</div>"
        )
    html_parts.append('<table style="width:100%;border-collapse:collapse;font-size:14px;">')
    for label, val in clean_rows:
        esc_k = html.escape(label)
        esc_v = html.escape(val)
        html_parts.append(
            '<tr>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;color:#6b7280;width:36%;">{esc_k}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-weight:500;">{esc_v}</td>'
            '</tr>'
        )
    html_parts.append("</table>")
    html_parts.append(f'<p style="margin:12px 0 0;font-size:12px;color:#9ca3af;">{html.escape(stamp)}</p>')
    html_parts.append("</div>")
    return text_body, "".join(html_parts)


def send_team_alert_email(
    *,
    subject: str,
    title: str,
    badge: str,
    rows: List[Tuple[str, str]],
    dedupe_key: Tuple[str, ...],
    highlight: Optional[str] = None,
    enabled: Optional[bool] = None,
) -> bool:
    """Send one deduplicated team usage email via Resend or SMTP. Returns True if sent."""
    is_enabled = TEAM_ALERTS_ENABLED if enabled is None else enabled
    if not is_enabled:
        return False

    recipients = _recipient_list()
    provider = _select_provider()
    if not recipients or not provider:
        return False

    if not _claim_alert_key(*dedupe_key):
        return False

    sender = _sender_address(provider)
    text_body, html_body = _render_alert_email(title, badge, rows, highlight=highlight)

    try:
        if provider == "resend":
            detail = _send_via_resend(
                sender=sender,
                recipients=recipients,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
            )
        else:
            _send_via_smtp(
                sender=sender,
                recipients=recipients,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
            )
            detail = "smtp_sent"
        _record_delivery(ok=True, provider=provider, subject=subject, detail=detail)
        return True
    except Exception as error:
        _record_delivery(ok=False, provider=provider, subject=subject, detail=str(error))
        record_degraded_call(
            source=f"telemetry.team_alerts.{provider}",
            detail=f"Could not deliver team alert email {subject!r}.",
            error=error,
            subsystem="TeamAlertEmail",
            consequence="Customer experience and telemetry storage were unaffected.",
        )
        return False


def send_test_team_alert() -> Dict[str, Any]:
    """Send an immediate diagnostic test alert and return the delivery result (admin only)."""
    status_before = get_team_alert_status()
    if not status_before["enabled"]:
        return {**status_before, "sent": False, "reason": "TEAM_ALERTS_ENABLED is false"}
    if not status_before["recipients_configured"]:
        return {**status_before, "sent": False, "reason": "TEAM_ALERT_EMAIL_TO is empty or missing"}
    if not status_before["provider"]:
        return {**status_before, "sent": False, "reason": "Neither RESEND_API_KEY nor TEAM_ALERT_SMTP_HOST is set"}

    test_id = str(uuid.uuid4())[:8]
    sent = send_team_alert_email(
        subject=f"[Concierge] Team alert verification ({test_id})",
        title="Team usage email alerts are connected",
        badge="Diagnostic Check",
        rows=[
            ("Check ID", test_id),
            ("Transport", str(status_before["provider"])),
            ("Sender", str(status_before["sender"])),
        ],
        dedupe_key=("diagnostic_test", test_id),
        enabled=True,
    )
    return {**get_team_alert_status(), "sent": sent}


# ---------------------------------------------------------------------------
# Milestone triggers
# ---------------------------------------------------------------------------

def notify_new_chat_session(
    record: ConversationTelemetryRecord,
    *,
    is_first_turn: bool,
    location: Optional[str] = None,
) -> bool:
    """Alert the team once when a new chat session starts, enriched with first-turn theme tags."""
    if not is_first_turn or not record.session_id:
        return False

    job_label = JOB_LABELS.get(record.primary_job, record.primary_job)
    gap_suffix = " [Unmet Gap]" if record.unmet_need else ""
    short_sid = record.session_id[:12]
    subject = f"[Concierge] New chat session: {job_label}{gap_suffix} ({short_sid})"

    context_str = ", ".join(CONTEXT_TAG_LABELS.get(t, t) for t in record.context_tags)
    emergent_str = ", ".join(record.emergent_themes)
    signals_str = ", ".join(SIGNAL_LABELS.get(s, s) for s in record.active_signals)
    secondary_str = ", ".join(JOB_LABELS.get(j, j) for j in record.secondary_jobs)
    products_str = ", ".join(record.products_shown)

    highlight = None
    if record.unmet_need:
        detail = record.gap_detail or "unspecified gap"
        highlight = f"Unmet need flagged ({record.gap_type}): {detail}"

    rows = [
        ("What they are doing", job_label),
        ("Additional intents", secondary_str),
        ("Topic summary", record.topic_summary),
        ("Context tags", context_str),
        ("Emergent themes", emergent_str),
        ("Decision state", record.decision_state or ""),
        ("Clinical signals", signals_str),
        ("Products shown", products_str),
        ("Location", str(location or "").strip()),
        ("Session ID", record.session_id),
        ("User ID", record.user_id),
    ]
    return send_team_alert_email(
        subject=subject,
        title="A guest started a new Concierge chat",
        badge="New Chat Session",
        rows=rows,
        dedupe_key=("new_session", record.session_id),
        highlight=highlight,
    )


def notify_quiz_routine_generated(
    *,
    user_id: Optional[str],
    location: Optional[str],
    texture: str,
    density: str,
    porosity: str,
    concerns: List[str],
    goals: List[str],
    decision_state: Optional[str],
    step_names: List[str],
    product_names: List[str],
    run_id: Optional[str] = None,
) -> bool:
    """Alert the team when a guest generates a routine via the quiz orchestrator."""
    dedupe_id = run_id or str(uuid.uuid4())
    subject = f"[Concierge] Quiz routine generated: {texture} ({len(step_names)} steps)"
    concerns_str = ", ".join(SIGNAL_LABELS.get(c, c) for c in concerns)
    goals_str = ", ".join(goals)

    rows = [
        ("Curl profile", f"{texture} | {density} density | {porosity}"),
        ("Selected concerns", concerns_str),
        ("Hair goals", goals_str),
        ("Decision state", decision_state or ""),
        ("Routine steps", ", ".join(step_names)),
        ("Products recommended", ", ".join(product_names[:8])),
        ("Location", str(location or "").strip()),
        ("User ID", str(user_id or "anonymous")),
    ]
    return send_team_alert_email(
        subject=subject,
        title="A guest completed the Routine Quiz",
        badge="Quiz Routine Generated",
        rows=rows,
        dedupe_key=("quiz_completed", dedupe_id),
    )


def notify_quiz_routine_in_background(**kwargs: Any) -> None:
    """Schedule a quiz routine completion email on a worker thread."""
    task = asyncio.create_task(asyncio.to_thread(notify_quiz_routine_generated, **kwargs))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def notify_product_clicked(event_row: Dict[str, Any]) -> bool:
    """Alert the team when a guest clicks a recommended product (deduplicated per session + product)."""
    if event_row.get("event_name") != "product_clicked":
        return False

    product_label = (
        str(event_row.get("product_name") or "").strip()
        or str(event_row.get("product_id") or "").strip()
        or str(event_row.get("shopify_id") or "").strip()
        or "Emerson product"
    )
    surface = str(event_row.get("surface") or "app")
    actor = str(event_row.get("session_id") or event_row.get("user_id") or event_row.get("id") or "anon")
    prod_key = str(event_row.get("product_id") or event_row.get("shopify_id") or product_label)

    subject = f"[Concierge] Product clicked: {product_label} ({surface})"
    rows = [
        ("Product", product_label),
        ("Product ID / SKU", str(event_row.get("product_id") or "")),
        ("Shopify ID", str(event_row.get("shopify_id") or "")),
        ("Category", str(event_row.get("category") or "")),
        ("Routine step", str(event_row.get("routine_step") or "")),
        ("Surface", surface),
        ("Session ID", str(event_row.get("session_id") or "")),
        ("User ID", str(event_row.get("user_id") or "")),
        ("Execution ID", str(event_row.get("execution_id") or "")),
    ]
    return send_team_alert_email(
        subject=subject,
        title="A guest clicked a recommended product",
        badge="Product Engagement",
        rows=rows,
        dedupe_key=("product_clicked", actor, prod_key),
    )


def notify_order_paid(order: CommerceOrderRecord) -> bool:
    """Alert the team when Shopify confirms an attributed paid order."""
    amount_str = ""
    if order.total_price is not None:
        currency = order.currency or ""
        amount_str = f"{order.total_price:.2f} {currency}".strip()

    suffix = f" ({amount_str})" if amount_str else ""
    subject = f"[Concierge] Attributed order #{order.order_id}{suffix}"

    items_summary = "; ".join(
        f"{item.get('quantity', 1)}x {item.get('title') or item.get('sku') or item.get('shopify_id') or 'Item'}"
        for item in order.line_items
    )
    rows = [
        ("Order ID", order.order_id),
        ("Order total", amount_str),
        ("Attributed items", items_summary),
        ("Surface", order.surface),
        ("User ID", str(order.user_id or "")),
        ("Session ID", str(order.session_id or "")),
        ("Execution ID", str(order.execution_id or "")),
        ("Plan ID", str(order.plan_id or "")),
    ]
    return send_team_alert_email(
        subject=subject,
        title="Shopify order attributed to Emerson Concierge",
        badge="Order Paid",
        rows=rows,
        dedupe_key=("order_paid", order.order_id),
    )
