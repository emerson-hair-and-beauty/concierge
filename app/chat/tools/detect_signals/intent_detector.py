from typing import List, Dict

from app.chat.models import SessionIntent
from app.core.behaviour.prompts.detectors import INTENT_PROMPT
from app.core.llm import generate_json


async def detect_intent(messages: List[Dict[str, str]]) -> Dict:
    conversation = "\n".join(
        f"{m.get('role', 'user').upper()}: {m.get('content') or m.get('message', '')}"
        for m in messages
    )
    print(f"[IntentDetector] Conversation sent:\n{conversation}\n")

    try:
        result = await generate_json(INTENT_PROMPT.format(conversation=conversation))
        print(f"[IntentDetector] Raw response: {result}")
        return {
            "journey_state":    result.get("journey_state", "discovering"),
            "intent_clarity":   result.get("intent_clarity", "low"),
            "confidence_level": result.get("confidence_level", "unsure"),
            "friction_score":   result.get("friction_score", "low"),
            "emotional_state":  result.get("emotional_state", "neutral"),
            "reasoning":        result.get("reasoning", ""),
        }

    except Exception as e:
        print(f"[IntentDetector] Error: {e}")
        return {
            "journey_state":    "discovering",
            "intent_clarity":   "low",
            "confidence_level": "unsure",
            "friction_score":   "low",
            "emotional_state":  "neutral",
            "reasoning":        "",
        }


async def process_session_intent(
    messages: List[Dict[str, str]],
    window_size: int = 10,
) -> SessionIntent:
    window = messages[-window_size:]
    result = await detect_intent(window)
    return SessionIntent(
        journey_state=result["journey_state"],
        intent_clarity=result["intent_clarity"],
        confidence_level=result["confidence_level"],
        friction_score=result["friction_score"],
        emotional_state=result["emotional_state"],
    )
