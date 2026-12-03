"""
Chat alerts: the alerts that a chat turn can show.

This module finds the signals in the recent chat, gets the climate of the
user, and returns each new alert as a stream event. It does not depend on a
chat system. The caller gives it the messages, including the new user message.

Alerts are optional. A failure here prints a log line and stops the alerts.
It never stops the reply.
"""

from typing import AsyncGenerator, Dict, List

from app.services.alerts.alert_service import process_alerts
from app.services.db_service import get_db
from app.services.environmental_factors.weather_service import get_city_environmental_data
from app.services.session_signal.session_signal_service import process_session_signals


async def stream_chat_alerts(
    user_id: str,
    session_id: str,
    messages: List[Dict[str, str]],
) -> AsyncGenerator[Dict, None]:
    try:
        snapshot = await process_session_signals(user_id, session_id, messages)
    except Exception as e:
        print(f"[orchestrator] session signal detection failed: {e}")
        return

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
