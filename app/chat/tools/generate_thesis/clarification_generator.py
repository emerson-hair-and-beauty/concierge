from typing import List, Dict

from app.core.behaviour.prompts.fixed_plan import CLARIFICATION_PROMPT
from app.core.llm import generate_json
from app.chat.models import ClarificationOption, ClarificationRequest


async def generate_clarification(messages: List[Dict]) -> ClarificationRequest:
    last_user_msg = next(
        (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
        "",
    )

    try:
        data = await generate_json(CLARIFICATION_PROMPT.format(user_message=last_user_msg))
        print(f"[ClarificationGenerator] Raw response: {data}")

        options = [
            ClarificationOption(
                label=opt["label"],
                signal_hint=opt.get("signal_hint") or None,
            )
            for opt in data.get("options", [])
        ]
        return ClarificationRequest(question=data["question"], options=options)

    except Exception as e:
        print(f"[ClarificationGenerator] Error: {e}")
        return ClarificationRequest(
            question="Can you tell me a bit more about what's happening with your hair?",
            options=[
                ClarificationOption(label="Products sit on top — nothing absorbs",                signal_hint="absorption_blocked"),
                ClarificationOption(label="My curls lose shape or definition quickly",            signal_hint="hold_loss"),
                ClarificationOption(label="Hair is snapping or shedding more than usual",         signal_hint="breakage_active"),
                ClarificationOption(label="Scalp feels heavy, itchy, or products stopped working", signal_hint="buildup_present"),
                ClarificationOption(label="Not sure — it just feels off",                         signal_hint=None),
            ],
        )
