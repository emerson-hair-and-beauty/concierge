import asyncio
from typing import List, Dict

from app.chat.models import SIGNAL_NAMES
from app.core.behaviour.ai_models import SIGNAL_EFFORT, SIGNAL_MODEL
from app.core.llm import generate_json

# The prompt texts are in app/core/behaviour/prompts/detectors.py. They keep their names here,
# because Phase 1 (app/routine/plans/generator.py) and the enrichment scripts
# import them from this module.
from app.core.behaviour.prompts.detectors import (
    SIGNAL_DETECTION_PROMPT as DETECTION_PROMPT,
    SIGNAL_FALLBACK_PROMPT as FALLBACK_PROMPT,
    SIGNAL_KNOWN_FORMAT as KNOWN_FORMAT,
    SIGNAL_QUOTES_FORMAT as QUOTES_FORMAT,
)

# Conversation facts that affect routing but must not be persisted. A cause
# like mineral deposits stays true only while the guest's words name it, so
# the fact lives in the message window, not the session.
CONTEXT_FACT_NAMES = ["mineral_buildup"]


# Every label: the signals, then the context facts.
LABEL_NAMES = SIGNAL_NAMES + CONTEXT_FACT_NAMES

# The definition of each label, as the detector reads it. The loop model reads
# the same text, so the detector and the model use the same words
# (docs/REBUILD_PLAN.md, section 6.2).
SIGNAL_DEFINITIONS = DETECTION_PROMPT.split("Signal Definitions:\n\n")[1].split("\n\nConversation:")[0]


def _all_clear(signals: Dict) -> bool:
    return not any(signals.get(k, False) for k in SIGNAL_NAMES)


def _quotes(raw, allowed: set) -> Dict[str, str]:
    """The quotes of the allowed labels, as text, without the empty ones."""
    if not isinstance(raw, dict):
        return {}
    return {k: str(v).strip() for k, v in raw.items() if k in allowed and str(v).strip()}


async def _run_detection(prompt: str, label: str) -> Dict:
    result = await generate_json(prompt, model=SIGNAL_MODEL, effort=SIGNAL_EFFORT)
    print(f"[SignalDetector][{label}] Raw response: {result}")
    signals = {k: bool(result.get(k, False)) for k in SIGNAL_NAMES}
    signals["confidence_score"] = result.get("confidence_score", 0.0)
    signals["evidence_quote"] = result.get("evidence_quote", "")
    for fact in CONTEXT_FACT_NAMES:
        signals[fact] = bool(result.get(fact, False))
    # A quote under a label that is false contradicts the label, so it is dropped.
    signals["quotes"] = _quotes(result.get("quotes"), {k for k in LABEL_NAMES if signals[k]})
    signals["corrections"] = _quotes(result.get("corrections"), set(LABEL_NAMES))
    return signals


async def detect_signals(messages: List[Dict[str, str]], known: str = "") -> Dict:
    """Detect the labels in the messages. Returns each label as true or false,
    with confidence_score, evidence_quote, fallback_used, the quotes, and the
    corrections. `known` is what the concierge already knows about the guest;
    the fixed plan leaves it empty."""
    conversation = "\n".join(
        f"{m.get('role', 'user').upper()}: {m.get('content') or m.get('message', '')}"
        for m in messages
    )
    print(f"[SignalDetector] Conversation sent:\n{conversation}\n")
    suffix = QUOTES_FORMAT + (KNOWN_FORMAT.format(known=known) if known else "")

    # Start the fallback check at the same time as the primary check. It is used
    # only when the primary finds nothing, but then the guest does not wait for a
    # second model call. The cost is one extra small call on every message.
    fallback_task = asyncio.create_task(
        _run_detection(FALLBACK_PROMPT.format(conversation=conversation) + suffix, label="fallback")
    )
    try:
        signals = await _run_detection(DETECTION_PROMPT.format(conversation=conversation) + suffix, label="primary")
        signals["fallback_used"] = False

        if _all_clear(signals):
            print("[SignalDetector] All clear — using fallback detection")
            fallback = await fallback_task
            fallback["fallback_used"] = True
            return fallback

        return signals

    except Exception as e:
        print(f"[SignalDetector] Error: {e}")
        return {k: False for k in LABEL_NAMES} | {
            "confidence_score": 0.0, "evidence_quote": "", "fallback_used": False, "quotes": {}, "corrections": {},
        }
    finally:
        # The primary result was enough, or the check failed. Stop waiting for
        # the fallback, and consume its error so it is not reported as unhandled.
        if not fallback_task.done():
            fallback_task.cancel()
        fallback_task.add_done_callback(lambda t: t.cancelled() or t.exception())
