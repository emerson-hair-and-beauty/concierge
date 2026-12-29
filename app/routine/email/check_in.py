"""The check-in email: what the guest raised in their latest chat, and how it is now.

A model writes the recap from the latest chat only. When it fails, is too slow,
or breaks a rule, a fixed text with no details takes its place, because a wrong
detail in an email is worse than none.
"""
from __future__ import annotations

import asyncio
import os
import traceback
from typing import Dict, List, Optional, Tuple

from app.core import voice_check
from app.core.behaviour.ai_models import CHECK_IN_MODEL
from app.core.behaviour.limits import CHECK_IN_CHAT_MESSAGES, CHECK_IN_MAX_WORDS, CHECK_IN_SECONDS
from app.core.behaviour.prompts.check_in import (
    CHECK_IN_FALLBACK_QUESTION,
    CHECK_IN_FALLBACK_RECAP,
    CHECK_IN_PROMPT,
)
from app.core.database import get_db
from app.core.llm import generate_json
from app.routine.email.models import CheckInEmailPayload


async def build_check_in(email: str, user_id: str) -> Optional[CheckInEmailPayload]:
    """The check-in for this guest, or None when they never had a chat."""
    db = get_db()
    messages, metadata = await asyncio.gather(
        asyncio.to_thread(db.get_latest_chat, user_id, CHECK_IN_CHAT_MESSAGES),
        asyncio.to_thread(db.get_user_metadata, user_id),
    )
    if not any(message["role"] == "user" for message in messages):
        return None

    recap, question = await _model_parts(messages) or (CHECK_IN_FALLBACK_RECAP, CHECK_IN_FALLBACK_QUESTION)
    return CheckInEmailPayload(
        email=email,
        user_id=user_id,
        first_name=(metadata or {}).get("first_name"),
        recap=recap,
        question=question,
        chat_url=os.getenv("CONCIERGE_CHAT_URL", "").strip(),
    )


async def _model_parts(messages: List[Dict]) -> Optional[Tuple[str, str]]:
    """The model's recap and question, or None when they cannot be used."""
    chat = "\n".join(
        f"{'Guest' if message['role'] == 'user' else 'Concierge'}: {message['message']}" for message in messages
    )
    try:
        answer = await asyncio.wait_for(
            generate_json(CHECK_IN_PROMPT.format(chat=chat), model=CHECK_IN_MODEL), CHECK_IN_SECONDS,
        )
    except asyncio.TimeoutError:
        print(f"[CheckIn] The model took more than {CHECK_IN_SECONDS} s. The fixed text takes its place.")
        return None
    except Exception:
        print(f"[CheckIn] The model failed. The fixed text takes its place:\n{traceback.format_exc(limit=3)}")
        return None

    recap = answer.get("recap") if isinstance(answer, dict) else None
    question = answer.get("question") if isinstance(answer, dict) else None
    if not all(isinstance(part, str) and part.strip() for part in (recap, question)):
        print("[CheckIn] The model left out a part. The fixed text takes its place.")
        return None

    text = f"{recap} {question}"
    violations = voice_check.check(text)
    if violations or len(text.split()) > CHECK_IN_MAX_WORDS:
        broken = [violation["category"] for violation in violations] or ["too long"]
        print(f"[CheckIn] The message broke rules: {broken}. The fixed text takes its place.")
        return None
    return recap.strip(), question.strip()
