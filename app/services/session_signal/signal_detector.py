import asyncio
from typing import List, Dict

from app.agents.llm_call.provider import generate_json

SIGNAL_NAMES = [
    "absorption_blocked",
    "hold_loss",
    "breakage_active",
    "buildup_present",
    "coated_feel",
    "scalp_sensitivity",
]

# Conversation facts that affect routing but must not be persisted as monotonic
# session signals. A prior wash is evidence about what has already been tried.
CONTEXT_FACT_NAMES = ["reset_completed", "mineral_buildup"]

_DETECTION_PROMPT = """\
Role: You are an expert Hair Health Analyst. Your goal is to map user complaints to specific hair health "Signals" with high precision.

Detection Instructions:
Analyze the conversation and identify ALL Signals that apply. Multiple signals can be active at the same time. If the user's description is vague or doesn't fit any signal, set all to false.
Be generous in your interpretation — users describe symptoms in casual, everyday language, not clinical terms.

Signal Definitions:

absorption_blocked: Products physically sit on the hair surface and cannot penetrate — the hair actively repels moisture or product despite being clean. Flag when the user has tried products and they are not working, regardless of whether they name the mechanism.
  Example phrases: "nothing absorbs", "products just sit on top", "my hair won't drink anything", "repelling moisture", "hydration won't penetrate", "dry after washing and conditioning even with heavy products", "nothing seems to work no matter what I apply", "curls never feel fully clean after cleansing", "moisture just bounces off", "I've tried everything and nothing works", "tried curl creams and leave-ins but still dry", "doesn't stay moisturised no matter what I use", "brittle even after conditioning"
  DO NOT flag for: general dryness the user attributes to climate, heat, or AC — only dismiss when the user explicitly names an external cause. If they have tried multiple products with no result, flag it.

hold_loss: Curls falling limp, styles not lasting, or hair losing shape and definition over time. Focuses on structure, elasticity, and style longevity.
  Example phrases: "curls drop by noon", "no definition", "styles don't last", "hair goes flat", "loses shape fast", "no hold", "mushy", "limp", "my curls lose definition quickly", "my curls frizz a few hours after wash day", "curls frizz quickly", "curls lose definition quickly especially at the ends", "curls don't clump properly", "styling gel doesn't define my curls for long", "I don't feel or see much of a cast after styling", "after day 2 or day 3 my curls look messy", "curls look frizzy in the morning", "curls frizz after diffusing", "wash day results only last a few days"
  DO NOT flag for: anything degrading over time other than the curl itself. What must get worse is the SHAPE, DEFINITION, VOLUME, or HOLD of the curl. A day count alone is not enough: "by day 3 it is dry" is absorption_blocked, "by day 3 my scalp hurts" is scalp_sensitivity, and neither is hold_loss. Also do not flag frizz in one area while the style holds: "my wash and go lasts a week but I get frizz at the back top" is not hold_loss, because the style lasted. Ask one question before you flag: did the curl lose its shape? If the user says the style lasted, or names a problem that is not the curl shape, do not flag.

breakage_active: Evidence of snapping, excessive shedding, thinning, or weak strands. Focuses on physical integrity and structural damage to the hair shaft.
  Example phrases: "hair keeps snapping", "lots of short pieces", "breaking off", "split ends everywhere", "hair feels weak", "snaps when I detangle", "shedding a lot", "hairfall", "hair loss", "my hair isn't growing", "curls are thinning", "major hair fall when I brush my curls", "hair loss when detangling", "curls are weak or limp"
  DO NOT flag for: "brittle" used alone without corroborating evidence of snapping, shedding, or visible short hairs. Brittle from dryness belongs to absorption_blocked, not breakage_active.

buildup_present: Clear evidence of product or sebum residue: hair/scalp feels heavy, greasy, dull, gunky, or has residue that remains after an ordinary wash. Do not infer buildup from dryness, rough ends, slow absorption, products not working, or loss of moisture alone.
  Example phrases: "hair feels heavy and greasy", "product won't wash out", "dull and weighed down", "residue on scalp", "hair looks dirty fast", "gunky", "hair feels oily", "scalp feels coated with product"

coated_feel: A specific waxy, plastic-like, sticky, or filmy layer on the strand, often from product residue. Do not infer a coating from dryness, roughness, poor moisture retention, or failed absorption without a tactile coated/waxy symptom.
  Example phrases: "waxy feeling", "hair feels coated", "plastic-like texture", "filmy", "silicone buildup", "greasy but not moisturised", "hair feels sticky and waxy"

scalp_sensitivity: Scalp is irritated, itchy, tender, flaky, or reactive — due to sensitivity, dryness, or an adverse reaction to a product, NOT from product buildup. Focuses on scalp comfort and barrier health rather than buildup removal.
  Example phrases: "my scalp is itchy", "flaky scalp", "scalp irritation", "scalp is sensitive", "scalp hurts", "tender scalp after styling", "scalp reacts to products", "my child has a sensitive scalp", "scalp dryness", "scalp is inflamed", "scalp burns", "scalp feels sore", "dandruff", "itchy after washing", "scalp feels irritated by my conditioner"

reset_completed: The guest reports already using a clarifying, chelating, detox, or deep-cleansing shampoo and the current issue remains. Understand equivalent descriptions; do not require a specific phrase or the word "clarified". This is a transient conversation fact, not a diagnosis.

mineral_buildup: Clear evidence points specifically to mineral deposits from hard water or pool water. Do not infer minerals from dryness, roughness, or GCC residence alone.

Conversation:
{conversation}

Return JSON with boolean keys for every signal above, plus confidence_score (0 to 1) and evidence_quote (string). Include reset_completed even when false."""

