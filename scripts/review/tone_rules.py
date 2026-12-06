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

import re

# The word lists, and the guidance for each kind of break, are in
# app/core/behaviour/voice_rules.py. This file checks a text against them.
from app.core.behaviour.voice_rules import (
    BANNED_PHRASES,
    BANNED_WORDS,
    CONTEXTUAL_HEDGES,
    DASHES,
    INTERNAL_LABELS,
    STRICT_HEDGES,
)
from app.core.behaviour.voice_rules import VOICE_RULE_CATEGORIES as _CATEGORIES

_ADDRESSES_READER = re.compile(r"\b(?:you|your|you're|youre)\b", re.I)


def check(text: str) -> list[dict]:
    """Return every rule violation in `text`, each with the exact words matched.

    Empty list means the text is clean by these rules — which says nothing about
    whether it sounds like Emerson. That question is the tone model's.
    """
    violations = []
    reader_sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if _ADDRESSES_READER.search(s)]

    for name, (patterns, summary, template) in _CATEGORIES.items():
        found = []
        for pattern in patterns:
            found.extend(match.group(0) for match in re.finditer(pattern, text, flags=re.I))

        if name == "hedge":
            # Soft hedges only count where the sentence is about the reader.
            for pattern in CONTEXTUAL_HEDGES:
                for sentence in reader_sentences:
                    found.extend(m.group(0) for m in re.finditer(pattern, sentence, flags=re.I))

        if found:
            unique = sorted({f.lower() for f in found})
            quoted = ", ".join(f'"{f}"' for f in unique)
            violations.append({
                "category": name,
                "summary": summary,
                "found": unique,
                "guidance": template.format(found=quoted),
            })
    return violations


def guidance(violations: list[dict]) -> str:
    """Combine violations into one instruction for a retry prompt."""
    return "\n".join(v["guidance"] for v in violations)
