"""get_history returns the memory of earlier turns, read through app/chat/situation/read.py.

The reads are replaced by fakes, so no database is called.
"""
import asyncio
import unittest
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, TurnContext
from app.chat.situation import read
from app.chat.tools.get_history import tool

CTX = TurnContext(
    user_id="u1",
    session_id="s1",
    messages=[{"role": "user", "content": "My curls drop by noon."}],
    profile=ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium"),
    env=EnvironmentalContext(),
)


class GetHistoryToolTests(unittest.TestCase):
    def test_returns_the_earlier_signals_and_states(self):
        with patch.object(read, "get_logged_signals", return_value=["hold_loss"]), \
             patch.object(read, "get_session_decision_states", return_value={"reset_first", "climate_control_first"}):
            out = asyncio.run(tool.run(tool.Input(), CTX))
        self.assertEqual(out.prior_signals, ["hold_loss"])
        self.assertEqual(out.prior_decision_states, ["climate_control_first", "reset_first"])

    def test_reads_the_memory_of_this_chat(self):
        with patch.object(read, "get_logged_signals", return_value=[]) as signals, \
             patch.object(read, "get_session_decision_states", return_value=set()) as states:
            asyncio.run(tool.run(tool.Input(), CTX))
        signals.assert_called_once_with("s1")
        states.assert_called_once_with("s1")
