"""The situation records: the reads, the writes, and the text that the model reads.

app/chat/situation/read.py and write.py. The database is replaced by a fake,
so nothing is saved.
"""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SituationRecord
from app.chat.situation import read, write

PROFILE = ProfileState(texture_type="3B", texture_label="Unspecified", porosity="medium", density="high",
                       chemical_treatment="Chemically Treated")


class FakeTable:
    """Records each call, and returns the rows given to it."""

    def __init__(self, rows=()):
        self.rows, self.calls = list(rows), []

    def table(self, name):
        self.calls.append(("table", name))
        return self

    def __getattr__(self, method):
        def call(*args, **kwargs):
            self.calls.append((method, args, kwargs))
            return self
        return call

    def execute(self):
        self.calls.append(("execute",))
        return type("Response", (), {"data": self.rows})()


def _record(**changes) -> SituationRecord:
    fields = dict(customer_id="guest-1", category="observation", field="coated_feel", value=True,
                  content="The signal detector set coated_feel to true.", quote="my hair feels waxy",
                  source="detect_signals")
    return SituationRecord(**{**fields, **changes})


class ReadTests(unittest.TestCase):
    def test_reads_the_active_records_of_the_guest(self):
        fake = FakeTable([_record(id="r1").model_dump(mode="json")])
        with patch.object(read, "get_secret_supabase", lambda: fake):
            records = read.get_active_records("guest-1")
        self.assertEqual([r.id for r in records], ["r1"])
        self.assertIn(("eq", ("customer_id", "guest-1"), {}), fake.calls)
        self.assertIn(("eq", ("status", "active"), {}), fake.calls)

    def test_only_the_secret_key_reads_the_records(self):
        # The records hold the guests' own words. The publishable key is public.
        fake = FakeTable()
        public_key = patch.object(read, "get_supabase", side_effect=AssertionError("the publishable key was used"))
        with patch.object(read, "get_secret_supabase", lambda: fake), public_key:
            self.assertEqual(read.get_active_records("guest-1"), [])
        self.assertIn(("table", "situation_records"), fake.calls)

    def test_a_failed_read_gives_an_empty_memory(self):
        with patch.object(read, "get_secret_supabase", side_effect=ConnectionError("down")):
            self.assertEqual(read.get_active_records("guest-1"), [])


class DescribeSituationTests(unittest.TestCase):
    def setUp(self):
        self.text = read.describe_situation(
            records=[
                _record(created_at=datetime(2026, 12, 1, tzinfo=timezone.utc)),
                _record(category="advice", field="decision_state", value={"decision_state": "reset_first"},
                        content="The concierge advised reset_first.", quote=None, source="harness"),
            ],
            profile=PROFILE,
            unknown_profile_fields={"texture_type", "porosity"},
            env=EnvironmentalContext(hard_water=True),
            intent=SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                                 friction_score="low", emotional_state="frustrated"),
        )

    def test_a_value_the_guest_never_gave_shows_as_unknown(self):
        # The profile holds the defaults "3B" and "medium", but the guest never gave them.
        self.assertIn("- texture: unknown", self.text)
        self.assertIn("- porosity: unknown", self.text)
        self.assertIn("- density: high", self.text)
        self.assertIn("- scalp: unknown", self.text)

    def test_each_record_shows_in_its_group_with_the_guest_words(self):
        detected = self.text.split("WHAT THE CODE DETECTED")[1].split("OPEN GUESSES")[0]
        self.assertIn('2026-12-01: The signal detector set coated_feel to true. — the guest: "my hair feels waxy"',
                      detected)
        self.assertIn("this chat: The concierge advised reset_first.", self.text.split("PAST ADVICE")[1])
        self.assertIn("- none", self.text.split("OPEN GUESSES")[1].split("PAST ADVICE")[0])

    def test_this_turn_shows_the_environment_and_the_intent(self):
        self.assertIn("- hard water where they live: yes", self.text)
        self.assertIn("- intent: diagnosing, feels frustrated, friction low", self.text)


