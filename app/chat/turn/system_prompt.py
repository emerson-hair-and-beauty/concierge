"""What the loop model reads: the system prompt, and the message for one turn.

docs/REBUILD_PLAN.md, sections 4.3, 6.2 and 6.4. The texts are in
app/core/behaviour/prompts/loop.py (LOOP_SYSTEM_PROMPT, LOOP_TURN_MESSAGE). This file fills
them in. The prompt gives the model its job, Mrs Eve's knowledge, and a few
limits. It does not tell the model how to think: the model reads the situation
and makes its own guesses, and Mrs Eve's guards check the decision state that
it acts on.

The knowledge comes from its one place: the decision states from
app/chat/knowledge/decision_states.py, and the label definitions from the
signal detector's prompt, so the detector and the model use the same words.
"""
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

from app.chat.knowledge.decision_states import DECISION_STATES
from app.chat.situation import read
from app.chat.tools.detect_signals.signal_detector import SIGNAL_DEFINITIONS
from app.chat.tools.get_history.profile import PROFILE_FACT_VALUES
from app.core.behaviour.limits import CHAT_MAX_PRODUCT_STEPS, CHAT_PRODUCTS_PER_STEP, MAX_QUESTIONS
from app.core.behaviour.prompts.loop import (
    LOOP_AFTER_BREAK,
    LOOP_CHOICE_DUE,
    LOOP_MUST_ADVISE,
    LOOP_MUST_ASK,
    LOOP_NO_MORE_QUESTIONS,
    LOOP_SYSTEM_PROMPT,
    LOOP_TURN_MESSAGE,
)


def _decision_state_notes() -> str:
    blocks = []
    for name, state in DECISION_STATES.items():
        cause = f"cause: {state.cause}\n" if state.cause else ""
        blocks.append(
            f"{name}\n{cause}check before this path: {state.check_before}\nnotes:\n{state.writer_notes}"
        )
    return "\n\n".join(blocks)


SYSTEM_PROMPT = LOOP_SYSTEM_PROMPT.format(
    max_questions=MAX_QUESTIONS,
    products_per_step=CHAT_PRODUCTS_PER_STEP,
    max_product_steps=CHAT_MAX_PRODUCT_STEPS,
    profile_fields=", ".join(PROFILE_FACT_VALUES),
    decision_states=_decision_state_notes(),
    signal_definitions=SIGNAL_DEFINITIONS,
)


def _turn_rule(questions_in_a_row: int, max_questions: int, must_ask: bool, choice_due: bool) -> str:
    if must_ask:
        return LOOP_MUST_ASK
    at_the_limit = questions_in_a_row >= max_questions
    if choice_due:
        return (LOOP_NO_MORE_QUESTIONS if at_the_limit else "") + LOOP_CHOICE_DUE
    return LOOP_MUST_ADVISE if at_the_limit else ""


def _chat_text(messages: List[Dict[str, str]]) -> str:
    """The chat as the model reads it, with a line such as "(14 days later)" at each break."""
    lines = []
    for previous, message in zip([None] + messages[:-1], messages):
        note = read.break_note(previous, message)
        if note:
            lines.append(note)
        speaker = "GUEST" if message.get("role") == "user" else "CONCIERGE"
        lines.append(f"{speaker}: {message.get('content') or ''}")
    return "\n".join(lines)


def turn_message(
    situation: str,
    messages: List[Dict[str, str]],
    questions_in_a_row: int,
    max_questions: int = MAX_QUESTIONS,
    must_ask: bool = False,
    choice_due: bool = False,
    today: Optional[date] = None,
) -> str:
    """The message for one turn: today's date, the situation, the question count, and the chat.

    With `must_ask`, the message tells the model to ask. With `choice_due` (no
    routine and no routine choice in this chat yet), it tells the model to offer
    the routine choice before it advises. At `max_questions` questions in a row,
    it tells the model to ask no more questions. When the guest's new message
    comes after a break, it tells the model that older answers can have changed.
    """
    turn_rule = _turn_rule(questions_in_a_row, max_questions, must_ask, choice_due)
    if read.came_back_after_break(messages):
        turn_rule += LOOP_AFTER_BREAK
    return LOOP_TURN_MESSAGE.format(
        today=(today or datetime.now(timezone.utc).date()).isoformat(),
        situation=situation,
        questions_in_a_row=questions_in_a_row,
        turn_rule=turn_rule,
        chat=_chat_text(messages),
    )
