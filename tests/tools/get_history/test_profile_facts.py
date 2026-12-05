"""A curl profile value that the guest gives in a chat wins over the quiz answer.

app/chat/tools/get_history/profile.py, apply_reported_facts() (docs/REBUILD_PLAN.md, section 5.1).
"""
import unittest

from app.chat.models import ProfileState, SituationRecord
from app.chat.tools.get_history.profile import apply_reported_facts

PROFILE = ProfileState(texture_type="3B", texture_label="Unspecified", porosity="medium", density="high")


def _fact(field: str, value: str) -> SituationRecord:
    return SituationRecord(customer_id="guest-1", category="user_reported_fact", field=field, value=value,
                           content=f"{field}: {value}", quote="words", source="loop_model")


class ReportedFactTests(unittest.TestCase):
    def test_a_value_from_the_chat_wins_and_is_no_longer_unknown(self):
        profile, unknown = apply_reported_facts(PROFILE, {"porosity", "texture_type"}, [_fact("porosity", "Low")])
        self.assertEqual(profile.porosity, "low")
        self.assertEqual(unknown, {"texture_type"})

    def test_the_newest_fact_wins(self):
        profile, _ = apply_reported_facts(PROFILE, set(), [_fact("texture_type", "4a"), _fact("texture_type", "4C")])
        self.assertEqual((profile.texture_type, profile.texture_label), ("4C", "Type 4C"))

    def test_a_value_that_the_rules_do_not_know_changes_nothing(self):
        profile, unknown = apply_reported_facts(PROFILE, {"porosity"}, [_fact("porosity", "very thirsty")])
        self.assertEqual((profile.porosity, unknown), ("medium", {"porosity"}))

    def test_other_facts_change_nothing(self):
        profile, _ = apply_reported_facts(PROFILE, set(), [_fact("products_used", "shea butter")])
        self.assertEqual(profile, PROFILE)
