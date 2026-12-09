"""summarize_profile: a short summary of the curl profile, for the guest to check.

Code calls it on the first message after the profile builder
(app/chat/turn/profile_check.py). The loop model never sees it. A fast model
writes the summary from the saved answers only, never from the chat, so it has
nothing else to mix in. The template takes its place when the model fails, takes
longer than PROFILE_SUMMARY_SECONDS, or breaks a voice rule. The guest confirms
this summary, so a wrong word must never reach them.
"""
import asyncio
import traceback
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from app.chat.models import TurnContext
from app.core import voice_check
from app.core.behaviour.ai_models import PROFILE_SUMMARY_MODEL
from app.core.behaviour.limits import PROFILE_SUMMARY_SECONDS
from app.core.behaviour.prompts.profile_summary import PROFILE_SUMMARY_PROMPT, PROFILE_SUMMARY_TEMPLATE
from app.core.llm import generate_json

# The answers in user_metadata, with the labels of the website's first message
# (buildProfileMessage in concierge-web-demo, web/src/utils/advisorProfile.js).
# If the website adds or renames an answer, change this list too.
ANSWER_LABELS = [
    ("texture", "Curl pattern"),
    ("density", "Density"),
    ("hair_length", "Hair length"),
    ("moisture_behaviour", "Porosity"),
    ("humidity_response", "In humid weather"),
    ("scalp", "Scalp"),
    ("damage", "Chemical treatment in the last 24 months"),
    ("in_ac", "Time in air conditioning"),
    ("has_filtration", "Water filter"),
    ("hair_goals", "Goals"),
    ("main_concern", "Main concern"),
    ("current_products", "Current products"),
]

_SKIP_VALUES = {"not_sure", "__skip__"}


class Input(BaseModel):
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Output(BaseModel):
    summary: Optional[str] = None
    source: Optional[Literal["model", "template"]] = None   # which one the guest got, for the turn record


def profile_answers(metadata: Dict[str, Any]) -> List[Tuple[str, str]]:
    """The answers that the guest gave, as (label, answer). An empty answer is left out."""
    answers = []
    for field, label in ANSWER_LABELS:
        value = metadata.get(field)
        if value is None:
            continue
        if isinstance(value, bool):
            text = "Yes" if value else "No"
        elif isinstance(value, list):
            # The goals are codes, for example "scalp_health".
            text = ", ".join(str(goal).replace("_", " ").strip() for goal in value if goal)
        else:
            text = str(value).strip()
            if field != "current_products" and "_" in text and " " not in text:
                text = text.replace("_", " ")
        if text and text.lower() not in _SKIP_VALUES:
            answers.append((label, text))
    return answers


def _as_text(answers: List[Tuple[str, str]], separator: str) -> str:
    return separator.join(f"{label}: {answer.rstrip('.')}." for label, answer in answers)


async def _model_summary(answers: List[Tuple[str, str]]) -> Optional[str]:
    """The model's summary, or None when it cannot be used."""
    prompt = PROFILE_SUMMARY_PROMPT.format(answers=_as_text(answers, "\n"))
    try:
        data = await asyncio.wait_for(generate_json(prompt, model=PROFILE_SUMMARY_MODEL), PROFILE_SUMMARY_SECONDS)
    except asyncio.TimeoutError:
        print(f"[ProfileSummary] The model took more than {PROFILE_SUMMARY_SECONDS} s. The template takes its place.")
        return None
    except Exception:
        print(f"[ProfileSummary] The model failed. The template takes its place:\n{traceback.format_exc(limit=3)}")
        return None
    summary = data.get("summary") if isinstance(data, dict) else None
    if not isinstance(summary, str) or not summary.strip():
        print(f"[ProfileSummary] The model gave no summary: {data!r}. The template takes its place.")
        return None
    violations = voice_check.check(summary)
    if violations:
        print(f"[ProfileSummary] The summary broke voice rules: {violations}. The template takes its place.")
        return None
    return summary.strip()


async def run(inp: Input, ctx: TurnContext) -> Output:
    """The summary of the saved curl profile, or an empty Output when the profile has no answers."""
    answers = profile_answers(inp.metadata)
    if not answers:
        return Output()
    summary = await _model_summary(answers)
    if summary:
        return Output(summary=summary, source="model")
    return Output(summary=PROFILE_SUMMARY_TEMPLATE.format(answers=_as_text(answers, " ")), source="template")
