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
    
    def __init__(self, key_name: str):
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
    """The Supabase client with the secret key (SUPABASE_SECRET_KEY), for the current thread.

    Only this server reads and writes the tables. The secret key ignores row
    level security, so the tables can refuse every other key
    (scripts/sql/lock_public_tables.sql). Never send this key to a browser.

    Until 29 December 2026 most tables used the publishable key. That worked
    only because they were open to everyone who has that key.
    """
    return _client("instance", "SUPABASE_SECRET_KEY")


def get_secret_supabase() -> Client:
    """The same client as get_supabase(). The name marks the reads of the guests' own words."""
    return get_supabase()
