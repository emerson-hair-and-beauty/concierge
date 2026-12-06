"""The engine comparison (scripts/replay/compare_engines.py), with fake engines. No model is called."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.chat.models import EnvironmentalContext
from scripts.replay import compare_engines, turn_runner
from scripts.replay.turn_runner import MemoryStore
from tests.routing_cases import P3C

FIXTURE = {
    "name": "qa_drop", "source": "qa", "title": "Curls drop by noon", "history": [],
    "message": "my curls drop by noon", "profile": P3C, "env": EnvironmentalContext(),
    "expect_state": "hold_and_definition_first", "avoid_state": None, "good_turn": None, "follow_up": None,
}
FOCUS_GROUP = {
    "name": "fg_clarified", "source": "focus_group", "title": "The guest clarified last week", "history": [],
    "message": "it still feels coated", "profile": P3C, "env": EnvironmentalContext(),
    "expect_state": None, "avoid_state": "reset_first", "good_turn": "It does not tell the guest to clarify again.",
    "follow_up": "I clarified on Sunday",
}


def _line(kind, content):
    return json.dumps({"type": kind, "content": content}) + "\n"


async def fake_fixed(ctx, recorder=None):
    """Always advises hold_and_definition_first, with one product card."""
    recorder.note("build_strategy", {"decision_state": "hold_and_definition_first"})
    yield _line("delivery_plan", {"tone_profile": "expert_calm", "response_depth": "short"})
    yield _line("content", "Use a strong gel on wet hair.")
    yield _line("products", [{"id": "p-gel", "name": "Gel"}])


async def fake_loop(ctx, recorder=None):
    """Asks first. After the guest answers, a guard blocks one pick, and it advises a reset."""
    recorder.note("engine_pick", "hold_and_definition_first")
    if not any(m["role"] == "assistant" for m in ctx.messages) and ctx.messages[-1]["content"].startswith("it still"):
        yield _line("clarification", {"question": "Which wash did you use?", "options": []})
        return
    yield _line("trace", {"tool": "build_strategy", "ms": 1, "status": "blocked", "blocked_by": "No second wash."})
    recorder.note("build_strategy", {"decision_state": "reset_first"})
    yield _line("content", "Use a chelating wash once.")


def run_with_fakes(plan):
    with patch.dict(turn_runner.ENGINES, {"fixed": fake_fixed, "loop": fake_loop}):
        return asyncio.run(compare_engines.run_all(plan, None))


class RunChatTests(unittest.TestCase):
    def test_each_guest_message_is_one_turn_and_the_second_turn_reads_the_first_reply(self):
        seen = []

        async def watching_loop(ctx, recorder=None):
            seen.append([m["content"] for m in ctx.messages])
            async for line in fake_loop(ctx, recorder):
                yield line

        with patch.dict(turn_runner.ENGINES, {"loop": watching_loop}):
            chat = asyncio.run(compare_engines.run_chat(FOCUS_GROUP, "loop", 1))
        self.assertEqual([t["message"] for t in chat["turns"]], ["it still feels coated", "I clarified on Sunday"])
        self.assertEqual(seen[1], ["it still feels coated", "Which wash did you use?", "I clarified on Sunday"])
        self.assertEqual({t["record"]["engine"] for t in chat["turns"]}, {"loop"})

    def test_the_turn_runner_keeps_the_status_of_each_turn_for_the_question_count(self):
        store = MemoryStore()
        with patch.dict(turn_runner.ENGINES, {"loop": fake_loop}), store.in_place_of_supabase():
            asyncio.run(turn_runner.run_turn("g", "s", [{"role": "user", "content": "it still feels coated"}],
                                             P3C, EnvironmentalContext(), set(), engine="loop", store=store))
        self.assertEqual(store.turn_statuses["replay-s"], ["clarification"])

    def test_the_engines_take_turns(self):
        plan = compare_engines.chats_to_run([FIXTURE], runs=2)
        self.assertEqual([(engine, run) for _, engine, run in plan],
                         [("fixed", 1), ("loop", 1), ("fixed", 2), ("loop", 2)])


class MeasureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chats = run_with_fakes(compare_engines.chats_to_run([FIXTURE, FOCUS_GROUP], runs=2))
        cls.chats = chats
        cls.fixed = compare_engines.engine_summary([c for c in chats if c["engine"] == "fixed"])
        cls.loop = compare_engines.engine_summary([c for c in chats if c["engine"] == "loop"])

    def test_expert_fixtures_count_the_final_advice(self):
        self.assertEqual(self.fixed["fixtures"], {"right": 2, "wrong": 0, "asked": 0})
        self.assertEqual(self.loop["fixtures"], {"right": 0, "wrong": 2, "asked": 0})

    def test_a_focus_group_chat_that_advises_the_wrong_state_counts(self):
        self.assertEqual((self.loop["avoid_hits"], self.loop["avoid_chats"]), (2, 2))
        self.assertEqual(self.fixed["avoid_hits"], 0)

    def test_questions_guards_and_the_engine_pick(self):
        self.assertEqual(self.loop["first_turn_asked"], 2)
        self.assertEqual(self.loop["guards"], {"No second wash.": 4})
        self.assertEqual(self.loop["engine_pick_agrees"], (0, 4))
        self.assertEqual(self.fixed["products_per_advice"], 1)
        self.assertEqual(self.fixed["steady"], {"same": 2, "scenarios": 2})

    def test_the_criteria_fail_on_a_wrong_state(self):
        results = {c["criterion"][:2]: c["result"] for c in compare_engines.switch_criteria(self.fixed, self.loop)}
        self.assertEqual(results["1."], "not measured")
        self.assertEqual(results["2."], "fail")
        self.assertEqual(results["3."], "fail")
        self.assertEqual(results["5."], "needs a person")

    def test_the_report_has_the_criteria_and_the_focus_group_replies(self):
        with tempfile.TemporaryDirectory() as folder:
            path = compare_engines.write_report(Path(folder), self.chats, {"fixed": self.fixed, "loop": self.loop},
                                                {"commit": "abc123", "runs": 2, "scenarios": 2})
            text = path.read_text(encoding="utf-8")
        self.assertIn("| 2. No wrong decision state on the expert fixtures | fail |", text)
        self.assertIn("qa_drop (loop, run 1): expected hold_and_definition_first, got reset_first", text)
        self.assertIn("### The guest clarified last week", text)
        self.assertIn("> **Concierge** (reset_first): Use a chelating wash once.", text)


class CriteriaTests(unittest.TestCase):
    def _summary(self, **changes):
        return {**compare_engines.engine_summary([]), **changes}

    def test_the_reply_may_start_up_to_eight_seconds_later(self):
        fixed = self._summary(first_word_s=5.0)
        for loop_s, expected in ((13.0, "pass"), (13.1, "fail")):
            with self.subTest(loop_s=loop_s):
                results = compare_engines.switch_criteria(fixed, self._summary(first_word_s=loop_s))
                self.assertEqual(results[3]["result"], expected)

    def test_quality_compares_the_judge_averages(self):
        fixed = self._summary(judged=4, judge_average=3.5)
        self.assertEqual(compare_engines.switch_criteria(fixed, self._summary(judged=4, judge_average=3.5))[0]["result"],
                         "pass")
        self.assertEqual(compare_engines.switch_criteria(fixed, self._summary(judged=4, judge_average=3.4))[0]["result"],
                         "fail")


class ModelUseTests(unittest.TestCase):
    def test_calls_and_tokens_by_model(self):
        entries = [
            {"kind": "call_with_tools", "model": "o3", "response": {"usage": {"prompt_tokens": 100, "completion_tokens": 10}}},
            {"kind": "call_with_tools", "model": "o3", "response": {"usage": {"prompt_tokens": 50, "completion_tokens": 5}}},
            {"kind": "generate_json", "model": "gpt-4.1-mini", "response": {"buildup_present": True}},
            {"kind": "stream_text", "model": "gpt-4.1", "response": {"text": "Use a gel."}},
        ]
        record = {"actions": [{"action_type": "compose_response", "output": {"token_usage": [
            {"model": "gpt-4.1", "usage": {"prompt_tokens": 900, "completion_tokens": 80}}]}}]}
        self.assertEqual(compare_engines.model_use(entries, record), {
            "o3": {"calls": 2, "tokens_in": 150, "tokens_out": 15},
            "gpt-4.1-mini": {"calls": 1, "tokens_in": 0, "tokens_out": 0},
            "gpt-4.1": {"calls": 1, "tokens_in": 900, "tokens_out": 80},
        })


class DryRunTests(unittest.TestCase):
    def test_a_dry_run_runs_no_chat(self):
        async def no_chat(*args, **kwargs):
            raise AssertionError("a dry run must not run a chat")

        with patch.object(compare_engines, "run_chat", no_chat), patch.object(compare_engines, "_say"):
            self.assertEqual(compare_engines.main(["--dry-run", "--runs", "1", "--only", "fg_"]), 0)
