"""Tests for the tone checks that stay after the Simasia model was removed.

Everything here runs offline:
- tone_rules: the word-list checks on a reply,
- tone_judge: the reading judge, with the model call stubbed,
- prompt_version: the version ids for the composer's instructions.
"""

import pathlib
import sys
import unittest

from scripts.review import prompt_version
from scripts.review import tone_judge, tone_rules
from app.chat.knowledge.decision_states import WRITER_NOTES
from app.chat.tools.compose_response import response_composer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts" / "review"))


class ToneRuleTests(unittest.TestCase):
    """Word-list rules — the checks the embedding model provably cannot make.

    Measured on the trained model, adding hedge words to a firm sentence moved the
    score by 0.023 on average and in one case raised it, while "likely" cleared a
    0.85 floor in live output. These rules exist to close exactly that gap.
    """

    def _found(self, text):
        return sorted(f for v in tone_rules.check(text) for f in v["found"])

    def test_catches_the_single_word_hedge_the_model_missed(self):
        text = "Your high porosity hair is likely absorbing too much moisture."
        self.assertEqual(self._found(text), ["likely"])

    def test_removing_the_hedge_clears_it(self):
        self.assertEqual(tone_rules.check("Your high porosity hair is absorbing too much moisture."), [])

    def test_soft_hedge_counts_when_it_is_about_the_reader(self):
        self.assertIn("may", self._found("Your hair may be struggling with buildup."))

    def test_soft_hedge_is_allowed_when_teaching_generally(self):
        """Emerson's own blog uses "may" in 3.6% of chunks; flagging that as
        off-brand would call the brand's own voice a violation."""
        self.assertEqual(tone_rules.check("Curly gels may contain film-forming polymers."), [])

    def test_strict_hedge_counts_even_without_addressing_the_reader(self):
        self.assertIn("it depends", self._found("It depends on the porosity of the strand."))

    def test_catches_banned_hype_and_sales_language(self):
        self.assertEqual(self._found("This is amazing, a total game changer."), ["amazing", "game changer"])
        self.assertEqual(self._found("You need to buy it, results are guaranteed."), ["guaranteed", "you need to"])

    def test_catches_the_unspaced_em_dash(self):
        """The form that slipped past the spaced-only rule, taken from real output."""
        text = "When the balance tips too far toward moisture—especially in high porosity hair—it snaps."
        self.assertEqual(self._found(text), ["—"])

    def test_catches_the_spaced_dash_too(self):
        self.assertEqual(self._found("Protein rebuilds the shaft — moisture alone will not."), ["—"])

    def test_numeric_range_is_not_a_dash_violation(self):
        """"2–3 days" is a range. Flagging it would make the rule unusable in copy
        that quotes a frequency, which repair and reset routines always do."""
        self.assertEqual(tone_rules.check("Use it once a week for 2–3 weeks."), [])

    def test_catches_internal_profile_labels_read_aloud(self):
        """Taken from real output after the "bind every action to a reason" edit.
        Asked to justify an action, the model quoted the profile block at her."""
        text = "With medium fragility and high definition difficulty, your hair struggles."
        self.assertEqual(self._found(text), ["high definition difficulty", "medium fragility"])

    def test_the_plain_word_is_still_allowed(self):
        """"Fragility" is ordinary English. Only the label-and-value form is ours."""
        self.assertEqual(tone_rules.check("Softened to the point of fragility, it snaps."), [])

    def test_clean_emerson_copy_passes(self):
        text = (
            "Your definition drops by midday because humidity swells the cuticle and lifts "
            "the curl pattern apart. Switch to a glycerin-free styler and seal it."
        )
        self.assertEqual(tone_rules.check(text), [])

    def test_guidance_names_the_offending_words(self):
        violations = tone_rules.check("Your hair is likely dry and this is amazing.")
        guidance = tone_rules.guidance(violations)
        self.assertIn('"likely"', guidance)
        self.assertIn('"amazing"', guidance)


