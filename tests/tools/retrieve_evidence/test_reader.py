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
        text="\n".join(["Low porosity hair resists moisture."] + ["More words about porosity."] * 400)),
    "blog:15-popular-animals-with-curly-hair": BlogPost(
        id="blog:15-popular-animals-with-curly-hair", title="15 popular animals with curly hair",
        url="https://example.com/animals", date="2025-01-02", text="Poodles have curls."),
}

BUILDUP = {"post_id": "blog:curl-detox-guide", "point": "Butters build up.", "bearing": "supports",
           "lines": [1], "guess": "buildup from heavy butters"}
REPORT = {"findings": [BUILDUP], "not_covered": ["how often to detox"]}


def call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": json.dumps(arguments)}


READ_DETOX = [call("read_post", post_id="blog:curl-detox-guide")]


def _read(script, **limits):
    """Run the reader with a scripted model. Returns the evidence, and what the model saw at each step."""
    seen, steps = [], iter(script)

    async def fake_model(messages, tools, model=None, effort=None):
        seen.append({"messages": copy.deepcopy(messages), "tools": [t["function"]["name"] for t in tools],
                     "model": model, "effort": effort})
        calls = next(steps)
        if isinstance(calls, BaseException):
            raise calls   # a step that runs out of time, as asyncio.wait_for ends it
        return {"content": None, "usage": {},
                "tool_calls": [dict(c, id=f"c{len(seen)}-{n}") for n, c in enumerate(calls)]}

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
        self.assertEqual((seen[0]["model"], seen[0]["effort"]), (reader.EVIDENCE_MODEL, reader.EVIDENCE_EFFORT))
        self.assertEqual(evidence.posts_read, ["blog:curl-detox-guide", "blog:hair-porosity-curly-hair-routine"])
        self.assertIsNone(evidence.stopped_by)

    def test_each_line_of_a_post_starts_with_its_number(self):
        _, seen = _read([[call("read_post", post_id="blog:curl-detox-guide")], [call("report", **REPORT)]])
        opened = json.loads(seen[1]["messages"][-1]["content"])
        self.assertEqual(opened["text"], "[1] Heavy butters can build up on the hair.\n[2] A detox wash lifts the residue.")

    def test_a_long_post_comes_in_parts_that_end_at_a_line_and_keep_the_numbers(self):
        _, seen = _read([
            [call("read_post", post_id="blog:hair-porosity-curly-hair-routine")],
            [call("read_post", post_id="blog:hair-porosity-curly-hair-routine", part=2)],
            [call("report", **REPORT)],
        ])
        part_1, part_2 = (json.loads(seen[n]["messages"][-1]["content"]) for n in (1, 2))
        self.assertEqual((part_1["part"], part_1["parts"]), (1, 2))
        numbers, words = zip(*(line[1:].split("] ", 1) for line in part_1["text"].split("\n")))
        self.assertLessEqual(len("\n".join(words)), reader.PART_CHARS)
        self.assertTrue(part_2["text"].startswith(f"[{int(numbers[-1]) + 1}] More words about porosity."))

    def test_code_copies_the_words_of_the_lines_that_the_finding_names(self):
        both_lines = dict(BUILDUP, lines=[2, 1, 2])
        evidence, _ = _read([READ_DETOX, [call("report", findings=[both_lines])]])
        [finding] = evidence.findings
        self.assertEqual(finding.quote, "Heavy butters can build up on the hair.\nA detox wash lifts the residue.")
        self.assertEqual((finding.url, finding.date), ("https://example.com/curl-detox-guide", "2025-03-01"))
        self.assertEqual(evidence.not_covered, [])

    def test_keeps_only_findings_on_lines_that_the_reader_read(self):
        evidence, _ = _read([READ_DETOX, [call("report", not_covered=["how often to detox"], findings=[
            BUILDUP,
            # The reader never opened this post.
            {"post_id": "blog:15-popular-animals-with-curly-hair", "point": "Poodles curl.", "bearing": "context",
             "lines": [1]},
            # The post has no line 9.
            dict(BUILDUP, point="Butters cause breakage.", lines=[1, 9]),
            # No line at all.
            dict(BUILDUP, point="No lines.", lines=[]),
        ])]])
        self.assertEqual([f.point for f in evidence.findings], ["Butters build up."])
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

    def test_a_step_that_runs_out_of_time_ends_the_reading_without_an_error(self):
        # Until 10 December 2026 the timeout reached the tool, and the loop got only an error.
        evidence, _ = _read([READ_DETOX, asyncio.TimeoutError()])
        self.assertEqual((evidence.findings, evidence.posts_read, evidence.stopped_by),
                         ([], ["blog:curl-detox-guide"], "the time limit"))

    def test_a_report_that_runs_out_of_time_ends_the_reading_without_an_error(self):
        evidence, seen = _read([READ_DETOX, asyncio.TimeoutError()], MAX_STEPS=1)
        self.assertEqual(seen[-1]["tools"], ["report"])
        self.assertEqual((evidence.posts_read, evidence.stopped_by), (["blog:curl-detox-guide"], "the time limit"))

    def test_each_step_can_run_until_the_report_time_also_ends(self):
        timeouts = []

        async def wait_for(job, timeout):
            timeouts.append(timeout)
            return await job

        with patch.object(reader.asyncio, "wait_for", wait_for):
            _read([READ_DETOX, [call("report", **REPORT)]], READ_SECONDS=15, REPORT_SECONDS=5)
        self.assertTrue(all(19 < t <= 20 for t in timeouts), timeouts)
