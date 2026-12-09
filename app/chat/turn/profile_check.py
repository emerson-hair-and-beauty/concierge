"""The profile check: confirm the curl profile with the guest before looking at the concern.

9 December 2026 (Mrs Eve): right after the website's profile builder, the first
message only summarizes the guest's curl profile and asks whether it is current,
with two tap options ("Yes, that's me" and "Something has changed").

- Neither the summary turn nor the "What has changed?" prompt counts toward
  `count_questions_in_a_row`, because `executions` saves them with the status
  `PROFILE_SUMMARY_STATUS` instead of `"clarification"`.
- When the guest taps "Yes, that's me", the next turn is the engine's first
  turn of the chat, so the loop asks its diagnostic question about the concern.
- When the guest taps "Something has changed", this step asks what changed in
  their own words without calling the loop model yet; their next message then
  goes to the engine.
"""
import json
from typing import Any, AsyncGenerator, Dict, List, Optional

from app.chat.models import ClarificationOption, ClarificationRequest, TurnContext
from app.chat.situation.read import PROFILE_SUMMARY_STATUS
from app.chat.tools.summarize_profile import tool as summarize_profile
from app.chat.turn.intake import NO_ANSWER, Intake
from app.chat.turn.turn_record import TurnRecorder
from app.core.behaviour.prompts.profile_summary import (
    PROFILE_CHANGED_OPTION,
    PROFILE_CONFIRM_OPTION,
    PROFILE_SUMMARY_QUESTION,
    PROFILE_WHAT_CHANGED,
)
from app.core.text import words



def _event(kind: str, content: Any) -> str:
    return json.dumps({"type": kind, "content": content}) + "\n"


def _merged_metadata(metadata: Dict[str, Any], intake: Intake) -> Dict[str, Any]:
    """Overlay the intake's main concern and current products onto user_metadata.

    `user_metadata` may not have the new builder columns yet, while `intake`
    carries this chat's main concern and current products on the first turn.
    """
    merged = dict(metadata)
    concern = (intake.concern_label or intake.concern or "").strip()
    if concern and concern.lower() not in NO_ANSWER:
        merged["main_concern"] = concern
    products = (intake.current_products or "").strip()
    if products and products.lower() not in NO_ANSWER:
        merged["current_products"] = products
    return merged


def _tapped_something_changed(messages: List[Dict[str, str]]) -> bool:
    """True when the guest's new message answers the profile summary with PROFILE_CHANGED_OPTION."""
    if len(messages) < 2:
        return False
    previous, latest = messages[-2], messages[-1]
    if previous.get("role") != "assistant" or latest.get("role") != "user":
        return False
    if not (previous.get("content") or "").rstrip().endswith(PROFILE_SUMMARY_QUESTION):
        return False
    return words(latest.get("content") or "") == words(PROFILE_CHANGED_OPTION)


async def _stream_summary(
    ctx: TurnContext, metadata: Dict[str, Any], recorder: TurnRecorder,
) -> AsyncGenerator[str, None]:
    yield _event("status", "Analysing your situation...")
    out = await summarize_profile.run(summarize_profile.Input(metadata=metadata), ctx)
    recorder.note("summarize_profile", {"source": out.source})
    question = f"{out.summary}\n\n{PROFILE_SUMMARY_QUESTION}"
    options = [
        ClarificationOption(label=PROFILE_CONFIRM_OPTION),
        ClarificationOption(label=PROFILE_CHANGED_OPTION),
    ]
    try:
        yield _event("clarification", ClarificationRequest(question=question, options=options).model_dump())
    finally:
        recorder.status = PROFILE_SUMMARY_STATUS


async def _stream_what_changed(recorder: TurnRecorder) -> AsyncGenerator[str, None]:
    recorder.note("profile_change_requested", {})
    try:
        yield _event("clarification", ClarificationRequest(question=PROFILE_WHAT_CHANGED, options=[]).model_dump())
    finally:
        recorder.status = PROFILE_SUMMARY_STATUS


def profile_check_stream(
    ctx: TurnContext,
    metadata: Dict[str, Any],
    intake: Optional[Intake],
    recorder: TurnRecorder,
) -> Optional[AsyncGenerator[str, None]]:
    """Return the profile-check stream when this turn belongs to the profile check, else None."""
    if intake is not None and summarize_profile.profile_answers(metadata):
        return _stream_summary(ctx, _merged_metadata(metadata, intake), recorder)
    if intake is None and _tapped_something_changed(ctx.messages):
        return _stream_what_changed(recorder)
    return None