class WriteTests(unittest.TestCase):
    def test_adds_records_without_the_fields_the_database_sets(self):
        fake = FakeTable()
        with patch.object(write, "get_secret_supabase", lambda: fake):
            write.add_records([_record(id="ignored")])
        inserted = next(c[1][0] for c in fake.calls if c[0] == "insert")
        self.assertEqual(inserted[0]["field"], "coated_feel")
        self.assertNotIn("id", inserted[0])
        self.assertNotIn("created_at", inserted[0])

    def test_supersede_adds_the_new_record_and_keeps_the_old_ones(self):
        fake = FakeTable()
        with patch.object(write, "get_secret_supabase", lambda: fake):
            write.supersede_records(["old-1", "old-2"], _record(value=False, quote="I did not clarify"))
        methods = [c[0] for c in fake.calls]
        self.assertLess(methods.index("insert"), methods.index("update"), "the new record comes first")
        inserted = next(c[1][0] for c in fake.calls if c[0] == "insert")
        self.assertEqual(inserted["supersedes_id"], "old-2")
        self.assertIn(("update", ({"status": "superseded"},), {"returning": "minimal"}), fake.calls)
        self.assertIn(("in_", ("id", ["old-1", "old-2"]), {}), fake.calls)
        self.assertNotIn("delete", methods, "no record is deleted")

    def test_a_failed_write_never_raises(self):
        with patch.object(write, "get_secret_supabase", side_effect=ConnectionError("down")):
            write.add_records([_record()])


class LabelTests(unittest.TestCase):
    def test_the_loop_model_reads_a_label_for_each_record(self):
        records = [
            _record(id="obs-1"),
            _record(id="guess-1", category="hypothesis", field=None, value={"decision_state": "reset_first"},
                    content="Guess: buildup from heavy butters (decision state reset_first)", quote=None,
                    source="loop_model", based_on=["obs-1", "gone"]),
        ]
        self.assertEqual(read.record_labels(records), {"R1": "obs-1", "R2": "guess-1"})
        text = read.describe_situation(records, PROFILE, set(), EnvironmentalContext(), labelled=True)
        self.assertIn('- [R1] this chat: The signal detector set coated_feel to true.', text)
        # A guess names the labels of the records that it rests on. An id that is not active shows nothing.
        self.assertIn("[R2] this chat: Guess: buildup from heavy butters (decision state reset_first) (rests on R1)",
                      text)

    def test_the_detector_reads_no_labels(self):
        text = read.describe_situation([_record(id="obs-1")], PROFILE, set(), EnvironmentalContext())
        self.assertNotIn("[R1]", text)


class QuestionCountTests(unittest.TestCase):
    def _count(self, statuses):
        fake = FakeTable([{"status": s} for s in statuses])
        with patch.object(read, "get_secret_supabase", lambda: fake):
            return read.count_questions_in_a_row("chat-1"), fake

    def test_counts_the_questions_in_a_row_from_the_newest_turn(self):
        count, fake = self._count(["clarification", "clarification", "completed", "clarification"])
        self.assertEqual(count, 2)
        self.assertIn(("table", "executions"), fake.calls)
        self.assertIn(("order", ("started_at",), {"desc": True}), fake.calls)

    def test_an_advice_turn_resets_the_count(self):
        self.assertEqual(self._count(["completed", "clarification"])[0], 0)

    def test_the_profile_check_and_the_routine_choice_are_skipped(self):
        # Neither counts, and neither stops the count. So after the routine choice
        # the loop advises, and does not ask another question (9 December 2026).
        self.assertEqual(self._count(["routine_choice", "clarification", "profile_summary"])[0], 1)
        self.assertEqual(self._count(["routine_choice", "completed", "clarification"])[0], 0)

    def test_a_failed_read_counts_no_questions(self):
        with patch.object(read, "get_secret_supabase", side_effect=ConnectionError("down")):
            self.assertEqual(read.count_questions_in_a_row("chat-1"), 0)


