"""update_curl_profile: validate a guest's curl profile changes against the form's options.

Code checks two things before any update is accepted:
1. Each `quote` appears word-for-word in the guest's recent messages, so the
   model cannot invent a profile change the guest did not say.
2. Each `value` fits one of the profile builder's own options
   (`app/chat/knowledge/profile_options.py`).

Following the tool contract (`docs/REBUILD_PLAN.md`, section 8.2), this tool
never writes directly to the database: it returns the validated `metadata_patch`
and `applied` updates, and the harness persists them to `user_metadata` and
`situation_records`.
"""
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from app.chat.knowledge.profile_options import (
    PROFILE_UPDATE_FIELDS,
    metadata_patch_for_updates,
    normalize_profile_value,
)
from app.chat.models import TurnContext
from app.core.behaviour.limits import SIGNAL_WINDOW as WINDOW
from app.core.text import quote_in

ProfileFieldName = Literal[PROFILE_UPDATE_FIELDS]


class ProfileFieldUpdate(BaseModel):
    field: ProfileFieldName = Field(description="The curl profile field to update.")
    value: Union[str, List[str]] = Field(description="The new value matching the profile builder's options.")
    quote: str = Field(description="The guest's exact words from the chat supporting this change.")


class AppliedProfileUpdate(BaseModel):
    field: str
    value: Union[str, List[str]]
    quote: str


class Input(BaseModel):
    updates: List[ProfileFieldUpdate] = Field(
        min_length=1,
        max_length=len(PROFILE_UPDATE_FIELDS),
        description="One or more curl profile updates stated by the guest.",
    )


class Output(BaseModel):
    applied: List[AppliedProfileUpdate] = Field(default_factory=list)
    metadata_patch: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None


async def run(inp: Input, ctx: TurnContext) -> Output:
    guest_words = " ".join(
        m.get("content") or "" for m in ctx.messages[-WINDOW:] if m.get("role") == "user"
    )

    applied: List[AppliedProfileUpdate] = []
    values_by_field: Dict[str, Any] = {}
    for item in inp.updates:
        if not quote_in(item.quote, guest_words):
            return Output(
                error=f"The quote {item.quote!r} is not in the guest's recent messages word for word.",
            )
        canonical, err = normalize_profile_value(item.field, item.value)
        if err:
            return Output(error=err)
        applied.append(AppliedProfileUpdate(field=item.field, value=canonical, quote=item.quote))
        values_by_field[item.field] = canonical

    return Output(
        applied=applied,
        metadata_patch=metadata_patch_for_updates(values_by_field),
    )
