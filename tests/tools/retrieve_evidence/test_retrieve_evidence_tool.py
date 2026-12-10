"""retrieve_evidence gives the loop the reader's findings, and never raises.

The reader is replaced by a fake. tests/tools/retrieve_evidence/test_reader.py
checks the reader itself.
"""
import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, TurnContext
from app.chat.tools.retrieve_evidence import tool
from app.chat.tools.retrieve_evidence.reader import CheckedFinding, Evidence

CTX = TurnContext("guest-1", "s1", [], ProfileState(texture_type="3B", texture_label="", porosity="medium",
                                                    density="medium"), EnvironmentalContext())
FINDING = CheckedFinding(post_id="blog:curl-detox-guide", point="Butters build up.", lines=[3], quote="butters build up",
                         guess="buildup", bearing="supports", url="https://example.com/post", date="2025-03-01")
INPUT = tool.Input(question="Buildup or damage?", guesses=["buildup", "damage"])


class RetrieveEvidenceToolTests(unittest.TestCase):
    def test_returns_the_findings_and_the_posts_read(self):
        async def fake_reader(question, guesses):
            self.assertEqual((question, guesses), ("Buildup or damage?", ["buildup", "damage"]))
            return Evidence([FINDING], ["blog:curl-detox-guide"], ["how often"], None)

        with patch.object(tool, "find_evidence", fake_reader):
            out = asyncio.run(tool.run(INPUT, CTX))
        self.assertEqual(out.findings, [FINDING])
        self.assertEqual((out.posts_read, out.not_covered, out.error), (["blog:curl-detox-guide"], ["how often"], None))

    def test_a_failed_reading_comes_back_as_an_error(self):
        async def broken_reader(question, guesses):
            raise TimeoutError("the reader model is slow")

        with patch.object(tool, "find_evidence", broken_reader), redirect_stdout(io.StringIO()):
            out = asyncio.run(tool.run(INPUT, CTX))
        self.assertIn("The evidence search failed", out.error)
        self.assertEqual(out.findings, [])

    def test_at_most_three_guesses(self):
        with self.assertRaises(ValueError):
            tool.Input(question="q", guesses=["a", "b", "c", "d"])
