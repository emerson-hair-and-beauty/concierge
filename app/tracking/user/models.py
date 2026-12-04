"""Request bodies of the wash and location routes (route.py)."""

from pydantic import BaseModel


class WashEventRequest(BaseModel):
    """Input schema for POST /api/user/wash"""
    user_id: str

class LocationUpdateRequest(BaseModel):
    """Input schema for POST /api/user/location"""
    user_id: str
    location: str
