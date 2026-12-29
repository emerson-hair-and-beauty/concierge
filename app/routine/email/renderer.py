"""Branded Emerson HTML and plain-text customer routine email renderer.

Respects Emerson's voice rules (app/core/behaviour/voice_rules.py):
- No em-dashes, en-dashes, or hype phrases
- Plain-English step headings instead of internal snake_case decision state names
- Outbound product links are stamped with Concierge attribution for click & order tracking
"""
from __future__ import annotations

import html
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.chat.knowledge.routine_steps import ROUTINE_STEPS
from app.chat.models import Product, ProfileState
from app.chat.turn.product_cards import product_card
from app.core.behaviour.prompts.check_in import CHECK_IN_BUTTON, CHECK_IN_CLOSING, CHECK_IN_SUBJECT
from app.routine.email.models import (
    CheckInEmailPayload,
    RoutineEmailPayload,
    RoutineEmailProduct,
    RoutineEmailStep,
)
from app.tracking.telemetry.attribution import stamp_product_cards

# Customer-facing plain-English routine focus titles for Mrs Eve's decision states.
FOCUS_TITLES: Dict[str, str] = {
    "reset_first": "Clarify and Reset Routine",
    "repair_first": "Strengthen and Repair Routine",
    "moisture_first": "Deep Hydration Routine",
    "hydration_first": "Deep Hydration Routine",
    "hold_and_definition_first": "Curl Hold and Definition Routine",
    "scalp_calm_first": "Calm and Balanced Scalp Routine",
    "climate_control_first": "Climate and Humidity Protection Routine",
    "balanced_routine_first": "Balanced Wash-Day Routine",
    "reinforce_current_routine": "Consistent Curl Maintenance Routine",
}

STEP_GUIDANCE: Dict[str, str] = {
    "gentle_cleanse": "Cleanse the scalp thoroughly with lukewarm water without stripping natural lipids.",
    "cleanse": "Wash the scalp cleanly from root to mid-length and rinse well.",
    "clarify": "Lift old product and sebum buildup from the hair shaft so moisture can enter cleanly.",
    "chelate": "Remove hard-water mineral deposits from the strand before conditioning.",
    "condition": "Work conditioner through wet sections from ends upward to restore slip and hydration.",
    "light_condition": "Apply a lightweight conditioner mainly through mid-lengths and ends to avoid weight.",
    "protein_treatment": "Support strand elasticity and structure, then rinse thoroughly.",
    "scalp_treatment": "Apply directly to clean scalp sections to soothe and support the scalp barrier.",
    "moisture_seal": "Lock water into damp curls before styling.",
    "moisturise": "Smooth leave-in moisture evenly through soaking-wet or damp sections.",
    "light_styler": "Rake and glaze a light layer through wet curls for weightless definition.",
    "anti_humectant_styler": "Seal the curl cast against outside humidity before air-drying or diffusing.",
    "style": "Apply evenly in sections on wet hair to encourage clumping and shape.",
    "gel_or_cast": "Glaze and scrunch to form a supportive cast while curls dry completely.",
    "seal": "Smooth a few drops over dry or damp ends to finish and soften any cast.",
    "sealant": "Smooth a light finishing oil over dry curls to break the cast and seal the cuticle.",
    "steam_or_heat_treatment": "Use gentle warmth or shower steam during conditioning to help low-porosity cuticles absorb water.",
    "stretch_or_elongate": "Use tension diffusing or banding once dry to preserve length without direct high heat.",
    "maintain_current_steps": "Keep your current wash and styling rhythm steady and reassess after two to three washes.",
}


def focus_title_for(decision_state: Optional[str]) -> str:
    if not decision_state:
        return "Your Personalized Curl Routine"
    return FOCUS_TITLES.get(decision_state, "Your Personalized Curl Routine")


def format_profile_line(
    *,
    texture: Optional[str] = None,
    porosity: Optional[str] = None,
    density: Optional[str] = None,
) -> str:
    parts: List[str] = []
    if texture and texture.lower() != "unknown":
        parts.append(str(texture).strip())
    if porosity and porosity.lower() != "unknown":
        p_val = str(porosity).strip()
        parts.append(p_val if "porosity" in p_val.lower() else f"{p_val} porosity")
    if density and density.lower() != "unknown":
        d_val = str(density).strip()
        parts.append(d_val if "density" in d_val.lower() else f"{d_val} density")
    return ", ".join(parts)


