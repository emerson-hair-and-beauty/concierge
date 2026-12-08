"""The intake: the guest's answers to the chips before the first chat turn.

The website (concierge-web-demo, src/hooks/useAdvisorChat.js) asks four
questions with tap options: the curl pattern, the porosity, the main concern,
and the products in use. Then it sends one message that holds the answers in
words, and the answers again as `intake`. A guest can also type an answer, so
each value can be a chip value or the guest's own words.

The harness saves each answer as a fact that the guest told us (source
"harness"), before the engine runs. The loop sees the facts in the situation,
and the profile rules use the curl type and the porosity.
"""
import re
from typing import List, Optional

from pydantic import BaseModel, Field

from app.chat.models import SituationRecord

# The curl pattern chips, and the curl type that the profile rules use for each
# one. A chip covers a range, for example "Loose curls (3A-3B)" and "Springy
# curls (3B-3C)". The rules take one type, so the two curl chips get different
# types. The owner chose the types without Mrs Eve, to go live in time
# (8 December 2026). Change them here when she answers.
HAIR_TYPE_CODES = {"wavy": "2B", "loose_curls": "3A", "spring_curls": "3C", "tight_coils": "4B"}

# The porosity chips, and the value that the profile rules use. The rules know
# only low, medium and high. "mixed" (dry ends, other roots) uses the medium
# rules, and the fact keeps the guest's own label, so the loop sees "mixed".
POROSITY_VALUES = {"low": "low", "balanced": "medium", "high": "high", "mixed": "medium"}

# Chip values that mean "no answer".
NO_ANSWER = {"not_sure", "__skip__"}

# A curl type in the guest's own words, for example "3c" or "type 4A".
_CURL_TYPE = re.compile(r"\b([234][abc])\b", re.IGNORECASE)

# The longest answer that the website can send. A longer one gives a 422, and
# the website then sends the message without the intake.
_MAX_ANSWER = 500


class Intake(BaseModel):
    """The answers, as useAdvisorChat.js sends them. The *_label fields are the chip texts."""
    hair_type: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    hair_type_label: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    porosity: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    porosity_label: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    concern: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    concern_label: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    current_products: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)


class IntakeFact(BaseModel):
    """One answer, as the situation records keep it."""
    field: str
    value: str
    content: str


def _answer(value: Optional[str]) -> str:
    """The answer without spaces at the ends, or "" when the guest gave none."""
    text = (value or "").strip()
    return "" if text.lower() in NO_ANSWER else text


def _rules_note(label: str, rules_value: str) -> str:
    return "" if label.lower() == rules_value.lower() else f"; the routine rules use {rules_value}"


def _curl_pattern(intake: Intake) -> Optional[IntakeFact]:
    answer = _answer(intake.hair_type)
    if not answer:
        return None
    typed = _CURL_TYPE.search(answer)
    code = HAIR_TYPE_CODES.get(answer.lower()) or (typed.group(1).upper() if typed else None)
    label = _answer(intake.hair_type_label) or answer
    # Words with no curl type stay a fact for the loop. The profile rules skip them.
    return IntakeFact(
        field="texture_type", value=code or answer, content=f"curl pattern: {label}{_rules_note(label, code or label)}",
    )


def _porosity(intake: Intake) -> Optional[IntakeFact]:
    answer = _answer(intake.porosity)
    if not answer:
        return None
    rules_value = POROSITY_VALUES.get(answer.lower())
    label = _answer(intake.porosity_label) or answer
    return IntakeFact(
        field="porosity", value=rules_value or answer,
        content=f"porosity: {label}{_rules_note(label, rules_value or label)}",
    )


def _plain_fact(field: str, value: Optional[str], label: Optional[str], name: str) -> Optional[IntakeFact]:
    answer = _answer(value)
    if not answer:
        return None
    return IntakeFact(field=field, value=answer, content=f"{name}: {_answer(label) or answer}")


def intake_facts(intake: Intake) -> List[IntakeFact]:
    """The facts that the intake gives, one for each answer. An empty answer gives no fact."""
    facts = [
        _curl_pattern(intake),
        _porosity(intake),
        _plain_fact("main_concern", intake.concern, intake.concern_label, "main concern"),
        _plain_fact("products_used", intake.current_products, None, "products used now"),
    ]
    return [fact for fact in facts if fact]


def is_intake_record(record: SituationRecord) -> bool:
    """True for a fact that the intake gave. Only the intake saves facts with the source "harness"."""
    return record.category == "user_reported_fact" and record.source == "harness"


def started_with_intake(records: List[SituationRecord], session_id: str) -> bool:
    """True when this chat started with the intake chips."""
    return any(is_intake_record(r) and r.session_id == session_id for r in records)


def is_intake_turn(records: List[SituationRecord], execution_id: str) -> bool:
    """True when the intake facts came with this turn: the first reply after the chips."""
    return any(is_intake_record(r) and r.execution_id == execution_id for r in records)
