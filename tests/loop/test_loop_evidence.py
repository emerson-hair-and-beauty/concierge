"""The evidence that the loop gives to Mrs Eve's guards, across chats.

app/chat/turn/loop.py: guard_signals() and recent_advice(). "Recently" lasts
RECENT_DAYS days (decision D9).
"""
import unittest
from datetime import datetime, timedelta, timezone

from app.chat.models import SessionSignal, SituationRecord
from app.chat.tools.build_strategy.guards import RECENT_DAYS
from app.chat.turn.loop import guard_signals, recent_advice

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


def _label(field: str, value: bool, days_ago=None) -> SituationRecord:
    return SituationRecord(
        customer_id="guest-1", category="observation", field=field, value=value, content="", quote="words",
        source="detect_signals", created_at=None if days_ago is None else NOW - timedelta(days=days_ago),
    )


def _advice(state: str, days_ago: int) -> SituationRecord:
    return SituationRecord(customer_id="guest-1", category="advice", field="decision_state",
                           value={"decision_state": state, "product_ids": []}, content="", source="harness",
                           created_at=NOW - timedelta(days=days_ago))


class GuardSignalTests(unittest.TestCase):
    def test_a_wash_in_an_earlier_chat_counts_while_it_is_recent(self):
        recent = guard_signals(SessionSignal(), SessionSignal(), [_label("clarified_recently", True, 10)], NOW)
        old = guard_signals(SessionSignal(), SessionSignal(), [_label("clarified_recently", True, RECENT_DAYS + 1)], NOW)
        self.assertTrue(recent.clarified_recently)
        self.assertFalse(old.clarified_recently)

    def test_a_symptom_from_an_earlier_chat_does_not_count(self):
        # Only the washes cross chats. A symptom must show in this chat.
        signals = guard_signals(SessionSignal(), SessionSignal(), [_label("breakage_active", True, 2)], NOW)
        self.assertFalse(signals.breakage_active)

    def test_a_correction_turns_a_label_off(self):
        session = SessionSignal(clarified_recently=True)
        signals = guard_signals(session, SessionSignal(), [_label("clarified_recently", False)], NOW)
        self.assertFalse(signals.clarified_recently)

    def test_the_guest_can_say_it_again_after_a_correction(self):
        session = SessionSignal(coated_feel=True)
        signals = guard_signals(session, SessionSignal(coated_feel=True), [_label("coated_feel", False, 3)], NOW)
        self.assertTrue(signals.coated_feel)


class RecentAdviceTests(unittest.TestCase):
    def test_only_the_advice_of_the_last_days_counts(self):
        advice = [_advice("reset_first", 5), _advice("repair_first", RECENT_DAYS + 5)]
        self.assertEqual(recent_advice(advice, NOW), {"reset_first"})
