"""The intake: the answers of the website's profile builder that change from chat to chat.

The profile builder (concierge-web-demo) saves the curl profile in
user_metadata, and build_profile() reads it from there. Then the first chat
message gives the answers in words, and `intake` gives two of them again: the
main concern and the products in use. These change from chat to chat, so the
harness saves them as facts that the guest told us (source "harness"), before
the engine runs. The intake never changes the curl profile, so a later "Edit
profile" in user_metadata always wins.

The intake facts also mark the chat: the first reply after the builder asks
one question, and the chat asks at most INTAKE_MAX_QUESTIONS in a row.

Until 8 December 2026 the intake also held the curl pattern and the porosity,
from four chips. The builder replaced the chips, and a client that still sends
those fields gets them ignored.
"""
from typing import Collection, List, Optional

from pydantic import BaseModel, Field

from app.chat.models import SituationRecord

# Chip values that mean "no answer".
NO_ANSWER = {"not_sure", "__skip__"}

# The longest answer that the website can send. A longer one gives a 422, and
# the website then sends the message without the intake.
_MAX_ANSWER = 500


class Intake(BaseModel):
    """The answers, as the website sends them. concern_label is the text of the chip."""
    concern: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    concern_label: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)
    current_products: Optional[str] = Field(default=None, max_length=_MAX_ANSWER)


class IntakeFact(BaseModel):
    """One answer, as the situation records keep it.

    The quote is the answer as the guest gave it. The database refuses a fact
    without the guest's words (situation_records_quote in
    scripts/sql/create_situation_records.sql). Until 9 December 2026 the intake
    facts had no quote, so no intake fact was ever saved.
    """
    field: str
    value: str
    content: str
    quote: str


def _answer(value: Optional[str]) -> str:
    """The answer without spaces at the ends, or "" when the guest gave none."""
    text = (value or "").strip()
    return "" if text.lower() in NO_ANSWER else text


def intake_facts(intake: Intake) -> List[IntakeFact]:
    """The facts that the intake gives, one for each answer. An empty answer gives no fact."""
    facts = []
    concern = _answer(intake.concern)
    if concern:
        concern_words = _answer(intake.concern_label) or concern
        facts.append(IntakeFact(
            field="main_concern", value=concern, content=f"main concern: {concern_words}", quote=concern_words,
        ))
    products = _answer(intake.current_products)
    if products:
        facts.append(IntakeFact(
            field="products_used", value=products, content=f"products used now: {products}", quote=products,
        ))
    return facts


def is_intake_record(record: SituationRecord) -> bool:
    """True for a fact that the intake gave. Only the intake saves facts with the source "harness"."""
    return record.category == "user_reported_fact" and record.source == "harness"


def started_with_intake(records: List[SituationRecord], session_id: str) -> bool:
    """True when this chat started with the profile builder."""
    return any(is_intake_record(r) and r.session_id == session_id for r in records)


def is_intake_turn(records: List[SituationRecord], execution_id: str) -> bool:
    """True when the intake facts came with this turn: the first reply after the builder."""
    return any(is_intake_record(r) and r.execution_id == execution_id for r in records)


def needs_first_intake_question(
    records: List[SituationRecord],
    session_id: str,
    questions_in_a_row: int,
    prior_decision_states: Collection[str],
) -> bool:
    """True on the first engine turn of a chat that started with the profile builder.

    The profile check runs before the engine, so the engine's first turn is
    usually the turn after the guest confirms the profile summary (or gives a
    change). Once the engine has asked a question or advised in this chat, this
    returns False.
    """
    if not started_with_intake(records, session_id):
        return False
    if questions_in_a_row > 0 or prior_decision_states:
        return False
    return not any(r.category == "advice" and r.session_id == session_id for r in records)
