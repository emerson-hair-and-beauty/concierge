"""Tests for the turn record that the advisor chat saves after each reply.

The record exists so that a change to the chat can be compared with what the
chat did before: the decision, the products, the questions, and the speed. If
the recorder drops one of these, that comparison is blind to it.

Everything here runs offline.
"""

import unittest
from unittest.mock import patch

from app.chat.turn import turn_record
from app.chat.turn.turn_record import TurnRecorder


def _actions(record, action_type):
    return [a["output"] for a in record["actions"] if a["action_type"] == action_type]


class TurnRecorderTests(unittest.TestCase):
    def test_an_advice_turn_keeps_the_decision_products_and_timing(self):
        r = TurnRecorder("u1", "s1")
        r.note("detect_signals", {"signals": {"buildup_present": True}, "intent": {}})
        r.observe({"type": "status", "content": "Analysing your situation..."})
        r.note("build_strategy", {"decision_state": "reset_first"})
        r.observe({"type": "strategy", "content": {"decision_state": "reset_first"}})
        r.observe({"type": "delivery_plan", "content": {"product_exposure": "selective"}})
        r.note("search_products", [{"id": "p1", "name": "A"}, {"id": "p2", "name": "B"}])
        r.observe({"type": "content", "content": "Your curls "})
        r.observe({"type": "content", "content": "need a reset."})
        r.observe({"type": "token_usage", "model": "gpt-4.1", "usage": {"total_tokens": 10}})
        r.observe({"type": "products", "content": [{"id": "p1", "name": "A", "url": "x"}]})
        record = r.finish()

        self.assertEqual(record["status"], "completed")
        self.assertEqual(_actions(record, "build_strategy"), [{"decision_state": "reset_first"}],
                         "the strategy is recorded once, even though the stream also sends it")
        self.assertEqual(len(_actions(record, "search_products")[0]), 2,
                         "every searched product must be kept, not only the ones shown")
        self.assertEqual(_actions(record, "show_products")[0], [{"id": "p1", "name": "A"}])
        self.assertEqual(_actions(record, "compose_response")[0]["reply_chars"], 24)
        self.assertIsNotNone(record["first_content_ms"])
        self.assertGreaterEqual(record["total_ms"], record["first_content_ms"])

    def test_a_question_turn_is_marked_as_a_clarification(self):
        r = TurnRecorder("u1", "s1")
        r.observe({"type": "clarification", "content": {"question": "When did you last clarify?"}})
        record = r.finish()
        self.assertEqual(record["status"], "clarification")
        self.assertIsNone(record["first_content_ms"], "a question turn writes no reply text")
        self.assertEqual(_actions(record, "compose_response"), [])

    def test_the_record_carries_the_id_of_the_turn(self):
        """The situation records of the turn point to this id before the record is saved."""
        r = TurnRecorder("u1", "s1")
        self.assertEqual(r.finish()["id"], r.execution_id)
        self.assertNotEqual(r.execution_id, TurnRecorder("u1", "s1").execution_id)

    def test_an_error_turn_is_marked_as_an_error(self):
        r = TurnRecorder("u1", "s1")
        r.observe({"type": "error", "content": "boom"})
        self.assertEqual(r.finish()["status"], "error")

    def test_the_record_holds_no_message_text(self):
        """The text is already in chat_messages. A second copy is a second place
        to leak a guest's words from."""
        r = TurnRecorder("u1", "s1")
        r.observe({"type": "content", "content": "a private reply"})
        self.assertNotIn("a private reply", str(r.finish()))

    def test_a_failed_save_never_raises(self):
        """The reply has already gone out. Losing the record must not break the turn."""
        with patch.object(turn_record, "get_supabase", side_effect=ConnectionError("down")):
            turn_record.save_turn(TurnRecorder("u1", "s1").finish())


if __name__ == "__main__":
    unittest.main()


class LoopTraceTests(unittest.TestCase):
    def test_each_tool_call_of_the_loop_is_a_step_of_the_turn(self):
        recorder = TurnRecorder("u1", "s1", engine="loop")
        recorder.observe({"type": "trace", "content": {"tool": "build_strategy", "ms": 3, "status": "blocked"}})
        record = recorder.finish()
        self.assertEqual(record["engine"], "loop")
        self.assertEqual([(a["action_type"], a["output"]["status"]) for a in record["actions"]],
                         [("tool_call", "blocked")])
