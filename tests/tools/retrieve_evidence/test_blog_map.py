"""The map of the blog, and the script that builds it.

app/chat/knowledge/blog_map.py and scripts/catalogue/build_blog_map.py. The
blog is a small fake library, and the map builder's model is a fake. No model
is called. One test checks the real map file against the real blog, when the
file exists.
"""
import asyncio
import io
import json
import unittest
from contextlib import redirect_stdout

from app.chat.knowledge import blog_map
from app.chat.knowledge.blog import BlogPost, blog_posts
from app.chat.knowledge.blog_map import (
    TOPICS, clean_points, fingerprint, parse_map, post_list, post_topics,
)
from scripts.catalogue import build_blog_map

DETOX = BlogPost(id="blog:curl-detox-guide", title="curl detox guide", url="https://example.com/detox",
                 date="2025-03-01", text="Heavy butters can build up on the hair.\nA detox wash lifts the residue.")
ANIMALS = BlogPost(id="blog:animals", title="animals", url="https://example.com/animals", date="2025-01-02",
                   text="Poodles have curls.")
POROSITY = BlogPost(id="blog:porosity", title="porosity", url="https://example.com/porosity", date="2024-09-10",
                    text="Low porosity hair resists moisture.")
POSTS = {p.id: p for p in (DETOX, ANIMALS, POROSITY)}

DETOX_POINTS = [{"point": "Heavy butters build up.", "lines": [1], "topics": ["buildup_present", "low_porosity"]},
                {"point": "A detox wash lifts residue.", "lines": [2], "topics": ["clarify"]}]


def entry(post: BlogPost, points: list) -> dict:
    return {"fingerprint": fingerprint(post.text), "model": "a model", "points": points}


class CleanPointsTests(unittest.TestCase):
    def test_keeps_a_point_on_lines_of_the_post_and_drops_unknown_topics(self):
        self.assertEqual(
            clean_points([{"point": " Butters build up. ", "lines": [2, 1, 2], "topics": ["clarify", "a guess"]}], 2),
            [{"point": "Butters build up.", "lines": [1, 2], "topics": ["clarify"]}])

    def test_drops_a_point_with_no_text_or_a_line_that_the_post_does_not_have(self):
        self.assertEqual(clean_points([
            {"point": "", "lines": [1]},
            {"point": "Line 3 does not exist.", "lines": [1, 3]},
            {"point": "No lines.", "lines": []},
            "not a point",
        ], 2), [])
        self.assertEqual(clean_points(None, 2), [])

    def test_the_topics_are_the_signals_the_routine_steps_and_the_traits(self):
        self.assertEqual(len(TOPICS), len(set(TOPICS)))
        self.assertTrue({"buildup_present", "scalp_sensitivity", "clarify", "low_porosity"} <= set(TOPICS))
        self.assertNotIn("clarified_recently", TOPICS)


class ParseMapTests(unittest.TestCase):
    def _parse(self, raw: dict) -> dict:
        with redirect_stdout(io.StringIO()):
            return parse_map(raw, POSTS)

    def test_each_point_gets_an_id_of_its_post_and_its_place(self):
        points = self._parse({"posts": {DETOX.id: entry(DETOX, DETOX_POINTS)}})
        self.assertEqual([(p.id, p.point, p.lines, p.topics) for p in points[DETOX.id]], [
            ("blog:curl-detox-guide#1", "Heavy butters build up.", (1,), ("buildup_present", "low_porosity")),
            ("blog:curl-detox-guide#2", "A detox wash lifts residue.", (2,), ("clarify",)),
        ])

    def test_a_post_that_changed_after_the_build_is_left_out(self):
        stale = dict(entry(DETOX, DETOX_POINTS), fingerprint=fingerprint("the old text"))
        self.assertEqual(self._parse({"posts": {DETOX.id: stale, "blog:gone": entry(DETOX, [])}}), {})

    def test_the_reader_sees_each_post_with_its_main_topics(self):
        points = self._parse({"posts": {DETOX.id: entry(DETOX, DETOX_POINTS), ANIMALS.id: entry(ANIMALS, [])}})
        self.assertEqual(post_list(POSTS, points).splitlines(), [
            "- blog:curl-detox-guide: curl detox guide (2025-03-01, 14 words) topics: buildup_present, low_porosity, clarify",
            # The animals post teaches no curl care, so it is left out. The porosity post is not mapped yet.
            "- blog:porosity: porosity (2024-09-10, 5 words)",
        ])

    def test_the_main_topics_are_the_topics_of_most_points(self):
        many = [{"point": f"Point {n}.", "lines": [1], "topics": topics} for n, topics in enumerate([
            ["clarify"], ["clarify", "hard_water"], ["clarify", "hard_water"], ["humidity"]])]
        points = self._parse({"posts": {DETOX.id: entry(DETOX, many)}})
        self.assertEqual(post_topics(points[DETOX.id])[:2], ["clarify", "hard_water"])


