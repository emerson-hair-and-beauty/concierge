"""The intake: the main concern and the products become facts of the chat.

app/chat/turn/intake.py, and the harness step that saves the facts
(app/chat/turn/harness.py, save_intake). Nothing is saved: the database is a fake.
"""
import asyncio
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.chat.models import EnvironmentalContext, ProfileState, SituationRecord, TurnContext
from app.chat.situation import read, write
from app.chat.turn import harness
from app.chat.turn.intake import (
    Intake,
    intake_facts,
    is_intake_turn,
    needs_first_intake_question,
    started_with_intake,
)

# The intake as the website sends it after the profile builder. It still sends
# the curl pattern and the porosity, which the intake ignores: user_metadata holds them.
BUILDER = Intake.model_validate({
    "hair_type": "Spring curls", "porosity": "Mixed Porosity",
    "concern": "frizz", "concern_label": "Frizz & humidity",
    "current_products": "sulfate-free shampoo + curl cream",
})


def _facts(intake: Intake) -> dict:
    return {fact.field: (fact.value, fact.content) for fact in intake_facts(intake)}


class IntakeFactTests(unittest.TestCase):
    def test_the_concern_and_the_products_give_one_fact_each(self):
        self.assertEqual(_facts(BUILDER), {
            "main_concern": ("frizz", "main concern: Frizz & humidity"),
            "products_used": ("sulfate-free shampoo + curl cream",
                              "products used now: sulfate-free shampoo + curl cream"),
        })

    def test_a_typed_concern_keeps_the_guest_words(self):
        self.assertEqual(_facts(Intake(concern="my ends snap")),
                         {"main_concern": ("my ends snap", "main concern: my ends snap")})

    def test_a_skip_saves_nothing(self):
        self.assertEqual(intake_facts(Intake(concern="not_sure", current_products="__skip__")), [])

    def test_an_answer_that_is_too_long_is_refused(self):
        # A 422 makes the website send the message again without the intake.
        with self.assertRaises(ValidationError):
            Intake(current_products="x" * 501)


PROFILE = ProfileState(texture_type="3C", texture_label="Spring curls", porosity="mixed", density="medium")
CTX = TurnContext("guest-1", "chat-1", [{"role": "user", "content": "Here is my curl profile."}], PROFILE,
                  EnvironmentalContext(), execution_id="turn-1")


def _save(intake: Intake, active: list) -> tuple:
    added, superseded = [], []
    with patch.object(read, "get_active_records", lambda customer_id: list(active)), \
         patch.object(write, "add_records", lambda records: added.extend(records) or records), \
         patch.object(write, "supersede_records",
                      lambda old_ids, record: superseded.append((old_ids, record)) or [record]):
        asyncio.run(harness.save_intake(CTX, intake))
    return added, superseded


class SaveIntakeTests(unittest.TestCase):
    def test_the_facts_are_saved_with_this_turn(self):
        added, _ = _save(BUILDER, [])
        self.assertEqual({(r.field, r.source, r.session_id, r.execution_id) for r in added}, {
            ("main_concern", "harness", "chat-1", "turn-1"), ("products_used", "harness", "chat-1", "turn-1"),
        })

    def test_each_fact_keeps_the_guest_answer_as_its_quote(self):
        # The database refuses a fact without a quote (situation_records_quote). Without
        # one, no intake fact was saved live, so the first reply could advise at once.
        added, _ = _save(BUILDER, [])
        self.assertEqual({r.field: r.quote for r in added}, {
            "main_concern": "Frizz & humidity", "products_used": "sulfate-free shampoo + curl cream",
        })

    def test_a_new_answer_replaces_the_fact_of_an_earlier_chat(self):
        old = SituationRecord(customer_id="guest-1", session_id="chat-0", category="user_reported_fact",
                              field="main_concern", value="dryness", content="main concern: dryness",
                              source="harness", id="f1")
        _, superseded = _save(Intake(concern="frizz"), [old])
        self.assertEqual([(ids, r.value) for ids, r in superseded], [(["f1"], "frizz")])

    def test_an_empty_intake_saves_nothing(self):
        self.assertEqual(_save(Intake(), []), ([], []))


class IntakeMarkTests(unittest.TestCase):
    FACT = SituationRecord(customer_id="guest-1", session_id="chat-0", execution_id="turn-0",
                           category="user_reported_fact", field="main_concern", value="frizz",
                           content="main concern: frizz", source="harness")

    def test_only_this_chat_counts_as_started_with_the_intake(self):
        self.assertTrue(started_with_intake([self.FACT], "chat-0"))
        self.assertFalse(started_with_intake([self.FACT], "chat-1"))
        self.assertFalse(started_with_intake([self.FACT.model_copy(update={"source": "loop_model"})], "chat-0"))

    def test_only_the_turn_of_the_intake_is_the_intake_turn(self):
        self.assertTrue(is_intake_turn([self.FACT], "turn-0"))
        self.assertFalse(is_intake_turn([self.FACT], "turn-1"))

    def test_the_first_engine_turn_after_the_profile_check_needs_one_question(self):
        # Turn 0 ran the profile summary; Turn 1 is the engine's first turn in chat-0.
        self.assertTrue(needs_first_intake_question([self.FACT], "chat-0", questions_in_a_row=0,
                                                    prior_decision_states=set()))
        # Once the engine asked its 1 question, or already gave advice in this chat, must_ask is off.
        self.assertFalse(needs_first_intake_question([self.FACT], "chat-0", questions_in_a_row=1,
                                                     prior_decision_states=set()))
        self.assertFalse(needs_first_intake_question([self.FACT], "chat-0", questions_in_a_row=0,
                                                     prior_decision_states={"reset_first"}))
        advice = SituationRecord(customer_id="guest-1", session_id="chat-0", execution_id="turn-2",
                                 category="advice", field="decision_state", value={"decision_state": "reset_first"},
                                 content="The concierge advised reset_first.", source="harness")
        self.assertFalse(needs_first_intake_question([self.FACT, advice], "chat-0", questions_in_a_row=0,
                                                     prior_decision_states=set()))
        # A later chat without the builder is not forced to ask.
        self.assertFalse(needs_first_intake_question([self.FACT], "chat-1", questions_in_a_row=0,
                                                     prior_decision_states=set()))
