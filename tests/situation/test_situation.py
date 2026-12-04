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
