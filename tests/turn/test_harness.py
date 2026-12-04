"""The harness opens a turn: it adds the guest's message to the chat and saves it.

app/chat/turn/harness.py, open_turn(). The database is replaced by a fake, so
nothing is saved.
"""
import asyncio
import unittest
from unittest.mock import patch

from app.chat.turn import harness


class FakeDatabase:
    def __init__(self, rows):
        self.rows = rows
        self.saved = []

    def get_chat_history(self, session_id, limit=10):
        return list(self.rows)

    def append_chat_message(self, session_id, role, content, user_id=None):
        self.saved.append((role, content))


def _open_turn(session_id: str, rows: list, message: str):
    db = FakeDatabase(rows)
    with patch.object(harness, "get_db", lambda: db):
        messages = asyncio.run(harness.open_turn("u1", session_id, message))
    return messages, db


class OpenTurnTests(unittest.TestCase):
    def test_the_first_message_of_a_new_chat_is_sent_once(self):
        # Until 4 December 2026, the first message of every new chat reached the models twice.
        messages, db = _open_turn("harness-new-chat", [], "My hair feels coated.")
        self.assertEqual(messages, [{"role": "user", "content": "My hair feels coated."}])
        self.assertEqual(db.saved, [("user", "My hair feels coated.")])

    def test_after_a_restart_the_saved_messages_come_first(self):
        # A cold process reads the chat back from chat_messages. The new message
        # must follow the saved ones once, not twice.
        rows = [{"role": "user", "message": "Hi"}, {"role": "assistant", "message": "Hello! How is your hair?"}]
        messages, _ = _open_turn("harness-after-restart", rows, "It feels dry.")
        self.assertEqual(messages, [
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello! How is your hair?"},
            {"role": "user", "content": "It feels dry."},
        ])