class ToneJudgeTests(unittest.TestCase):
    """The reading judge. Offline: the model call is stubbed."""

    def _stub(self, payload):
        import json as _json

        class Msg:
            content = _json.dumps(payload)

        class Choice:
            message = Msg()

        class Resp:
            choices = [Choice()]

        class Completions:
            def create(self, **_kw):
                return Resp()

        class Chat:
            completions = Completions()

        class Client:
            chat = Chat()

        return Client()

    def _run(self, payload, reply="a reply with some substance to it"):
        import openai

        real = openai.OpenAI
        openai.OpenAI = lambda **_kw: self._stub(payload)
        self.addCleanup(lambda: setattr(openai, "OpenAI", real))
        return tone_judge.judge(reply, {"required length": "1-3 sentences"})

    def test_reports_average_and_lowest(self):
        v = self._run({
            "scores": {
                "names_cause": {"score": 5, "reason": "names buildup"},
                "follows_depth": {"score": 1, "reason": "eight sentences"},
                "sounds_emerson": {"score": 3, "reason": "fine"},
            },
            "worst_problem": "too long",
        })
        self.assertEqual(v["average"], 3.0)
        self.assertEqual(v["lowest"], 1, "one bad criterion must stay visible behind the average")
        self.assertEqual(v["worst_problem"], "too long")

    def test_a_single_failure_is_not_hidden_by_a_good_average(self):
        """Five good scores and one failure still averages respectably, which is
        why `lowest` is reported alongside it."""
        v = self._run({
            "scores": {f"c{i}": {"score": 5, "reason": "good"} for i in range(5)}
            | {"stays_grounded": {"score": 1, "reason": "invented a growth claim"}}
        })
        self.assertGreater(v["average"], 4)
        self.assertEqual(v["lowest"], 1)

    def test_empty_reply_is_not_sent_to_the_model(self):
        self.assertIsNone(tone_judge.judge("   ", {}))

    def test_model_failure_degrades_to_none(self):
        import openai

        real = openai.OpenAI

        def boom(**_kw):
            raise ConnectionError("judge unreachable")

        openai.OpenAI = boom
        self.addCleanup(lambda: setattr(openai, "OpenAI", real))
        self.assertIsNone(tone_judge.judge("a reply", {}))

    def test_unparseable_verdict_degrades_to_none(self):
        self.assertIsNone(self._run({"scores": {}}))

    def test_every_criterion_defines_how_it_fails(self):
        """A criterion without a stated failure mode gets judged on vibes."""
        for name, c in tone_judge.CRITERIA.items():
            self.assertIn("question", c, name)
            self.assertGreater(len(c["fails_when"]), 60, f"{name} needs a concrete failure mode")

    def test_plan_carries_what_the_writer_was_told(self):
        import review_scenarios as ev

        plan = tone_judge.plan_from_composer_input(ev.SCENARIOS["frustrated"])
        self.assertIn("sentence", plan["required length"].lower())
        self.assertEqual(plan["decision state"], "simplify_and_reduce_friction")
        self.assertIn("cut it all off", plan["customer said"])


class PromptVersionTests(unittest.TestCase):
    """Version ids for the composer's instructions. Offline and free."""

    def test_same_wording_gives_the_same_id(self):
        self.assertEqual(prompt_version.version_id(), prompt_version.version_id())

    def test_changing_one_word_changes_the_id(self):
        parts = prompt_version.collect()
        before = prompt_version.version_id(parts)
        parts["tables"]["depth_instructions"]["short"] += " Keep it tight."
        self.assertNotEqual(before, prompt_version.version_id(parts))

    def test_key_order_does_not_affect_the_id(self):
        """Otherwise a harmless reordering would look like a wording change."""
        parts = prompt_version.collect()
        before = prompt_version.version_id(parts)
        parts["blocks"] = dict(reversed(list(parts["blocks"].items())))
        self.assertEqual(before, prompt_version.version_id(parts))

    def test_it_finds_the_real_instruction_blocks(self):
        parts = prompt_version.collect()
        self.assertIn("voice_block", parts["blocks"])
        self.assertIn("tone_instructions", parts["tables"])
        self.assertIn("decision_explanations", parts["tables"])

    def test_templates_are_tracked_separately_from_instructions(self):
        """Templates carry {placeholders} and are scaffolding; keeping them apart
        stops a template edit from drowning a diff in noise."""
        parts = prompt_version.collect()
        self.assertIn("composer_prompt", parts["templates"])
        self.assertNotIn("composer_prompt", parts["blocks"])

    def test_diff_names_the_exact_option_that_changed(self):
        older = prompt_version.collect()
        newer = prompt_version.collect()
        newer["tables"]["tone_instructions"]["warm_reassuring"] = "something else entirely"
        changes = prompt_version.diff(older, newer)
        self.assertEqual(changes["changed"], ["tone_instructions:warm_reassuring"])
        self.assertEqual(changes["added"], [])
        self.assertEqual(changes["removed"], [])

    def test_diff_reports_a_removed_option(self):
        older = prompt_version.collect()
        newer = prompt_version.collect()
        del newer["tables"]["depth_instructions"]["long"]
        self.assertIn("depth_instructions:long", prompt_version.diff(older, newer)["removed"])

    def test_stamp_records_the_settings_that_were_chosen(self):
        """A rejected reply needs both the wording in force and the options picked:
        an instruction can be badly written, or fine but wrongly selected."""
        import review_scenarios as ev

        stamp = prompt_version.stamp(ev.SCENARIOS["frustrated"])
        self.assertEqual(stamp["prompt_version"], prompt_version.version_id())
        self.assertEqual(stamp["selected"]["decision_state"], "simplify_and_reduce_friction")
        self.assertEqual(stamp["selected"]["response_depth"], "short")

    def test_snapshot_is_self_contained(self):
        """A saved version must carry the full text, not references to it. The
        whole point is reading back what an instruction said months later, after
        the composer has moved on."""
        snap = prompt_version.snapshot("why this exists")
        self.assertEqual(snap["note"], "why this exists")
        self.assertGreater(snap["counts"]["options"], 20)

        flat = prompt_version.flatten(snap)
        self.assertIn("block:voice_block", flat)
        self.assertEqual(flat["block:voice_block"], response_composer._VOICE_BLOCK)
        self.assertEqual(
            flat["decision_explanations:reset_first"],
            WRITER_NOTES["reset_first"],
        )

    def test_a_snapshot_survives_a_round_trip_through_json(self):
        """Versions are stored as JSON on disk, so the id must be stable across it."""
        import json as _json

        snap = prompt_version.snapshot()
        restored = _json.loads(_json.dumps(snap, ensure_ascii=False))
        self.assertEqual(prompt_version.diff(snap, restored),
                         {"added": [], "removed": [], "changed": []})


if __name__ == "__main__":
    unittest.main()