def _stamp_raw_products(
    raw_products: Iterable[Dict[str, Any]],
    *,
    user_id: Optional[str],
    session_id: Optional[str],
    execution_id: Optional[str],
    surface: str,
) -> List[RoutineEmailProduct]:
    cards: List[Dict[str, Any]] = []
    for prod in raw_products:
        if not isinstance(prod, dict):
            continue
        meta = prod.get("metadata") if isinstance(prod.get("metadata"), dict) else {}
        pid = str(prod.get("id") or meta.get("sku") or "").strip()
        name = str(meta.get("name") or prod.get("name") or "").strip()
        if not name:
            continue
        cards.append({
            "id": pid,
            "name": name,
            "brand": str(meta.get("brand") or prod.get("brand") or "").strip(),
            "category": str(meta.get("category") or prod.get("category") or "").strip(),
            "url": str(meta.get("product_url") or prod.get("url") or "").strip(),
            "image": str(meta.get("image_url") or prod.get("image_url") or prod.get("image") or "").strip(),
        })

    if cards and (user_id or session_id or execution_id):
        cards = stamp_product_cards(
            cards,
            user_id=user_id or "email_guest",
            session_id=session_id or "routine_email",
            execution_id=execution_id,
            surface=surface,
        )

    out: List[RoutineEmailProduct] = []
    for card in cards:
        chosen_url = str(card.get("tracking_url") or "").strip()
        raw_url = str(card.get("url") or "").strip()
        # In an email client, relative paths (`/api/telemetry/go?...`) cannot be clicked;
        # only use tracking_url if TELEMETRY_PUBLIC_URL made it an absolute https URL.
        final_url = chosen_url if chosen_url.startswith(("https://", "http://")) else raw_url
        out.append(RoutineEmailProduct(
            id=str(card.get("id") or ""),
            name=str(card.get("name") or ""),
            brand=str(card.get("brand") or ""),
            category=str(card.get("category") or ""),
            url=final_url if final_url.startswith(("https://", "http://")) else "",
            image_url=str(card.get("image") or ""),
        ))
    return out


def payload_from_quiz_routine(
    *,
    email: str,
    routine_data: Dict[str, Any],
    first_name: Optional[str] = None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
    execution_id: Optional[str] = None,
    profile_summary: str = "",
    surface: str = "quiz",
) -> RoutineEmailPayload:
    """Build a RoutineEmailPayload from a Quiz `routine_json` object."""
    raw_steps = routine_data.get("routine") or routine_data.get("steps") or []
    decision_state = routine_data.get("decision_state")
    intro = str(
        routine_data.get("summary")
        or routine_data.get("overview")
        or routine_data.get("intro_note")
        or ""
    ).strip()
    # Replace any accidental em/en dashes from older stored LLM summaries
    intro = intro.replace("—", ", ").replace("–", "-")

    steps: List[RoutineEmailStep] = []
    for idx, item in enumerate(raw_steps, start=1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("action") or item.get("title") or item.get("step") or f"Step {idx}").strip()
        notes = str(item.get("notes") or "").strip().replace("—", ", ").replace("–", "-")
        raw_ing = item.get("ingredients")
        if isinstance(raw_ing, list):
            ingredients = ", ".join(str(x).strip() for x in raw_ing if str(x).strip())
        else:
            ingredients = str(raw_ing or "").strip()

        products = _stamp_raw_products(
            item.get("products") or [],
            user_id=user_id,
            session_id=session_id,
            execution_id=execution_id,
            surface=surface if surface in ("quiz", "advisor_chat", "app") else "quiz",
        )
        steps.append(RoutineEmailStep(
            step_number=idx,
            title=title,
            notes=notes,
            ingredients=ingredients,
            products=products,
        ))

    if not steps:
        raise ValueError("Routine contains no steps to email")

    return RoutineEmailPayload(
        email=email,
        first_name=first_name,
        user_id=user_id,
        session_id=session_id,
        execution_id=execution_id,
        surface=surface if surface in ("quiz", "advisor_chat", "app") else "quiz",
        focus_title=str(routine_data.get("focus_title") or focus_title_for(decision_state)),
        profile_summary=profile_summary or str(routine_data.get("profile_summary") or ""),
        intro_note=intro,
        steps=steps,
    )


