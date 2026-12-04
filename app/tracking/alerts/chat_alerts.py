"""
Chat alerts: the alerts that a chat turn can show.

This module gets the climate of the user, and returns each new alert as a
stream event. It does not depend on a chat system. The caller gives it the
signal snapshot of the turn: the chat harness has it after the signal step
(docs/REBUILD_PLAN.md, section 4.5, "Run the alerts after the signals are known").

Alerts are optional. A failure here prints a log line and stops the alerts.
It never stops the reply.
"""

from typing import AsyncGenerator, Dict

from app.tracking.alerts.alert_service import process_alerts
from app.core.database import get_db
from app.core.environment import get_city_environmental_data


async def stream_chat_alerts(
    user_id: str,
    snapshot: Dict,
) -> AsyncGenerator[Dict, None]:
    env_kwargs: Dict = {}
    try:
        metadata = get_db().get_user_metadata(user_id) or {}
        location = metadata.get("location")
        if location:
            env_kwargs["country"] = location
            weather = await get_city_environmental_data(location, attribute="all")
            if weather:
                env_kwargs["temp_c"] = weather.get("peak_heat")
                env_kwargs["humidity"] = weather.get("peak_humidity")
    except Exception as e:
        print(f"[orchestrator] env context fetch failed: {e}")

    try:
        alerts = process_alerts(user_id, snapshot, **env_kwargs)
    except Exception as e:
        print(f"[orchestrator] alert processing failed: {e}")
        return

    for alert in alerts:
        yield {
            "type": "alert",
            "alert_type": alert.alert_type,
            "scenario": alert.scenario or alert.alert_type,
            "source_type": alert.source_type,
            "message": alert.message,
        }