class BuildTests(unittest.TestCase):
    def _build(self, old: dict, answers: dict, everything: bool = False, only=()):
        asked = []

        async def ask(prompt: str) -> dict:
            post_id = next(p.id for p in POSTS.values() if f"THE POST: {p.title} (" in prompt)
            asked.append(post_id)
            if isinstance(answers[post_id], Exception):
                raise answers[post_id]
            return answers[post_id]

        with redirect_stdout(io.StringIO()):
            entries = asyncio.run(build_blog_map.build(POSTS, old, ask, everything, only))
        return entries, sorted(asked)

    def test_a_trial_builds_only_the_posts_that_it_names(self):
        old = {DETOX.id: entry(DETOX, DETOX_POINTS)}
        entries, asked = self._build(old, {POROSITY.id: {"points": []}}, only=[POROSITY.id])
        self.assertEqual(asked, [POROSITY.id])
        self.assertEqual(sorted(entries), [DETOX.id, POROSITY.id])

    def test_builds_only_the_new_and_changed_posts(self):
        old = {DETOX.id: entry(DETOX, DETOX_POINTS),
               POROSITY.id: dict(entry(POROSITY, []), fingerprint=fingerprint("the old text"))}
        answers = {ANIMALS.id: {"points": []},
                   POROSITY.id: {"points": [{"point": "Low porosity resists moisture.", "lines": [1, 7]},
                                            {"point": "Low porosity hair resists water.", "lines": [1],
                                             "topics": ["low_porosity"]}]}}
        entries, asked = self._build(old, answers)
        self.assertEqual(asked, [ANIMALS.id, POROSITY.id])
        self.assertEqual(entries[DETOX.id], old[DETOX.id])
        self.assertEqual(entries[ANIMALS.id]["points"], [])
        # The point on line 7 is dropped: the post has 1 line.
        self.assertEqual(entries[POROSITY.id]["points"],
                         [{"point": "Low porosity hair resists water.", "lines": [1], "topics": ["low_porosity"]}])
        self.assertEqual(entries[POROSITY.id]["fingerprint"], fingerprint(POROSITY.text))

    def test_a_failed_call_keeps_the_old_points_of_a_post_that_did_not_change(self):
        old = {DETOX.id: entry(DETOX, DETOX_POINTS)}
        answers = {DETOX.id: TimeoutError("slow"), ANIMALS.id: TimeoutError("slow"), POROSITY.id: {"points": []}}
        entries, asked = self._build(old, answers, everything=True)
        self.assertEqual(asked, sorted(POSTS))
        self.assertEqual(entries, {DETOX.id: old[DETOX.id], POROSITY.id: entries[POROSITY.id]})

    def test_the_prompt_gives_the_topics_and_each_line_after_its_number(self):
        prompt = build_blog_map.prompt_for(DETOX)
        self.assertIn("[1] Heavy butters can build up on the hair.\n[2] A detox wash lifts the residue.", prompt)
        self.assertIn("buildup_present", prompt)
        self.assertIn("clarify (Clarify)", prompt)
        self.assertIn("low_porosity", prompt)


class RealMapTests(unittest.TestCase):
    def test_the_map_is_as_new_as_the_blog(self):
        if not blog_map.MAP_FILE.exists():
            self.skipTest("the map is not built yet: run scripts/catalogue/build_blog_map.py")
        entries = json.loads(blog_map.MAP_FILE.read_text(encoding="utf-8"))["posts"]
        posts = blog_posts()
        old = sorted(post_id for post_id, post in posts.items()
                     if entries.get(post_id, {}).get("fingerprint") != fingerprint(post.text))
        self.assertEqual(old, [], "these posts are new or changed: run scripts/catalogue/build_blog_map.py")
