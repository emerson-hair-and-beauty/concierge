"""
Database Service for Empath Diagnostic Engine
Provides Supabase-backed storage for chat sessions and hair events
"""

from typing import List, Dict, Optional
from app.tracking.hair_events.models import HairEvent
from app.core.supabase import get_supabase

class DatabaseService:
    """
    Supabase-backed database service for persistent storage.
    Replaces in-memory storage with production-ready Supabase tables.
    """
    
    def __init__(self):
        get_supabase()
        print("[DB] DatabaseService initialized with Supabase backend")

    @property
    def supabase(self):
        # Look up the client on each use, so a call from a worker thread gets
        # that thread's own client (see get_supabase).
        return get_supabase()
    
    def get_chat_history(self, session_id: str, limit: int = 10) -> List[Dict[str, str]]:
        """
        Retrieve the last N messages from a chat session.
        
        Args:
            session_id: Unique session identifier
            limit: Maximum number of messages to return (default: 10)
            
        Returns:
            List of message dicts with 'role', 'message' and 'at' keys, oldest first.
            'at' is the time of the message, so the chat can show a break.
        """
        try:
            # The newest N messages. Until 29 December 2026 the order was
            # oldest first, so a chat of more than N messages reloaded its
            # oldest N after a restart, and lost the newest.
            response = self.supabase.table("chat_messages") \
                .select("role, content, created_at") \
                .eq("session_id", session_id) \
                .order("created_at", desc=True) \
                .limit(limit) \
                .execute()

            messages = [
                {"role": row["role"], "message": row["content"], "at": row.get("created_at")}
                for row in reversed(response.data or [])
            ]
            
            print(f"[DB] Retrieved {len(messages)} messages for session {session_id}")
            return messages
            
        except Exception as e:
            print(f"[DB ERROR] Failed to retrieve chat history: {str(e)}")
            return []
    
    def get_latest_chat(self, user_id: str, limit: int) -> List[Dict]:
        """The newest messages of the user's latest chat, oldest first. Empty when they had no chat."""
        try:
            response = self.supabase.table("chat_messages") \
                .select("session_id") \
                .eq("user_id", user_id) \
                .order("created_at", desc=True) \
                .limit(1) \
                .execute()
        except Exception as e:
            print(f"[DB ERROR] Failed to find the latest chat of user {user_id}: {str(e)}")
            return []
        if not response.data:
            return []
        return self.get_chat_history(response.data[0]["session_id"], limit)

    def append_chat_message(self, session_id: str, role: str, message: str, user_id: str = None) -> None:
        """
        Add a message to the chat history.
        
        Args:
            session_id: Unique session identifier
            role: Either "user" or "assistant"
            message: The message content
            user_id: Firebase user ID (optional for backward compatibility)
        """
        try:
            insert_data = {
                "session_id": session_id,
                "role": role,
                "content": message
            }
            
            # Add user_id if provided
            if user_id:
                insert_data["user_id"] = user_id
            
            self.supabase.table("chat_messages").insert(insert_data).execute()
            
            print(f"[DB] Saved {role} message to session {session_id}" + (f" for user {user_id}" if user_id else ""))
            
        except Exception as e:
            print(f"[DB ERROR] Failed to save message: {str(e)}")
            raise e
    
    def save_hair_event(self, event: HairEvent) -> HairEvent:
        """
        Persist a HairEvent to storage.
        
        Args:
            event: The HairEvent to save
            
        Returns:
            The saved event (with generated ID if not provided)
        """
        try:
            # Convert VitalsPayload to dict for JSONB storage
            vitals_dict = event.vitals_payload.model_dump()
            
            # Determine primary_label from vitals_payload
            primary_label = None
            for vital_name, vital_value in vitals_dict.items():
                if vital_value is not None:
                    primary_label = vital_name.upper()
                    break
            
            # Prepare metadata
            metadata = {
                "wash_day_number": event.wash_day_number,
                "day_in_cycle": event.day_in_cycle,
                "keywords": event.keywords,
                "session_id": event.session_id
            }
            
            # Insert into hair_events table
            response = self.supabase.table("hair_events").insert({
                "user_id": event.user_id,
                "primary_label": primary_label,
                "summary": event.conversation_summary,
                "vital_score": next((v for v in vitals_dict.values() if v is not None), None),
                "metadata": metadata
            }).execute()
            
            print(f"[DB] Saved HairEvent for user {event.user_id} with label {primary_label}")
            return event
            
        except Exception as e:
            print(f"[DB ERROR] Failed to save hair event: {str(e)}")
            raise e
    
    def delete_chat_session(self, session_id: str) -> None:
        """
        Delete all chat messages for a given session.
        Called after event is saved to clean up temporary chat history.
        
        Args:
            session_id: Session identifier to delete
        """
        try:
            response = self.supabase.table("chat_messages") \
                .delete() \
                .eq("session_id", session_id) \
                .execute()
            
            deleted_count = len(response.data) if response.data else 0
            print(f"[DB] Deleted {deleted_count} chat messages for session {session_id}")
            
        except Exception as e:
            print(f"[DB ERROR] Failed to delete chat session: {str(e)}")
            # Don't raise - this is a cleanup operation, not critical
    
    def get_events_by_user(self, user_id: str) -> List[HairEvent]:
        """
        Retrieve all events for a specific user.
        
        Args:
            user_id: The user identifier
            
        Returns:
            List of HairEvents for this user
        """
        try:
            response = self.supabase.table("hair_events") \
                .select("*") \
                .eq("user_id", user_id) \
                .order("created_at", desc=True) \
                .execute()
            
            # Convert Supabase rows back to HairEvent objects
            events = []
            for row in response.data:
                # Reconstruct VitalsPayload from vital_score and primary_label
                from app.tracking.hair_events.models import VitalsPayload
                vitals = VitalsPayload()
                if row["primary_label"] and row["vital_score"]:
                    setattr(vitals, row["primary_label"].lower(), row["vital_score"])
                
                # Extract metadata fields
                metadata = row.get("metadata", {})
                
                event = HairEvent(
                    id=str(row["id"]),
                    user_id=row["user_id"],
                    session_id=metadata.get("session_id", ""),
                    wash_day_number=metadata.get("wash_day_number"),
                    day_in_cycle=metadata.get("day_in_cycle"),
                    vitals_payload=vitals,
                    conversation_summary=row["summary"] or "",
                    keywords=metadata.get("keywords", []),
                    created_at=row["created_at"]
                )
                events.append(event)
            
            print(f"[DB] Retrieved {len(events)} events for user {user_id}")
            return events
            
        except Exception as e:
            print(f"[DB ERROR] Failed to retrieve events: {str(e)}")
            return []
    
    def get_event_by_id(self, event_id: str) -> Optional[HairEvent]:
        """
        Retrieve a specific event by ID.
        
        Args:
            event_id: The event UUID
            
        Returns:
            The HairEvent if found, None otherwise
        """
        try:
            response = self.supabase.table("hair_events") \
                .select("*") \
                .eq("id", event_id) \
                .single() \
                .execute()
            
            if not response.data:
                return None
            
            row = response.data
            from app.tracking.hair_events.models import VitalsPayload
            vitals = VitalsPayload()
            if row["primary_label"] and row["vital_score"]:
                setattr(vitals, row["primary_label"].lower(), row["vital_score"])
            
            metadata = row.get("metadata", {})
            
            event = HairEvent(
                id=str(row["id"]),
                user_id=row["user_id"],
                session_id=metadata.get("session_id", ""),
                wash_day_number=metadata.get("wash_day_number"),
                day_in_cycle=metadata.get("day_in_cycle"),
                vitals_payload=vitals,
                conversation_summary=row["summary"] or "",
                keywords=metadata.get("keywords", []),
                created_at=row["created_at"]
            )
            
            return event
            
        except Exception as e:
            print(f"[DB ERROR] Failed to retrieve event: {str(e)}")
            return None
    
    def clear_session(self, session_id: str) -> None:
        """
        Clear all messages from a session (useful for testing).
        
        Args:
            session_id: The session to clear
        """
        try:
            self.supabase.table("chat_messages") \
                .delete() \
                .eq("session_id", session_id) \
                .execute()
            
            print(f"[DB] Cleared session: {session_id}")
            

        except Exception as e:
            print(f"[DB ERROR] Failed to clear session: {str(e)}")

    def save_routine(self, user_id: str, routine_data: Dict) -> Dict:
        """
        Save a generated routine for a user.
        
        Args:
            user_id: The user identifier
            routine_data: Complete routine JSON object
            
        Returns:
            The saved routine record
        """
        try:
            # Note: Column is named 'routine_json' in Supabase
            response = self.supabase.table("user_routines").insert({
                "user_id": user_id,
                "routine_json": routine_data
            }).execute()
            
            print(f"[DB] Saved routine for user {user_id}")
            return response.data[0] if response.data else {}
            
        except Exception as e:
            print(f"[DB ERROR] Failed to save routine: {str(e)}")
            raise e
            
    def get_active_routine(self, user_id: str) -> Optional[Dict]:
        """
        Get the most recent routine for a user.
        
        Args:
            user_id: The user identifier
            
        Returns:
            The routine data dict or None
        """
        try:
            # Note: Column is named 'routine_json' in Supabase
            response = self.supabase.table("user_routines") \
                .select("routine_json, created_at") \
                .eq("user_id", user_id) \
                .order("created_at", desc=True) \
                .limit(1) \
                .execute()
            
            if response.data:
                # Return just the data part
                return response.data[0]["routine_json"]
            return None
            
        except Exception as e:
            print(f"[DB ERROR] Failed to retrieve routine: {str(e)}")
            return None

    def get_all_users(self) -> List[Dict]:
        """
        Retrieve all users from metadata table, presumably to run cron jobs over them.
        Returns: List of user dictionaries.
        """
        try:
            response = self.supabase.table("user_metadata").select("*").execute()
            print(f"[DB] Retrieved {len(response.data) if response.data else 0} users from metadata")
            return response.data or []
        except Exception as e:
            print(f"[DB ERROR] Failed to retrieve users: {str(e)}")
            return []

    def get_user_metadata(self, user_id: str) -> Optional[Dict]:
        """Fetch a single user's metadata row (location, goals, etc.)."""
        try:
            response = (
                self.supabase.table("user_metadata")
                .select("*")
                .eq("user_id", user_id)
                .limit(1)
                .execute()
            )
            rows = response.data or []
            return rows[0] if rows else None
        except Exception as e:
            print(f"[DB ERROR] Failed to fetch user metadata: {str(e)}")
            return None
            
    def log_wash_event(self, user_id: str) -> bool:
        """
        Log an explicit wash event directly to the wash_logs table.
        """
        try:
            self.supabase.table("wash_logs").insert({"user_id": user_id}).execute()
            print(f"[DB] Logged wash event for user {user_id}")
            return True
        except Exception as e:
            print(f"[DB ERROR] Failed to log wash event: {str(e)}")
            return False

    def get_latest_wash_events(self, user_id: str, limit: int = 10) -> List[Dict]:
        """
        Fetch explicit wash log records for a given user.
        """
        try:
            response = self.supabase.table("wash_logs").select("*").eq("user_id", user_id).order("created_at", desc=True).limit(limit).execute()
            return response.data or []
        except Exception as e:
            print(f"[DB ERROR] Failed to fetch wash logs: {str(e)}")
            return []

    def update_user_location(self, user_id: str, location: str) -> bool:
        """
        Update a user's geolocation string explicitly in user_metadata.
        """
        try:
            # upsert since location is prime metadata
            self.supabase.table("user_metadata").upsert({
                "user_id": user_id,
                "location": location
            }).execute()
            print(f"[DB] Updated location for user {user_id}: {location}")
            return True
        except Exception as e:
            print(f"[DB ERROR] Failed to update user location: {str(e)}")
            return False

    def get_pending_alerts(self, user_id: str, limit: int = 3) -> List[Dict]:
        """
        Fetch unread alerts for the user, ordered by most recent.
        Reads from the unified alert_log table; legacy contract preserved.
        """
        from app.tracking.alerts.alert_state import get_unread_alerts
        return get_unread_alerts(user_id, limit=limit)

    def mark_alert_read(self, alert_id: str) -> bool:
        """Mark a specific alert as read in alert_log."""
        from app.tracking.alerts.alert_state import mark_read
        return mark_read(alert_id)


    def save_user_profile(self, user_id: str, profile_data: Dict) -> bool:
        """
        Save or update a user's profile metadata collected during onboarding.
        
        Args:
            user_id: The user identifier
            profile_data: Dictionary containing profile fields (first_name, location, goals, etc.)
        """
        try:
            # Ensure user_id is in the payload for the upsert
            payload = {"user_id": user_id, **profile_data}
            
            # Upsert into user_metadata table (creates new or updates existing)
            self.supabase.table("user_metadata").upsert(payload).execute()
            print(f"[DB] Saved user profile for {user_id}")
            return True
        except Exception as e:
            print(f"[DB ERROR] Failed to save user profile: {str(e)}")
            return False

    def get_pending_recommendations(self, user_id: str) -> List[Dict]:
        """
        Fetch pending (not yet accepted/dismissed) recommendations for a user.

        Args:
            user_id: The user identifier

        Returns:
            List of pending recommendation dicts
        """
        try:
            response = self.supabase.table("routine_recommendations") \
                .select("*") \
                .eq("user_id", user_id) \
                .eq("status", "pending") \
                .order("created_at", desc=True) \
                .execute()

            print(f"[DB] Retrieved {len(response.data or [])} pending recommendations for {user_id}")
            return response.data or []

        except Exception as e:
            print(f"[DB ERROR] Failed to fetch recommendations: {str(e)}")
            return []

    def save_recommendation(self, user_id: str, recommendation: Dict) -> bool:
        """
        Save a recommendation to the database.

        Args:
            user_id: The user identifier
            recommendation: Recommendation dict

        Returns:
            True if successful, False otherwise
        """
        try:
            self.supabase.table("routine_recommendations").insert({
                "user_id": user_id,
                "title": recommendation.get("title"),
                "message": recommendation.get("message"),
                "reasoning": recommendation.get("reasoning"),
                "routine_step_ref": recommendation.get("routine_step_ref"),
                "recommendation_type": recommendation.get("recommendation_type"),
                "status": "pending",
                "created_at": recommendation.get("created_at")
            }).execute()

            print(f"[DB] Saved recommendation for {user_id}")
            return True

        except Exception as e:
            print(f"[DB ERROR] Failed to save recommendation: {str(e)}")
            return False

    def update_recommendation_status(self, recommendation_id: str, status: str) -> bool:
        """
        Update a recommendation's status (accepted/dismissed).

        Args:
            recommendation_id: The recommendation UUID
            status: 'accepted' or 'dismissed'

        Returns:
            True if successful, False otherwise
        """
        try:
            from datetime import datetime, timezone
            self.supabase.table("routine_recommendations").update({
                "status": status,
                "decided_at": datetime.now(timezone.utc).isoformat()
            }).eq("id", recommendation_id).execute()

            print(f"[DB] Updated recommendation {recommendation_id} to {status}")
            return True

        except Exception as e:
            print(f"[DB ERROR] Failed to update recommendation: {str(e)}")
            return False

    def delete_push_subscription(self, user_id: str) -> bool:
        """
        Delete all push subscriptions for a user.

        Args:
            user_id: The user identifier

        Returns:
            True if successful, False otherwise
        """
        try:
            self.supabase.table("push_subscriptions").delete() \
                .eq("user_id", user_id).execute()

            print(f"[DB] Deleted push subscriptions for {user_id}")
            return True

        except Exception as e:
            print(f"[DB ERROR] Failed to delete push subscriptions: {str(e)}")
            return False

# Global singleton instance
_db_instance: Optional[DatabaseService] = None

def get_db() -> DatabaseService:
    """
    Get the global database service instance.

    Returns:
        The DatabaseService singleton
    """
    global _db_instance
    if _db_instance is None:
        _db_instance = DatabaseService()
    return _db_instance
