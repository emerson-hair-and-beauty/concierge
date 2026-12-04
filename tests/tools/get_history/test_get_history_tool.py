"""get_history returns the memory of the guest, read through app/chat/situation/read.py.

The reads are replaced by fakes, so no database is called.
"""
import asyncio
import unittest
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, SituationRecord, TurnContext
from app.chat.situation import read
from app.chat.tools.get_history import tool
from app.chat.tools.get_history.profile import build_profile, unknown_profile_fields

CTX = TurnContext(
    user_id="guest-1",
    session_id="s1",
    messages=[{"role": "user", "content": "My curls drop by noon."}],
    profile=ProfileState(texture_type="3B", texture_label="Unspecified", porosity="medium", density="medium"),
    env=EnvironmentalContext(),
    unknown_profile_fields={"porosity"},
)
RECORD = SituationRecord(customer_id="guest-1", category="observation", field="hold_loss", value=True,
                         content="The signal detector set hold_loss to true.", quote="drop by noon",
                         source="detect_signals")


def _run(signals=(), states=(), records=()):
    with patch.object(read, "get_logged_signals", return_value=list(signals)) as read_signals, \
         patch.object(read, "get_session_decision_states", return_value=set(states)) as read_states, \
         patch.object(read, "get_active_records", return_value=list(records)) as read_records:
        out = asyncio.run(tool.run(tool.Input(), CTX))
    return out, (read_signals, read_states, read_records)


class GetHistoryToolTests(unittest.TestCase):
    def test_returns_the_earlier_signals_and_states(self):
        out, _ = _run(signals=["hold_loss"], states={"reset_first", "climate_control_first"})
        self.assertEqual(out.prior_signals, ["hold_loss"])
        self.assertEqual(out.prior_decision_states, ["climate_control_first", "reset_first"])

    def test_reads_this_chat_and_this_guest(self):
        _, (read_signals, read_states, read_records) = _run()
        read_signals.assert_called_once_with("s1")
        read_states.assert_called_once_with("s1")
        read_records.assert_called_once_with("guest-1")

    def test_returns_the_situation_and_its_text(self):
        out, _ = _run(records=[RECORD])
        self.assertEqual(out.situation, [RECORD])
        self.assertIn('the guest: "drop by noon"', out.situation_text)
        self.assertIn("- porosity: unknown", out.situation_text)


class UnknownProfileFieldsTests(unittest.TestCase):
    def test_a_field_the_guest_never_gave_is_unknown(self):
        metadata = {"texture": "Type 3C", "density": "High density"}
        self.assertEqual(unknown_profile_fields(metadata), {"porosity"})
        # The profile still holds a default, so the engine has a value.
        self.assertEqual(build_profile(metadata).porosity, "medium")

    def test_an_empty_profile_is_all_unknown(self):
        self.assertEqual(unknown_profile_fields({}), {"texture_type", "porosity", "density"})