def payload_from_chat_advice(
    *,
    email: str,
    decision_state: str,
    step_keys: List[str],
    products: List[Product],
    profile: Optional[ProfileState] = None,
    unknown_profile_fields: Optional[set] = None,
    first_name: Optional[str] = None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
    execution_id: Optional[str] = None,
) -> RoutineEmailPayload:
    """Build a RoutineEmailPayload from an Advisor Chat decision state, Mrs Eve's steps, and products."""
    unknown = unknown_profile_fields or set()
    prof_line = ""
    if profile is not None:
        prof_line = format_profile_line(
            texture=None if "texture_type" in unknown else (profile.texture_label or profile.texture_type),
            porosity=None if "porosity" in unknown else profile.porosity,
            density=None if "density" in unknown else profile.density,
        )

    # Match products to the first fitting routine step by routine_step or category.
    unassigned = list(products)
    steps: List[RoutineEmailStep] = []
    valid_keys = [k for k in step_keys if k in ROUTINE_STEPS] or ["cleanse", "condition", "style"]

    for idx, key in enumerate(valid_keys, start=1):
        step_def = ROUTINE_STEPS[key]
        matched: List[Product] = []
        remaining: List[Product] = []
        for prod in unassigned:
            p_step = (prod.metadata.routine_step or "").strip().lower()
            p_cat = (prod.metadata.category or "").strip()
            if p_step == key or (step_def.categories and p_cat in step_def.categories):
                matched.append(prod)
            else:
                remaining.append(prod)
        unassigned = remaining

        stamped = _stamp_raw_products(
            [product_card(p) for p in matched],
            user_id=user_id,
            session_id=session_id,
            execution_id=execution_id,
            surface="advisor_chat",
        )
        steps.append(RoutineEmailStep(
            step_number=idx,
            title=step_def.title,
            notes=STEP_GUIDANCE.get(key, ""),
            products=stamped,
        ))

    if unassigned and steps:
        extra = _stamp_raw_products(
            [product_card(p) for p in unassigned],
            user_id=user_id,
            session_id=session_id,
            execution_id=execution_id,
            surface="advisor_chat",
        )
        steps[-1].products.extend(extra)

    return RoutineEmailPayload(
        email=email,
        first_name=first_name,
        user_id=user_id,
        session_id=session_id,
        execution_id=execution_id,
        surface="advisor_chat",
        focus_title=focus_title_for(decision_state),
        profile_summary=prof_line,
        intro_note="Here is the step-by-step routine we put together for your curls at Emerson Hair and Beauty.",
        steps=steps,
    )


def _greeting(first_name: Optional[str]) -> str:
    clean_name = (first_name or "").strip()
    return f"Hi {clean_name}," if clean_name else "Hello,"


def _branded_html(title: str, body_parts: List[str]) -> str:
    """The Emerson frame of every customer email: the header, the body, and the sign-off."""
    return "".join([
        '<div style="background-color:#faf8f5;padding:28px 16px;font-family:Georgia,serif;color:#1f1c18;">',
        '<div style="max-width:600px;margin:0 auto;background-color:#ffffff;border:1px solid #e7e2da;border-radius:8px;overflow:hidden;">',
        '<div style="padding:24px 28px;background-color:#1f1c18;color:#faf8f5;">',
        '<p style="margin:0 0 6px;font-family:system-ui,-apple-system,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#d6cec2;">Emerson Hair &amp; Beauty</p>',
        f'<h1 style="margin:0;font-size:22px;font-weight:normal;line-height:1.3;">{html.escape(title)}</h1>',
        '</div>',
        '<div style="padding:26px 28px;font-family:system-ui,-apple-system,sans-serif;font-size:15px;line-height:1.6;color:#2c2824;">',
        *body_parts,
        '<p style="margin:0;font-size:14px;color:#1f1c18;">Warmly,<br><strong>Emerson Hair &amp; Beauty</strong></p>',
        '</div>',
        '</div>',
        '</div>',
    ])


def render_check_in_email(payload: CheckInEmailPayload) -> Tuple[str, str, str]:
    """Render `(subject, text_body, html_body)` for a check-in."""
    paragraphs = [_greeting(payload.first_name), payload.recap, payload.question, CHECK_IN_CLOSING]
    text_parts = ["EMERSON HAIR & BEAUTY", *paragraphs]
    body_parts = [f'<p style="margin:0 0 16px;">{html.escape(paragraph)}</p>' for paragraph in paragraphs]
    if payload.chat_url:
        text_parts.append(f"{CHECK_IN_BUTTON}: {payload.chat_url}")
        body_parts.append(
            f'<p style="margin:0 0 22px;"><a href="{html.escape(payload.chat_url, quote=True)}" '
            'style="display:inline-block;padding:11px 20px;background-color:#1f1c18;color:#faf8f5;'
            f'border-radius:6px;text-decoration:none;">{html.escape(CHECK_IN_BUTTON)}</a></p>'
        )
    text_parts.append("Warmly,\nEmerson Hair & Beauty")
    return CHECK_IN_SUBJECT, "\n\n".join(text_parts), _branded_html(CHECK_IN_SUBJECT, body_parts)


