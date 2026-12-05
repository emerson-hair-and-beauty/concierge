"""The evidence reader: a model opens and reads blog posts until no other post can add evidence.

app/chat/tools/retrieve_evidence/reader.py. The reader model is a fake that
returns a fixed list of tool calls, and the blog is a small fake library. No
model is called.
"""
import asyncio
import copy
import io
import json
import unittest
from contextlib import nullcontext, redirect_stdout
from unittest.mock import patch

from app.chat.knowledge.blog import BlogPost
from app.chat.tools.retrieve_evidence import reader

LIBRARY = {
    "blog:curl-detox-guide": BlogPost(
        id="blog:curl-detox-guide", title="curl detox guide", url="https://example.com/curl-detox-guide",
        date="2025-03-01", text="Heavy butters can build up on the hair.\nA detox wash lifts the residue."),
    "blog:hair-porosity-curly-hair-routine": BlogPost(
        id="blog:hair-porosity-curly-hair-routine", title="hair porosity curly hair routine",
        url="https://example.com/hair-porosity", date="2024-09-10",
        text="Low porosity hair resists moisture. " + "More words. " * 1000),
    "blog:15-popular-animals-with-curly-hair": BlogPost(
        id="blog:15-popular-animals-with-curly-hair", title="15 popular animals with curly hair",
        url="https://example.com/animals", date="2025-01-02", text="Poodles have curls."),
}

REPORT = {
    "findings": [
        {"post_id": "blog:curl-detox-guide", "point": "Butters build up.", "bearing": "supports",
         "quote": "heavy butters can build up on the hair", "guess": "buildup from heavy butters"},
        # Emerson never wrote these words, so code drops the finding.
        {"post_id": "blog:curl-detox-guide", "point": "Butters cause breakage.", "bearing": "against",
         "quote": "butters always cause breakage", "guess": "damage"},
    ],
    "not_covered": ["how often to detox"],
}


def call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": json.dumps(arguments)}


def _read(script, **limits):
    """Run the reader with a scripted model. Returns the evidence, and what the model saw at each step."""
    seen, steps = [], iter(script)

    async def fake_model(messages, tools, model=None, effort=None):
        seen.append({"messages": copy.deepcopy(messages), "tools": [t["function"]["name"] for t in tools],
                     "model": model, "effort": effort})
        return {"content": None, "usage": {},
                "tool_calls": [dict(c, id=f"c{len(seen)}-{n}") for n, c in enumerate(next(steps))]}

    with patch.object(reader, "call_with_tools", fake_model), patch.object(reader, "blog_posts", lambda: LIBRARY), \
            (patch.multiple(reader, **limits) if limits else nullcontext()), redirect_stdout(io.StringIO()):
        evidence = asyncio.run(reader.find_evidence("Waxy hair, shea butter every wash. Buildup or damage?",
                                                    ["buildup from heavy butters", "damage"]))
    return evidence, seen


class ReaderTests(unittest.TestCase):
    def test_reads_the_posts_that_bear_on_the_question_and_reports(self):
        evidence, seen = _read([
            [call("read_post", post_id="blog:curl-detox-guide"),
             call("read_post", post_id="blog:hair-porosity-curly-hair-routine")],
            [call("read_post", post_id="blog:hair-porosity-curly-hair-routine", part=2)],
            [call("report", **REPORT)],
        ])
        first = seen[0]["messages"][1]["content"]
        self.assertIn("- buildup from heavy butters", first)
        self.assertIn("- blog:15-popular-animals-with-curly-hair: 15 popular animals with curly hair", first)
        self.assertEqual((seen[0]["model"], seen[0]["effort"]), (reader.EVIDENCE_MODEL, None))
        # The long post comes in parts.
        opened = json.loads(seen[1]["messages"][-1]["content"])
        self.assertEqual((opened["part"], opened["parts"]), (1, 2))
        self.assertEqual(evidence.posts_read, ["blog:curl-detox-guide", "blog:hair-porosity-curly-hair-routine"])
        self.assertIsNone(evidence.stopped_by)

    def test_keeps_only_findings_that_quote_the_post(self):
        evidence, _ = _read([[call("report", **REPORT)]])
        self.assertEqual([(f.point, f.url, f.date) for f in evidence.findings],
                         [("Butters build up.", "https://example.com/curl-detox-guide", "2025-03-01")])
        self.assertEqual(evidence.not_covered, ["how often to detox"])

    def test_a_post_that_does_not_exist_comes_back_as_an_error(self):
        _, seen = _read([[call("read_post", post_id="blog:invented")], [call("report", **REPORT)]])
        self.assertIn("There is no post 'blog:invented'", json.loads(seen[1]["messages"][-1]["content"])["error"])

    def test_at_the_step_limit_the_model_must_report(self):
        evidence, seen = _read([
            [call("read_post", post_id="blog:curl-detox-guide")],
            [call("read_post", post_id="blog:curl-detox-guide")],
            [call("report", **REPORT)],
        ], MAX_STEPS=2)
        self.assertEqual(seen[-1]["tools"], ["report"])
        self.assertIn("Stop reading now", seen[-1]["messages"][-1]["content"])
        self.assertEqual(evidence.stopped_by, "2 steps")
        self.assertEqual(len(evidence.findings), 1)

    def test_at_the_time_limit_the_model_must_report(self):
        evidence, seen = _read([[call("report", **REPORT)]], READ_SECONDS=0)
        self.assertEqual(seen[0]["tools"], ["report"])
        self.assertEqual(evidence.stopped_by, "the time limit")