_FALLBACK_PROMPT = """\
Role: You are an expert Hair Health Analyst.

The user's message didn't clearly match any standard signal patterns. Your job is to reason about what their description *implies* about their hair or scalp health — even if they never used signal vocabulary.

Ask yourself: what situation is this person describing? What does that situation logically suggest about the state of their hair or scalp?

Signals to reason against:

absorption_blocked: Hair actively repels moisture — products bead up or sit on top rather than absorbing.
  Implied by: explicit product-sitting-on-top behaviour, hair that feels dry immediately after applying heavy moisturisers, interventions consistently failing in a way that suggests a physical barrier. NOT implied by: general dryness from climate, heat, or AC; 4C hair struggling with moisture retention as a hair type trait.

hold_loss: Curls or styles lose shape and definition over time.
  Implied by: styles not lasting through the day, results deteriorating between wash days, curls that start defined but don't stay that way.

breakage_active: Physical damage — snapping, shedding, or thinning strands.
  Implied by: noticing short hairs, hair accumulating in brushes or drains, perceiving hair as thinner or weaker than before.

buildup_present: Scalp or strands blocked by old product or sebum.
  Implied by: clear residue, greasy/heavy hair, or hair that looks or feels unclean quickly. Persistent dryness or products that have stopped performing do not establish buildup on their own.

coated_feel: A waxy or filmy layer on the strand blocking moisture.
  Implied by: explicit waxy, sticky, plastic-like, or filmy feel. Dryness or products no longer behaving as expected do not establish a coating on their own.

reset_completed: The guest describes having already done a clarifying, chelating, detox, or deep-cleansing wash while the current problem persisted. Do not infer it from a question about whether to wash.

mineral_buildup: The guest explicitly describes hard-water/mineral deposits or pool minerals affecting the hair. Do not infer it from dryness, roughness, or location alone.

scalp_sensitivity: Scalp is irritated or reactive — not from buildup but from sensitivity or adverse reaction.
  Implied by: scalp discomfort, itching, or flaking after product use; mention of a sensitive or reactive scalp; child or gentle-care context where scalp is the concern; scalp soreness that is not linked to heavy product use.

Only flag a signal if you can reason a clear path from what the user said to what the signal describes. If nothing can be reasonably inferred, set all to false and reflect that in a low confidence score.

User's message:
{conversation}

Return JSON with boolean keys for every signal and context fact above, plus confidence_score (0 to 1) and evidence_quote (string). Include reset_completed even when false."""

def _all_clear(signals: Dict) -> bool:
    return not any(signals.get(k, False) for k in SIGNAL_NAMES)


async def _run_detection(prompt: str, label: str) -> Dict:
    result = await generate_json(prompt)
    print(f"[SignalDetector][{label}] Raw response: {result}")
    signals = {k: bool(result.get(k, False)) for k in SIGNAL_NAMES}
    signals["confidence_score"] = result.get("confidence_score", 0.0)
    signals["evidence_quote"] = result.get("evidence_quote", "")
    signals["reset_completed"] = bool(result.get("reset_completed", False))
    return signals


async def detect_signals(messages: List[Dict[str, str]]) -> Dict[str, bool]:
    conversation = "\n".join(
        f"{m.get('role', 'user').upper()}: {m.get('content') or m.get('message', '')}"
        for m in messages
    )
    print(f"[SignalDetector] Conversation sent:\n{conversation}\n")

    # Start the fallback check at the same time as the primary check. It is used
    # only when the primary finds nothing, but then the guest does not wait for a
    # second model call. The cost is one extra small call on every message.
    fallback_task = asyncio.create_task(
        _run_detection(_FALLBACK_PROMPT.format(conversation=conversation), label="fallback")
    )
    try:
        signals = await _run_detection(_DETECTION_PROMPT.format(conversation=conversation), label="primary")
        signals["fallback_used"] = False

        if _all_clear(signals):
            print("[SignalDetector] All clear — using fallback detection")
            fallback = await fallback_task
            fallback["fallback_used"] = True
            fallback["reset_completed"] = signals.get("reset_completed", False) or fallback.get("reset_completed", False)
            return fallback

        return signals

    except Exception as e:
        print(f"[SignalDetector] Error: {e}")
        return {k: False for k in SIGNAL_NAMES + CONTEXT_FACT_NAMES} | {"confidence_score": 0.0, "evidence_quote": "", "fallback_used": False}
    finally:
        # The primary result was enough, or the check failed. Stop waiting for
        # the fallback, and consume its error so it is not reported as unhandled.
        if not fallback_task.done():
            fallback_task.cancel()
        fallback_task.add_done_callback(lambda t: t.cancelled() or t.exception())