class ChatBreakTests(unittest.TestCase):
    """A break in a chat: the models must not read the chat as one sitting (29 December 2026)."""

    BEFORE = {"role": "assistant", "content": "What do you like most about his hair?",
              "at": "2026-12-14T11:20:30.559986+00:00"}
    # Supabase gives a time with 5 digits after the second.
    AFTER = {"role": "user", "content": "The size and the bounce.", "at": "2026-12-29T07:31:13.44101+00:00"}

    def test_a_gap_of_a_day_or_more_is_a_break(self):
        self.assertEqual(read.break_note(self.BEFORE, self.AFTER), "(14 days later)")
        self.assertTrue(read.came_back_after_break([self.BEFORE, self.AFTER]))

    def test_the_break_starts_at_chat_break_hours(self):
        start = {"at": "2026-12-14T11:20:30+00:00"}
        self.assertIsNone(read.break_note(start, {"at": "2026-12-15T11:20:29+00:00"}))
        self.assertEqual(read.break_note(start, {"at": "2026-12-15T11:20:30+00:00"}), "(1 day later)")
        with patch.object(read, "CHAT_BREAK_HOURS", 6):
            self.assertEqual(read.break_note(start, {"at": "2026-12-14T18:30:00+00:00"}), "(7 hours later)")

    def test_a_message_without_a_time_shows_no_break(self):
        # A message from an older cache, or from a test, has no time.
        self.assertIsNone(read.break_note(self.BEFORE, {"role": "user", "content": "Hi"}))
        self.assertIsNone(read.break_note(None, self.AFTER))
        self.assertIsNone(read.break_note({"at": "not a time"}, self.AFTER))
        self.assertFalse(read.came_back_after_break([self.AFTER]))


class ReplaceTests(unittest.TestCase):
    def test_the_new_guesses_replace_the_old_set(self):
        fake = FakeTable([{**_record(category="hypothesis", field=None, quote=None, source="loop_model").model_dump(
            mode="json"), "id": "new-1"}])
        with patch.object(write, "get_secret_supabase", lambda: fake):
            saved = write.replace_records(["old-1", "old-2"], [_record(category="hypothesis", field=None, quote=None,
                                                                       source="loop_model")])
        self.assertEqual([r.id for r in saved], ["new-1"])
        inserted = next(c[1][0] for c in fake.calls if c[0] == "insert")
        self.assertNotIn("supersedes_id", inserted[0], "the set replaces the set, not one record")
        self.assertIn(("in_", ("id", ["old-1", "old-2"]), {}), fake.calls)

    def test_a_save_returns_the_records_with_their_ids(self):
        fake = FakeTable([{**_record().model_dump(mode="json"), "id": "r-7"}])
        with patch.object(write, "get_secret_supabase", lambda: fake):
            self.assertEqual([r.id for r in write.add_records([_record()])], ["r-7"])


class BlogSupportTests(unittest.TestCase):
    def test_a_guess_shows_the_blog_posts_that_it_rests_on(self):
        guess = _record(id="guess-1", category="hypothesis", field=None, content="Guess: buildup", quote=None,
                        source="loop_model", based_on=["blog:curl-detox-guide"])
        text = read.describe_situation([guess], PROFILE, set(), EnvironmentalContext(), labelled=True)
        self.assertIn("Guess: buildup (rests on blog:curl-detox-guide)", text)


class WaterTests(unittest.TestCase):
    def test_water_that_the_code_does_not_know_is_not_shown_as_unknown(self):
        # The country and the water come from data, not from a prompt. A value
        # the code does not know is left out; "unknown" made the model ask
        # about the water (live run, 5 December 2026).
        text = read.describe_situation([], PROFILE, set(), EnvironmentalContext())
        self.assertNotIn("hard water", text)
        self.assertIn("THIS TURN:\n- nothing new", text)

    def test_the_country_and_water_come_from_the_environment(self):
        env = EnvironmentalContext(country="UAE", hard_water=True)
        text = read.describe_situation([], PROFILE, set(), env)
        self.assertIn("- lives in: UAE", text)
        self.assertIn("- hard water where they live: yes", text)
