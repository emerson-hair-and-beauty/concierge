"""The intake: the chip answers become facts that the profile rules and the loop can use.

app/chat/turn/intake.py, and the harness step that saves the facts
(app/chat/turn/harness.py, apply_intake). Nothing is saved: the database is a fake.
"""
import asyncio
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.chat.models import EnvironmentalContext, ProfileState, SituationRecord, TurnContext
from app.chat.situation import read, write
from app.chat.turn import harness
from app.chat.turn.intake import Intake, intake_facts, started_with_intake

# The intake as useAdvisorChat.js sends it after four chip taps.
CHIPS = Intake(
    hair_type="spring_curls", hair_type_label="Springy curls (3B–3C)",
    porosity="mixed", porosity_label="Mixed — dry ends, different roots",
    concern="frizz", concern_label="Frizz & humidity",
    current_products="sulfate-free shampoo + curl cream",
)


def _facts(intake: Intake) -> dict:
    return {fact.field: (fact.value, fact.content) for fact in intake_facts(intake)}


class IntakeFactTests(unittest.TestCase):
    def test_each_chip_gives_one_fact(self):
        self.assertEqual(_facts(CHIPS), {
            "texture_type": ("3C", "curl pattern: Springy curls (3B–3C); the routine rules use 3C"),
            "porosity": ("medium", "porosity: Mixed — dry ends, different roots; the routine rules use medium"),
            "main_concern": ("frizz", "main concern: Frizz & humidity"),
            "products_used": ("sulfate-free shampoo + curl cream",
                              "products used now: sulfate-free shampoo + curl cream"),
        })

    def test_each_curl_chip_gets_its_own_curl_type(self):
        codes = {chip: _facts(Intake(hair_type=chip))["texture_type"][0]
                 for chip in ("wavy", "loose_curls", "spring_curls", "tight_coils")}
        self.assertEqual(codes, {"wavy": "2B", "loose_curls": "3A", "spring_curls": "3C", "tight_coils": "4B"})

    def test_a_typed_curl_type_is_read(self):
        self.assertEqual(_facts(Intake(hair_type="type 4a"))["texture_type"][0], "4A")

    def test_typed_words_stay_a_fact_without_a_rules_value(self):
        # The profile rules skip a value that they do not know. The loop still reads the words.
        self.assertEqual(_facts(Intake(porosity="it dries really fast")),
                         {"porosity": ("it dries really fast", "porosity: it dries really fast")})

    def test_not_sure_and_skip_save_nothing(self):
        self.assertEqual(intake_facts(Intake(porosity="not_sure", current_products="__skip__")), [])

    def test_an_answer_that_is_too_long_is_refused(self):
        # A 422 makes the website send the message again without the intake.
        with self.assertRaises(ValidationError):
            Intake(current_products="x" * 501)


PROFILE = ProfileState(texture_type="3B", texture_label="Unspecified", porosity="medium", density="medium")
CTX = TurnContext("guest-1", "chat-1", [{"role": "user", "content": "Curl pattern: Springy curls."}], PROFILE,
                  EnvironmentalContext(), unknown_profile_fields={"texture_type", "porosity", "density"},
                  execution_id="turn-1")


def _apply(intake: Intake, active: list) -> tuple:
    added, superseded = [], []
    with patch.object(read, "get_active_records", lambda customer_id: list(active)), \
         patch.object(write, "add_records", lambda records: added.extend(records) or records), \
         patch.object(write, "supersede_records",
                      lambda old_ids, record: superseded.append((old_ids, record)) or [record]):
        ctx = asyncio.run(harness.apply_intake(CTX, intake))
    return ctx, added, superseded


class ApplyIntakeTests(unittest.TestCase):
    def test_the_facts_are_saved_and_the_profile_uses_them(self):
        ctx, added, _ = _apply(CHIPS, [])
        self.assertEqual({(r.field, r.source, r.session_id) for r in added}, {
            ("texture_type", "harness", "chat-1"), ("porosity", "harness", "chat-1"),
            ("main_concern", "harness", "chat-1"), ("products_used", "harness", "chat-1"),
        })
        self.assertEqual((ctx.profile.texture_type, ctx.profile.texture_label, ctx.profile.porosity),
                         ("3C", "Type 3C", "medium"))
        self.assertEqual(ctx.unknown_profile_fields, {"density"})

    def test_a_new_answer_replaces_the_fact_of_an_earlier_chat(self):
        old = SituationRecord(customer_id="guest-1", session_id="chat-0", category="user_reported_fact",
                              field="porosity", value="low", content="porosity: low", source="loop_model", id="f1")
        _, _, superseded = _apply(Intake(porosity="high"), [old])
        self.assertEqual([(ids, r.value) for ids, r in superseded], [(["f1"], "high")])

    def test_an_empty_intake_changes_nothing(self):
        ctx, added, superseded = _apply(Intake(porosity="not_sure"), [])
        self.assertIs(ctx, CTX)
        self.assertEqual((added, superseded), ([], []))

    def test_only_this_chat_counts_as_started_with_the_intake(self):
        fact = SituationRecord(customer_id="guest-1", session_id="chat-0", category="user_reported_fact",
                               field="porosity", value="low", content="porosity: low", source="harness")
        self.assertTrue(started_with_intake([fact], "chat-0"))
        self.assertFalse(started_with_intake([fact], "chat-1"))
        self.assertFalse(started_with_intake([fact.model_copy(update={"source": "loop_model"})], "chat-0"))
