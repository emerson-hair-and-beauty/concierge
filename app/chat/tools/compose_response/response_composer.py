"""The reply writer: fill in the writer's prompt, and stream the reply.

The texts of the prompt are in app/core/behaviour/prompts/writer.py. This
file chooses the texts that fit the delivery plan and the guest, and fills them in.
"""
from typing import AsyncGenerator

from app.chat.knowledge.decision_states import WRITER_NOTES
from app.chat.models import ResponseComposerInput
from app.core.llm import stream_text

# The texts keep their old private names here. scripts/review/prompt_version.py
# builds the version stamp of each reviewed reply from these names, and the
# dashboard's editor reads them: a new name would change the stamp of a prompt
# that did not change.
from app.core.behaviour.prompts.writer import (
    WRITER_BRAND_FRAMING as _BRAND_FRAMING,
    WRITER_CTA_INSTRUCTIONS as _CTA_INSTRUCTIONS,
    WRITER_DEPTH_INSTRUCTIONS as _DEPTH_INSTRUCTIONS,
    WRITER_DIAGNOSTIC_REASONING_BLOCK as _DIAGNOSTIC_REASONING_BLOCK,
    WRITER_EXPOSURE_INSTRUCTIONS as _EXPOSURE_INSTRUCTIONS,
    WRITER_FIXED_SECTIONS as FIXED_SECTION_DEFAULTS,
    WRITER_HANDOVER_NOTES as _HANDOVER_NOTES,
    WRITER_PHILOSOPHY_BLOCK as _PHILOSOPHY_BLOCK,
    WRITER_PROMPT as _COMPOSER_PROMPT,
    WRITER_RESPONSE_STRUCTURES as _RESPONSE_STRUCTURES,
    WRITER_SHORT_STRUCTURES as _SHORT_STRUCTURES,
    WRITER_TASK_FOOTER as _TASK_FOOTER,
    WRITER_TONE_INSTRUCTIONS as _TONE_INSTRUCTIONS,
    WRITER_VOICE_BLOCK as _VOICE_BLOCK,
)
# A new text that shapes a reply also gets a private name, so the stamp covers it.
from app.core.behaviour.prompts.writer import WRITER_STEP_SELECTIVE_EXPOSURE as _STEP_SELECTIVE_EXPOSURE
from app.core.behaviour.ai_models import WRITER_TEMPERATURE
from app.core.behaviour.limits import CHAT_PRODUCTS_PER_STEP, WRITER_SELECTIVE_PRODUCTS
from app.core.behaviour.prompts.writer import (
    WRITER_CLIMATE_NOTES,
    WRITER_DEFAULT_NOTES,
    WRITER_PRODUCTS_HEADER,
    WRITER_REVISION_NOTE,
    WRITER_STEP_PRODUCTS_HEADER,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_climate_context(composer_input: ResponseComposerInput) -> str:
    env = composer_input.env
    if not env:
        return WRITER_CLIMATE_NOTES["no_data"]

    lines = []
    if env.humidity_level == "high":
        lines.append(WRITER_CLIMATE_NOTES["humidity_high"])
    elif env.humidity_level == "low":
        lines.append(WRITER_CLIMATE_NOTES["humidity_low"])

    if env.hard_water:
        lines.append(WRITER_CLIMATE_NOTES["hard_water"])

    if env.heat_stress == "high":
        lines.append(WRITER_CLIMATE_NOTES["heat_high"])

    if env.ac_exposure == "high":
        lines.append(WRITER_CLIMATE_NOTES["aircon_high"])

    if env.sweat_freq == "high":
        lines.append(WRITER_CLIMATE_NOTES["sweat_high"])

    return "\n".join(lines) if lines else WRITER_CLIMATE_NOTES["none"]


def _build_conversation_block(messages: list) -> str:
    if not messages:
        return "(no conversation provided)"
    lines = []
    for m in messages:
        role = m.get("role", "user").capitalize()
        content = m.get("content") or m.get("message", "")
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


def _build_texture_traits(composer_input: ResponseComposerInput) -> str:
    mods = composer_input.strategy_payload.product_filters.texture_modifiers
    if not mods:
        return "not available"
    return (
        f"shrinkage {mods.shrinkage_factor}, fragility {mods.fragility_index}, "
        f"definition difficulty {mods.definition_difficulty}"
    )


def _resolve_structure(plan) -> str:
    """Pick the structure that fits the length the writer was given.

    At `short` the four-beat structures cannot be satisfied in 1-3 sentences, so
    a two-beat version is used instead. The dashboard can still override this
    entirely via `overrides["response_structure"]`.
    """
    if plan.response_depth == "short":
        return _SHORT_STRUCTURES.get(plan.response_mode, _SHORT_STRUCTURES["educate"])
    return _RESPONSE_STRUCTURES.get(plan.response_mode, _RESPONSE_STRUCTURES["educate"])


def _build_products_section(composer_input: ResponseComposerInput) -> str:
    plan = composer_input.jte_delivery_plan
    if composer_input.products_by_step:
        return _build_step_products_section(composer_input)
    products = composer_input.candidate_products

    if plan.product_exposure == "hidden" or not products:
        return ""

    limit = WRITER_SELECTIVE_PRODUCTS if plan.product_exposure == "selective" else len(products)
    lines = list(WRITER_PRODUCTS_HEADER)
    for p in products[:limit]:
        lines.append(f"- {p.get('content', '')[:250]}")
    return "\n".join(lines)


def _build_step_products_section(composer_input: ResponseComposerInput) -> str:
    """The loop's products, grouped by routine step. The loop already keeps the limits of decision D3."""
    if composer_input.jte_delivery_plan.product_exposure == "hidden":
        return ""
    lines = list(WRITER_STEP_PRODUCTS_HEADER)
    for group in composer_input.products_by_step:
        lines.append(f"{group.title}:")
        lines += [f"- {p.content[:250]}" for p in group.products]
    return "\n".join(lines)


def _exposure_instruction(composer_input: ResponseComposerInput) -> str:
    """How freely the reply may name products. Products grouped by step change the "selective" text."""
    exposure = composer_input.jte_delivery_plan.product_exposure
    if composer_input.products_by_step and exposure == "selective":
        return _STEP_SELECTIVE_EXPOSURE.format(per_step=CHAT_PRODUCTS_PER_STEP)
    return _EXPOSURE_INSTRUCTIONS.get(exposure, "")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def compose_response(
    composer_input: ResponseComposerInput,
    overrides: dict[str, str] | None = None,
    temperature: float = WRITER_TEMPERATURE,
    prompt_override: str | None = None,
) -> AsyncGenerator:
    """`overrides` may set any of: brand_framing, voice_block, philosophy_block,
    diagnostic_reasoning_block, task_footer, tone_instruction, depth_instruction,
    cta_instruction, exposure_instruction, response_structure. Anything omitted
    falls back to the fixed default (scaffold sections) or the JTE-computed
    value (the four per-decision knobs and response structure).

    One generation, streamed."""
    overrides = overrides or {}

    prompt = render_response_prompt(composer_input, overrides)
    # Test-only escape hatch: use the exact edited prompt, rather than the
    # canonical template. Production callers do not pass this argument.
    if prompt_override is not None:
        prompt = prompt_override

    async for chunk in stream_text(prompt, temperature=temperature):
        yield chunk


async def collect_reply(prompt: str, temperature: float) -> tuple[str, list[dict]]:
    """Run one generation to completion, returning its text and usage chunks."""
    parts: list[str] = []
    usage: list[dict] = []
    async for chunk in stream_text(prompt, temperature=temperature):
        if chunk.get("type") == "content":
            parts.append(chunk["content"])
        elif chunk.get("type") == "token_usage":
            usage.append(chunk)
    return "".join(parts), usage


def retry_prompt(prompt: str, guidance: str) -> str:
    """Append directed feedback for a second attempt.

    Only the instruction goes in — never the off-brand example it came from.
    Showing a model text to avoid reliably gets some of that text echoed back.
    """
    return WRITER_REVISION_NOTE.format(prompt=prompt, guidance=guidance)


def render_response_prompt(
    composer_input: ResponseComposerInput,
    overrides: dict[str, str] | None = None,
) -> str:
    """Render the exact LLM prompt without making an LLM call."""
    overrides = overrides or {}
    profile = composer_input.profile_state
    payload = composer_input.strategy_payload
    plan = composer_input.jte_delivery_plan
    decision_state = payload.decision_state or "balanced_routine_first"
    decision_explanation = WRITER_NOTES.get(decision_state, WRITER_DEFAULT_NOTES)
    if composer_input.handover:
        decision_explanation += "\n\n" + _HANDOVER_NOTES.format(handover=composer_input.handover)

    return _COMPOSER_PROMPT.format(
        brand_framing=overrides.get("brand_framing", _BRAND_FRAMING),
        voice_block=overrides.get("voice_block", _VOICE_BLOCK),
        philosophy_block=overrides.get("philosophy_block", _PHILOSOPHY_BLOCK),
        diagnostic_reasoning_block=overrides.get("diagnostic_reasoning_block", _DIAGNOSTIC_REASONING_BLOCK),
        climate_context=_build_climate_context(composer_input),
        texture_label=profile.texture_label,
        texture_type=profile.texture_type,
        porosity=profile.porosity,
        density=profile.density,
        texture_traits=_build_texture_traits(composer_input),
        humidity_response=profile.humidity_response or "not specified",
        routine_flags=", ".join(profile.routine_flags) or "none",
        decision_state=decision_state,
        decision_explanation=decision_explanation,
        conversation=_build_conversation_block(composer_input.recent_messages),
        response_mode=plan.response_mode,
        tone_instruction=overrides.get("tone_instruction", _TONE_INSTRUCTIONS.get(plan.tone_profile, "")),
        depth_instruction=overrides.get("depth_instruction", _DEPTH_INSTRUCTIONS.get(plan.response_depth, "")),
        cta_instruction=overrides.get("cta_instruction", _CTA_INSTRUCTIONS.get(plan.cta_pressure, "")),
        exposure_instruction=overrides.get("exposure_instruction", _exposure_instruction(composer_input)),
        response_structure=overrides.get("response_structure", _resolve_structure(plan)),
        task_footer=overrides.get("task_footer", _TASK_FOOTER),
        products_section=_build_products_section(composer_input),
    )
