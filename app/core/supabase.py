"""
Supabase Service - Centralized database client
Provides singleton access to Supabase client for the application
"""

import os
import threading
from typing import Optional
from supabase import create_client, Client
from dotenv import load_dotenv

from pathlib import Path

# Load environment variables from app/.env
env_path = Path(__file__).resolve().parent.parent / '.env'
load_dotenv(dotenv_path=env_path)

class SupabaseService:
    """
    Singleton service for Supabase database operations.
    Manages connection and provides client access.
    """
    
    def __init__(self, key_name: str = "SUPABASE_KEY"):
        supabase_url = os.getenv("SUPABASE_URL")
        supabase_key = os.getenv(key_name)

        if not supabase_url or not supabase_key:
            raise ValueError(
                "Missing Supabase credentials. "
                f"Please set SUPABASE_URL and {key_name} in .env file"
            )
        
        self.client: Client = create_client(supabase_url, supabase_key)
        print(f"[Supabase] Connected to {supabase_url}")
    
    def get_client(self) -> Client:
        """Get the Supabase client instance"""
        return self.client


# One client per thread. The chat path runs Supabase calls in worker threads
# (asyncio.to_thread). Threads that share one client break its HTTP/2
# connection under load ("non-blocking socket operation" errors).
_local = threading.local()

def _client(attribute: str, key_name: str) -> Client:
    instance: Optional[SupabaseService] = getattr(_local, attribute, None)
    if instance is None:
        instance = SupabaseService(key_name)
        setattr(_local, attribute, instance)
    return instance.get_client()


def get_supabase() -> Client:
    """The Supabase client with the publishable key (SUPABASE_KEY), for the current thread."""
    return _client("instance", "SUPABASE_KEY")


def get_secret_supabase() -> Client:
    """The Supabase client with the secret key (SUPABASE_SECRET_KEY), for the current thread.

    The secret key ignores row level security, so only server code uses it, and
    only for the tables that the publishable key must not reach. Today that is
    situation_records, which holds the guests' own words
    (scripts/sql/create_situation_records.sql), and the reads of the turn
    records (executions), which the publishable key can only add to.
    """
    return _client("secret_instance", "SUPABASE_SECRET_KEY")
