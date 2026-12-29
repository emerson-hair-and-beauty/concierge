"""
Chat alerts: the alerts that a chat turn can show.

This module reads where the user lives, and returns each new alert as a
stream event. It does not depend on a chat system. The caller gives it the
signal snapshot of the turn: the chat harness has it after the signal step
(docs/REBUILD_PLAN.md, section 4.5, "Run the alerts after the signals are known").

The chat does not look up the weather, so the weather alerts never come from
a chat turn. The humidity rule ("high" at a peak of 70% or more) is true on
most days in Dubai, and the lookup kept the reply open after the last word.
Mrs Eve decides if the weather comes back, and with which rule.

Alerts are optional. A failure here prints a log line and stops the alerts.
It never stops the reply.
"""

import asyncio
from typing import AsyncGenerator, Dict, Optional

from app.tracking.alerts.alert_service import process_alerts
from app.core.database import get_db
from app.core.environment import has_water_filter


async def stream_chat_alerts(
    user_id: str,
    snapshot: Dict,
    metadata: Optional[Dict] = None,
) -> AsyncGenerator[Dict, None]:
    env_kwargs: Dict = {}
    try:
        if metadata is None:
            metadata = await asyncio.to_thread(get_db().get_user_metadata, user_id) or {}
        location = metadata.get("location")
        if location:
            # The hard water alert reads the country from the saved location,
            # and stays quiet for a guest with a water filter. Before
            # 18 December 2026 the filter answer did not come here, so a guest
            # with a filter got the alert.
            env_kwargs["country"] = location
            env_kwargs["has_filtration"] = has_water_filter(metadata.get("has_filtration"))
    except Exception as e:
        print(f"[ChatAlerts] location fetch failed: {e}")

    try:
        alerts = await asyncio.to_thread(process_alerts, user_id, snapshot, **env_kwargs)
    except Exception as e:
        print(f"[ChatAlerts] alert processing failed: {e}")
        return

    for alert in alerts:
        yield {
            "type": "alert",
            "alert_type": alert.alert_type,
            "scenario": alert.scenario or alert.alert_type,
            "source_type": alert.source_type,
            "message": alert.message,
        }
