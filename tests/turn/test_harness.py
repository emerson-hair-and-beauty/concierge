"""The harness: it opens a turn, and it saves the situation records of a turn.

app/chat/turn/harness.py. The database is replaced by a fake, so nothing is saved.
"""
import asyncio
import unittest
from unittest.mock import patch

from app.chat.models import (
    EnvironmentalContext, Guess, Product, ProfileState, ReportedFact, SessionSignal, SituationRecord, TurnContext,
)
from app.chat.situation import write
from app.chat.turn import harness


class FakeDatabase:
    def __init__(self, rows):
        self.rows = rows
        self.saved = []

    def get_chat_history(self, session_id, limit=10):
        return list(self.rows)

    def append_chat_message(self, session_id, role, content, user_id=None):
        self.saved.append((role, content))


def _open_turn(session_id: str, rows: list, message: str):
    db = FakeDatabase(rows)
    with patch.object(harness, "get_db", lambda: db):
        messages = asyncio.run(harness.open_turn("u1", session_id, message))
    return messages, db


class OpenTurnTests(unittest.TestCase):
    def test_the_first_message_of_a_new_chat_is_sent_once(self):
        # Until 4 December 2026, the first message of every new chat reached the models twice.
        messages, db = _open_turn("harness-new-chat", [], "My hair feels coated.")
        self.assertEqual(messages, [{"role": "user", "content": "My hair feels coated."}])
        self.assertEqual(db.saved, [("user", "My hair feels coated.")])

    def test_after_a_restart_the_saved_messages_come_first(self):
        # A cold process reads the chat back from chat_messages. The new message
        # must follow the saved ones once, not twice.
        rows = [{"role": "user", "message": "Hi"}, {"role": "assistant", "message": "Hello! How is your hair?"}]
        messages, _ = _open_turn("harness-after-restart", rows, "It feels dry.")
        self.assertEqual(messages, [
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello! How is your hair?"},
            {"role": "user", "content": "It feels dry."},
        ])


PROFILE = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")
MESSAGES = [
    {"role": "user", "content": "My hair feels waxy and coated."},
    {"role": "assistant", "content": "Have you clarified recently?"},
    {"role": "user", "content": "Actually I never clarified, I only co-wash."},
]
CTX = TurnContext("guest-1", "chat-1", MESSAGES, PROFILE, EnvironmentalContext(), execution_id="turn-1")


def _earlier(field: str, quote: str, record_id: str) -> SituationRecord:
    return SituationRecord(customer_id="guest-1", category="observation", field=field, value=True,
                           content=f"The signal detector set {field} to true.", quote=quote,
                           source="detect_signals", id=record_id)


def _saved(save) -> tuple:
    """Run one harness save, wait for its background tasks, and return what it wrote."""
    added, superseded = [], []

    async def run():
        save()
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        await asyncio.gather(*others)

    with patch.object(write, "add_records", added.extend), \
         patch.object(write, "supersede_records", lambda old_ids, record: superseded.append((old_ids, record))):
        asyncio.run(run())
    return added, superseded


class RememberObservationsTests(unittest.TestCase):
    def test_saves_a_label_with_the_guest_words(self):
        added, _ = _saved(lambda: harness.remember_observations(
            CTX, SessionSignal(coated_feel=True), {"coated_feel": "waxy and coated"}, {}, []))
        self.assertEqual([(r.field, r.value, r.quote, r.execution_id) for r in added],
                         [("coated_feel", True, "waxy and coated", "turn-1")])

    def test_skips_a_quote_that_the_guest_did_not_say(self):
        # The assistant's words are not the guest's words.
        added, _ = _saved(lambda: harness.remember_observations(
            CTX, SessionSignal(clarified_recently=True), {"clarified_recently": "Have you clarified recently?"}, {}, []))
        self.assertEqual(added, [])

    def test_skips_a_label_that_is_off(self):
        added, _ = _saved(lambda: harness.remember_observations(
            CTX, SessionSignal(), {"coated_feel": "waxy and coated"}, {}, []))
        self.assertEqual(added, [])

    def test_saves_the_same_words_once(self):
        # The detector reads each message on about 5 turns.
        earlier = _earlier("coated_feel", "Waxy and coated.", "r1")
        added, superseded = _saved(lambda: harness.remember_observations(
            CTX, SessionSignal(coated_feel=True), {"coated_feel": "waxy and coated"}, {}, [earlier]))
        self.assertEqual((added, superseded), ([], []))

    def test_a_correction_replaces_the_earlier_label(self):
        earlier = _earlier("clarified_recently", "I clarified last week", "r1")
        added, superseded = _saved(lambda: harness.remember_observations(
            CTX, SessionSignal(), {}, {"clarified_recently": "I never clarified"}, [earlier]))
        self.assertEqual(added, [])
        self.assertEqual(len(superseded), 1)
        old_ids, record = superseded[0]
        self.assertEqual(old_ids, ["r1"])
        self.assertEqual((record.field, record.value, record.quote), ("clarified_recently", False, "I never clarified"))


