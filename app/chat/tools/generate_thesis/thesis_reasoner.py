"""
Thesis step: test the decision engine's path before the concierge gives advice.

The decision engine picks a path (for example reset_first). That path is the thesis.
The model does not choose the thesis. It picks the strongest rival from a fixed list
of engine paths, decides if one question can tell the two apart, and writes the
words: the thesis, the rival, the question, and the tap options.

The code, not the model, decides if the concierge asks. This keeps the limits fixed:
one question per turn, and a maximum of MAX_QUESTIONS questions in a row before the
concierge gives advice. After the guest answers, the engine runs again on the full
chat. If the answer changes the path, the thesis changes with it.

The step is on by default. Set THESIS_CLARIFY=0 to turn it off. When it is off,
the pipeline uses the old clarification gate.

The prompt texts are in app/core/behaviour/prompts/fixed_plan.py, the question
limit in limits.py, and the switch in switches.py, in the same folder.
"""
from typing import Dict, List, Optional

from pydantic import BaseModel

from app.core.behaviour.limits import MAX_QUESTIONS, SIGNAL_WINDOW
from app.core.behaviour.prompts.fixed_plan import (
    THESIS_FIRST_LEAD_IN,
    THESIS_FOLLOW_UP_LEAD_IN,
    THESIS_PROMPT,
)
from app.core.behaviour.switches import THESIS_CLARIFY
from app.core.llm import generate_reasoning_json
from app.chat.models import (
    ClarificationOption,
    ClarificationRequest,
    EnvironmentalContext,
    ProfileState,
)
from app.chat.knowledge.decision_states import RIVAL_PATHS, THESIS_PATHS, WRITER_NOTES

# THESIS_PATHS and RIVAL_PATHS live in app/chat/knowledge/decision_states.py.


class ThesisReasoning(BaseModel):
    """The model's answer: the JSON keys at the end of THESIS_PROMPT. Code adds `thesis`.

    An answer with the wrong shape counts as a failed call: the concierge gives
    advice without a question.
    """
    rival: Optional[str] = None
    deciding_fact: Optional[str] = None
    already_known: List[str] = []
    confidence: Optional[str] = None          # "low", "medium" or "high"
    decision: Optional[str] = None            # "ask" or "advise"
    decision_reason: Optional[str] = None
    user_wants_answer: bool = False
    symptoms: List[str] = []
    lead_in: Optional[str] = None
    question: Optional[str] = None
    options: List[str] = []
    thesis: Optional[str] = None              # the engine's path, set by code, never by the model

# Questions asked in a row for each session. The count goes back to 0 when the
# concierge gives advice. It lives in memory, like the advisor chat history.
_questions_in_a_row: Dict[str, int] = {}


def build_prompt(
    messages: List[Dict[str, str]],
    profile: ProfileState,
    env: EnvironmentalContext,
    asked: int,
    thesis_path: str,
) -> str:
    conversation = "\n".join(
        f"{'GUEST' if m.get('role') == 'user' else 'CONCIERGE'}: {m.get('content', '')}"
        for m in messages[-SIGNAL_WINDOW:]
    )
    rivals = "\n".join(f"- {p}: {THESIS_PATHS[p]}" for p in RIVAL_PATHS if p != thesis_path)
    return THESIS_PROMPT.format(
        thesis_path=thesis_path,
        thesis_plain=THESIS_PATHS.get(thesis_path, "no cause found yet. If the guest names symptoms, decision is \"advise\""),
        thesis_notes=WRITER_NOTES.get(thesis_path, "") if thesis_path in THESIS_PATHS else "(none)",
        rivals=rivals,
        texture=profile.texture_label,
        porosity=profile.porosity,
        density=profile.density,
        country=env.country or "not saved",
        hard_water="yes" if env.hard_water is True else ("no" if env.hard_water is False else "not known"),
        chemical=profile.chemical_treatment or "unknown",
        scalp=profile.scalp_state or "unknown",
        humidity=profile.humidity_response or "unknown",
        goals=", ".join(profile.hair_goals) if profile.hair_goals else "unknown",
        conversation=conversation,
        asked=asked,
        max_q=MAX_QUESTIONS,
        lead_in_rule=THESIS_FOLLOW_UP_LEAD_IN if asked else THESIS_FIRST_LEAD_IN,
    )


def should_ask(reasoning: Dict, asked: int) -> bool:
    """The rules for a question. The model gives its view; the code decides."""
    if asked >= MAX_QUESTIONS:
        return False                      # never ask more than MAX_QUESTIONS in a row
    if reasoning.get("user_wants_answer"):
        return False                      # the guest wants advice now
    if reasoning.get("decision") != "ask":
        return False                      # the model sees enough to advise, or a question would change nothing
    if not reasoning.get("question") or len(reasoning.get("options") or []) < 2:
        return False                      # a question needs text and tap options
    if not reasoning.get("symptoms"):
        return True                       # no hair problem named yet: ask what they notice
    if reasoning.get("thesis") not in THESIS_PATHS:
        return False                      # the engine path names no cause to test
    if reasoning.get("rival") not in RIVAL_PATHS or reasoning.get("rival") == reasoning.get("thesis"):
        return False                      # the rival must be another engine path
    if reasoning.get("confidence") == "high":
        return False                      # the rival is already ruled out
    return bool(reasoning.get("lead_in"))  # a question without a lead-in feels abrupt


def question_text(reasoning: Dict) -> str:
    """The lead-in (the guest's symptoms and the two causes), then the question, as one message."""
    parts = [reasoning.get("lead_in"), reasoning.get("question")]
    text = " ".join(p.strip() for p in parts if p and p.strip())
    return text[:1].upper() + text[1:]   # the lead-in can start with the guest's own lower-case words


async def run_thesis_step(
    session_id: str,
    messages: List[Dict[str, str]],
    profile: ProfileState,
    env: EnvironmentalContext,
    decision_state: str | None,
) -> tuple[Dict, ClarificationRequest | None]:
    """Return the reasoning, and a question if the concierge must ask one.
    If the model call fails, return no question, so the concierge gives advice as before."""
    asked = _questions_in_a_row.get(session_id, 0)
    if asked >= MAX_QUESTIONS:
        # The concierge gives advice now. Skip the model call, so the guest does not wait for it.
        _questions_in_a_row[session_id] = 0
        return {}, None
    try:
        reasoning = await generate_reasoning_json(build_prompt(messages, profile, env, asked, decision_state))
        ThesisReasoning.model_validate(reasoning)   # an answer with the wrong shape counts as a failure
    except Exception as e:
        print(f"[Thesis] Reasoning failed, the concierge gives advice without it: {e}")
        return {}, None

    reasoning["thesis"] = decision_state   # the engine's path, never the model's
    print(f"[Thesis] asked={asked} reasoning={reasoning}")
    if should_ask(reasoning, asked):
        _questions_in_a_row[session_id] = asked + 1
        question = ClarificationRequest(
            question=question_text(reasoning),
            options=[ClarificationOption(label=o) for o in reasoning["options"][:4]],
        )
        return reasoning, question

    _questions_in_a_row[session_id] = 0
    return reasoning, None
