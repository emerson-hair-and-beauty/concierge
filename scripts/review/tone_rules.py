"""Deterministic voice checks — the rules that are word lists, not judgement calls.

Emerson's voice guide contains two kinds of rule, and they need different tools.

**Enumerable rules.** "Never use: holy grail, game changer, obsessed, amazing,
love, perfect." "Never say: You need to... / Guaranteed results... / The secret
is..." And the resolution rule, which names its own tells: "it depends", "varies",
"might", "in some cases". These are lists. A regex catches every instance, costs
nothing, and can say exactly which word was wrong.

**Judgement rules.** Whether a reply carries authority, whether it sounds like a
support ticket, whether it reads like Emerson at all. No word list captures those,
which is what the tone model is for.

Putting the first group through an embedding model was a mistake. Measured on the
trained model, adding hedge words to a firm sentence moved the score by 0.023 on
average — inside the noise — and in one case *raised* it. Meanwhile "likely"
slipped through a 0.85 floor in live output. The model cannot see single-word
hedges, and it never needed to: the word is right there.

So this runs first. It is exact, free, and instant, and its feedback names the
offending word rather than describing a vibe.
"""

from __future__ import annotations

# The word lists live in app/core/behaviour/voice_rules.py, and the check logic
# lives in app/core/voice_check.py so the live chat harness can run it without
# importing from scripts/. Re-export everything here for the review scripts.
from app.core.behaviour.voice_rules import (
    BANNED_PHRASES,
    BANNED_WORDS,
    CONTEXTUAL_HEDGES,
    DASHES,
    INTERNAL_LABELS,
    STRICT_HEDGES,
)
from app.core.behaviour.voice_rules import VOICE_RULE_CATEGORIES as _CATEGORIES
from app.core.voice_check import check, guidance

__all__ = [
    "BANNED_PHRASES",
    "BANNED_WORDS",
    "CONTEXTUAL_HEDGES",
    "DASHES",
    "INTERNAL_LABELS",
    "STRICT_HEDGES",
    "_CATEGORIES",
    "check",
    "guidance",
]