class RememberAdviceTests(unittest.TestCase):
    def test_saves_the_advice_and_the_products_that_the_reply_named(self):
        product = Product(id="p1", metadata={"name": "Curl Detox Clarifying Shampoo"})
        added, _ = _saved(lambda: harness.remember_advice(CTX, "reset_first", [product]))
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0].category, "advice")
        self.assertEqual(added[0].value, {"decision_state": "reset_first", "product_ids": ["p1"]})
        self.assertEqual(added[0].content, "The concierge advised reset_first, and named Curl Detox Clarifying Shampoo.")

    def test_a_turn_without_a_decision_saves_nothing(self):
        added, _ = _saved(lambda: harness.remember_advice(CTX, None, []))
        self.assertEqual(added, [])


class SaveObservationsNowTests(unittest.TestCase):
    def test_the_loop_gets_the_records_after_the_saves(self):
        # The loop waits for the saves, so a guess of this turn can rest on this turn's labels.
        earlier = _earlier("clarified_recently", "I clarified last week", "r1")
        other = _earlier("hold_loss", "my curls drop", "r2")

        def fake_supersede(old_ids, record):
            return [record.model_copy(update={"id": "r3"})]

        with patch.object(write, "supersede_records", fake_supersede):
            records = asyncio.run(harness.save_observations_now(
                CTX, SessionSignal(), {}, {"clarified_recently": "I never clarified"}, [earlier, other]))
        self.assertEqual([(r.id, r.field, r.value) for r in records],
                         [("r2", "hold_loss", True), ("r3", "clarified_recently", False)])


def _guesses_saved(guesses, records) -> list:
    replaced = []

    async def run():
        harness.remember_guesses(CTX, guesses, records)
        await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()])

    with patch.object(write, "replace_records", lambda old_ids, new: replaced.append((old_ids, new))):
        asyncio.run(run())
    return replaced


class RememberGuessesTests(unittest.TestCase):
    def test_the_guesses_replace_the_guesses_of_the_turn_before(self):
        old_guess = SituationRecord(customer_id="guest-1", category="hypothesis", content="Guess: old",
                                    source="loop_model", id="g1")
        records = [_earlier("coated_feel", "waxy and coated", "r1"), old_guess]
        guess = Guess(cause="buildup from heavy butters", decision_state="reset_first", based_on=["R1", "R7"])
        [(old_ids, new)] = _guesses_saved([guess], records)
        self.assertEqual(old_ids, ["g1"])
        self.assertEqual(len(new), 1)
        # R1 is the coated_feel record. R7 is not a record of the guest, so it is dropped.
        self.assertEqual((new[0].category, new[0].source, new[0].based_on), ("hypothesis", "loop_model", ["r1"]))
        self.assertEqual(new[0].content, "Guess: buildup from heavy butters (decision state reset_first)")

    def test_a_turn_without_guesses_keeps_the_old_ones(self):
        self.assertEqual(_guesses_saved([], [_earlier("coated_feel", "waxy", "r1")]), [])


class RememberFactsTests(unittest.TestCase):
    def test_saves_a_fact_with_the_guest_words(self):
        fact = ReportedFact(field="products_used", value="co-wash only", quote="I only co-wash")
        added, _ = _saved(lambda: harness.remember_facts(CTX, [fact], []))
        self.assertEqual([(r.category, r.field, r.value, r.quote, r.source) for r in added],
                         [("user_reported_fact", "products_used", "co-wash only", "I only co-wash", "loop_model")])

    def test_skips_a_fact_that_the_guest_did_not_say(self):
        fact = ReportedFact(field="porosity", value="low", quote="my hair is low porosity")
        added, superseded = _saved(lambda: harness.remember_facts(CTX, [fact], []))
        self.assertEqual((added, superseded), ([], []))

    def test_a_new_value_replaces_the_old_one_and_the_same_value_is_saved_once(self):
        old = SituationRecord(customer_id="guest-1", category="user_reported_fact", field="products_used",
                              value="shea butter", content="", quote="shea butter", source="loop_model", id="f1")
        same = ReportedFact(field="products_used", value="Shea butter", quote="I only co-wash")
        new = ReportedFact(field="products_used", value="co-wash only", quote="I only co-wash")
        self.assertEqual(_saved(lambda: harness.remember_facts(CTX, [same], [old])), ([], []))
        _, superseded = _saved(lambda: harness.remember_facts(CTX, [new], [old]))
        self.assertEqual([(ids, r.value) for ids, r in superseded], [(["f1"], "co-wash only")])
