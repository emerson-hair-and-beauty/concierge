"""The limit on routine emails for each address and each user.

The quiz and the endpoint need no login, so without a limit a stranger can use
them to fill an inbox. The counts stay in memory, because the app runs as one
process. A restart clears them.
"""
from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional

from app.core.behaviour.limits import ROUTINE_EMAIL_MAX_SENDS, ROUTINE_EMAIL_WINDOW_HOURS

_send_times: Dict[str, List[float]] = {}
_lock = threading.Lock()


def claim_send(email: str, user_id: Optional[str]) -> bool:
    """Count one send for the address and the user. Return False, and count nothing, at the limit."""
    keys = [f"email:{email}"]
    if user_id:
        keys.append(f"user:{user_id}")

    now = time.monotonic()
    with _lock:
        _drop_old_sends(now - ROUTINE_EMAIL_WINDOW_HOURS * 3600)
        if any(len(_send_times.get(key, [])) >= ROUTINE_EMAIL_MAX_SENDS for key in keys):
            return False
        for key in keys:
            _send_times.setdefault(key, []).append(now)
        return True


def clear() -> None:
    """Forget all the counts."""
    with _lock:
        _send_times.clear()


def _drop_old_sends(oldest_allowed: float) -> None:
    for key in list(_send_times):
        recent = [sent for sent in _send_times[key] if sent > oldest_allowed]
        if recent:
            _send_times[key] = recent
        else:
            del _send_times[key]