def render_routine_email(payload: RoutineEmailPayload) -> Tuple[str, str, str]:
    """Render `(subject, text_body, html_body)` for a customer's personalized routine."""
    greeting = _greeting(payload.first_name)
    subject = f"Your Emerson Curl Routine: {payload.focus_title}"

    # 1. Plain-text version
    text_lines = [
        "EMERSON HAIR & BEAUTY",
        payload.focus_title,
        "",
        greeting,
    ]
    if payload.intro_note:
        text_lines.extend(["", payload.intro_note])
    if payload.profile_summary:
        text_lines.extend(["", f"Curl profile: {payload.profile_summary}"])
    text_lines.append("")

    for step in payload.steps:
        text_lines.append(f"Step {step.step_number}: {step.title}")
        if step.notes:
            text_lines.append(f"  {step.notes}")
        if step.ingredients:
            text_lines.append(f"  Key ingredients to look for: {step.ingredients}")
        for prod in step.products:
            brand_prefix = f"{prod.brand} " if prod.brand and not prod.name.lower().startswith(prod.brand.lower()) else ""
            line = f"  * {brand_prefix}{prod.name}"
            if prod.url:
                line += f" ({prod.url})"
            text_lines.append(line)
        text_lines.append("")

    text_lines.extend([
        "Keep this routine consistent for two to three wash days before adjusting one variable at a time.",
        "",
        "Warmly,",
        "Emerson Hair & Beauty",
    ])
    text_body = "\n".join(text_lines)

    # 2. Branded HTML version
    esc_greeting = html.escape(greeting)

    html_parts = [
        f'<p style="margin:0 0 12px;">{esc_greeting}</p>',
    ]

    if payload.intro_note:
        html_parts.append(f'<p style="margin:0 0 16px;color:#4a443d;">{html.escape(payload.intro_note)}</p>')

    if payload.profile_summary:
        html_parts.append(
            '<div style="margin:0 0 22px;padding:10px 14px;background-color:#f6f3ee;border-radius:6px;font-size:13px;color:#575049;">'
            f'<strong>Curl profile:</strong> {html.escape(payload.profile_summary)}'
            '</div>'
        )

    for step in payload.steps:
        html_parts.extend([
            '<div style="margin:0 0 18px;padding:16px 18px;border:1px solid #ebe6de;border-radius:8px;">',
            f'<p style="margin:0 0 4px;font-size:11px;font-weight:600;letter-spacing:1.2px;text-transform:uppercase;color:#8a7e70;">Step {step.step_number}</p>',
            f'<h2 style="margin:0 0 8px;font-size:17px;color:#1f1c18;">{html.escape(step.title)}</h2>',
        ])
        if step.notes:
            html_parts.append(f'<p style="margin:0 0 10px;font-size:14px;color:#4a443d;">{html.escape(step.notes)}</p>')
        if step.ingredients:
            html_parts.append(
                f'<p style="margin:0 0 10px;font-size:13px;color:#6b6258;"><strong>Focus ingredients:</strong> {html.escape(step.ingredients)}</p>'
            )
        if step.products:
            html_parts.append('<div style="margin-top:10px;padding-top:10px;border-top:1px solid #f2eee8;">')
            for prod in step.products:
                brand_prefix = (
                    f"{prod.brand} "
                    if prod.brand and not prod.name.lower().startswith(prod.brand.lower())
                    else ""
                )
                esc_pname = html.escape(f"{brand_prefix}{prod.name}")
                if prod.url:
                    esc_url = html.escape(prod.url, quote=True)
                    html_parts.append(
                        '<p style="margin:6px 0;font-size:14px;">'
                        f'<strong>{esc_pname}</strong> '
                        f'&middot; <a href="{esc_url}" style="color:#7c5c38;text-decoration:underline;">View at Emerson</a>'
                        '</p>'
                    )
                else:
                    html_parts.append(f'<p style="margin:6px 0;font-size:14px;"><strong>{esc_pname}</strong></p>')
            html_parts.append('</div>')
        html_parts.append('</div>')

    html_parts.extend([
        '<p style="margin:22px 0 14px;font-size:14px;color:#575049;">'
        'Keep this routine consistent for two to three wash days before adjusting one variable at a time.'
        '</p>',
    ])
    return subject, text_body, _branded_html(payload.focus_title, html_parts)
