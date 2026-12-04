"""generate_thesis returns the model's reasoning, and a question when the rules allow one.

The reasoning model is replaced by a fake. tests/tools/generate_thesis/test_thesis_rules.py
checks the question rules themselves.
"""
import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, TurnContext
from app.chat.tools.generate_thesis import thesis_reasoner, tool

ASK = {
    "rival": "reset_first", "deciding_fact": "when the itch starts", "already_known": [],
    "confidence": "medium", "decision": "ask", "decision_reason": "the rival is open",
    "user_wants_answer": False, "symptoms": ["my scalp itches"],
    "lead_in": "an itchy scalp usually comes from one of two things: a sensitive scalp, or residue.",
    "question": "Does the itch start right after you wash?", "options": ["Yes", "No"],
}


def _run(session_id: str, answer):
    async def fake_reasoning(prompt, model=None, effort=None):
        if isinstance(answer, Exception):
            raise answer
        return dict(answer)

    ctx = TurnContext(
        user_id="u1",
        session_id=session_id,
        messages=[{"role": "user", "content": "My scalp itches."}],
        profile=ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium"),
        env=EnvironmentalContext(),
    )
    with patch.object(thesis_reasoner, "generate_reasoning_json", fake_reasoning), \
         redirect_stdout(io.StringIO()):
        return asyncio.run(tool.run(tool.Input(decision_state="scalp_calm_first"), ctx))


class GenerateThesisToolTests(unittest.TestCase):
    def test_asks_one_question_when_the_rival_is_open(self):
        out = _run("thesis-tool-ask", ASK)
        self.assertEqual(out.reasoning.thesis, "scalp_calm_first")
        self.assertEqual(out.reasoning.rival, "reset_first")
        self.assertEqual(out.question.question,
                         "An itchy scalp usually comes from one of two things: a sensitive scalp, "
                         "or residue. Does the itch start right after you wash?")
        self.assertEqual([o.label for o in out.question.options], ["Yes", "No"])

    def test_gives_advice_when_the_model_fails(self):
        out = _run("thesis-tool-fail", RuntimeError("the model is down"))
        self.assertIsNone(out.reasoning)
        self.assertIsNone(out.question)

    def test_gives_advice_when_the_answer_has_the_wrong_shape(self):
        # The options must be a list. A wrong shape counts as a failed call.
        out = _run("thesis-tool-shape", dict(ASK, options=4))
        self.assertIsNone(out.reasoning)
        self.assertIsNone(out.question)
