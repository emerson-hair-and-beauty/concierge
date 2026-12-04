"""
Hair event routes: save a diagnostic event, and read the events and vitals of a user.

These routes came from the old chat file (app/api/chat.py). The web addresses
did not change: /api/event, /api/vitals/{user_id}, /api/events/{user_id}, and
/api/session/{session_id}.
"""

from fastapi import APIRouter, HTTPException, status

from app.tracking.hair_events.errors import ChatDatabaseError, ChatValidationError
from app.tracking.hair_events.models import SaveEventRequest
from app.tracking.hair_events.models import HairEvent, VitalsPayload
from app.core.database import get_db
from app.tracking.hair_events.librarian import get_librarian
from app.core.error_logger import log_error

router = APIRouter(tags=["events"])


@router.post("/event", response_model=HairEvent)
async def save_event_endpoint(request: SaveEventRequest):
    """
    POST /api/event

    Saves a completed diagnostic event after the user provides slider input.

    Args:
        request: SaveEventRequest with user_id, session_id, vital value, and summary

    Returns:
        The saved HairEvent with generated ID
    """
    try:
        if not request.target_vital or request.vital_value is None:
            raise ChatValidationError("Missing target_vital or vital_value")

        db = get_db()
        librarian = get_librarian()

        # Categorize the event using Librarian
        try:
            primary_label = librarian.categorize_vital(request.target_vital)
        except Exception as e:
            log_error(e, context="categorize_vital")
            primary_label = request.target_vital.upper() # Fallback

        # Build the vitals payload based on which vital was diagnosed
        vitals = VitalsPayload()
        v_attr = request.target_vital.lower()
        if hasattr(vitals, v_attr):
            setattr(vitals, v_attr, request.vital_value)
        else:
            raise ChatValidationError(f"Invalid target_vital: {request.target_vital}")

        # Create the HairEvent with category
        event = HairEvent(
            user_id=request.user_id,
            session_id=request.session_id,
            wash_day_number=request.wash_day_number,
            day_in_cycle=request.day_in_cycle,
            vitals_payload=vitals,
            conversation_summary=request.conversation_summary,
            keywords=request.keywords,
            primary_label=primary_label
        )

        # Save to database
        try:
            saved_event = db.save_hair_event(event)
        except Exception as e:
            log_error(e, context="save_hair_event")
            raise ChatDatabaseError(f"Failed to save event: {str(e)}")

        # Clean up the saved chat session
        try:
            db.delete_chat_session(request.session_id)
        except Exception as e:
            log_error(e, context="delete_chat_session")

        return saved_event

    except ChatValidationError as ce:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ce.message)
    except ChatDatabaseError as ce:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=ce.message)
    except Exception as e:
        log_error(e, context="save_event_endpoint")
        raise HTTPException(status_code=500, detail=f"Failed to save event: {str(e)}")


@router.get("/vitals/{user_id}")
async def get_vitals_summary_endpoint(user_id: str):
    """
    GET /api/vitals/{user_id}

    Retrieve a summary of latest, average, and historical trends for all core vitals.

    Args:
        user_id: The user identifier

    Returns:
        Dict mapping each category to its latest, average, and history data.
    """
    try:
        librarian = get_librarian()
        summary = librarian.get_vitals_summary(user_id)
        return summary
    except Exception as e:
        log_error(e, context="get_vitals_summary_endpoint")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve vitals summary: {str(e)}"
        )


@router.get("/events/{user_id}")
async def get_user_events(user_id: str):
    """
    GET /api/events/{user_id}

    Retrieve all diagnostic events for a specific user.

    Args:
        user_id: The user identifier

    Returns:
        List of HairEvents for this user
    """
    try:
        db = get_db()
        events = db.get_events_by_user(user_id)
        return {"user_id": user_id, "events": events, "count": len(events)}
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve events: {str(e)}"
        )


@router.delete("/session/{session_id}")
async def clear_session(session_id: str):
    """
    DELETE /api/session/{session_id}

    Clear the saved history of a chat session (useful for testing/debugging).
    """
    try:
        db = get_db()
        db.clear_session(session_id)
        return {"message": f"Session {session_id} cleared successfully"}
    except Exception as e:
        log_error(e, context="clear_session_endpoint")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to clear session: {str(e)}"
        )
