"""Deterministic voice checks: the rules that are word lists, not judgement calls.

The word lists and the guidance for each kind of break live in
app/core/behaviour/voice_rules.py. Both the live chat harness
(app/chat/turn/harness.py) and the offline review scripts
(scripts/review/tone_rules.py) call check() here so app/ never imports from
scripts/.
"""
from __future__ import annotations

import re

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
    whether it sounds like Emerson. That question is the tone judge's.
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
