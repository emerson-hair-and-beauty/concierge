"""The harness: it opens a turn, and it saves the situation records of a turn.

app/chat/turn/harness.py. The database is replaced by a fake, so nothing is saved.
"""
import asyncio
import contextlib
import io
import unittest
from unittest.mock import patch

from app.chat.models import (
    EnvironmentalContext, Guess, Product, ProfileState, ReportedFact, SessionSignal, SituationRecord, TurnContext,
)
from app.chat.situation import write
from app.chat.turn import harness
from app.core import database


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


def _said(messages: list) -> list:
    return [(m["role"], m["content"]) for m in messages]


class OpenTurnTests(unittest.TestCase):
    def test_the_first_message_of_a_new_chat_is_sent_once(self):
        # Until 4 December 2026, the first message of every new chat reached the models twice.
        messages, db = _open_turn("harness-new-chat", [], "My hair feels coated.")
        self.assertEqual(_said(messages), [("user", "My hair feels coated.")])
        self.assertEqual(db.saved, [("user", "My hair feels coated.")])

    def test_after_a_restart_the_saved_messages_come_first(self):
        # A cold process reads the chat back from chat_messages. The new message
        # must follow the saved ones once, not twice.
        rows = [{"role": "user", "message": "Hi"}, {"role": "assistant", "message": "Hello! How is your hair?"}]
        messages, _ = _open_turn("harness-after-restart", rows, "It feels dry.")
        self.assertEqual(_said(messages), [
            ("user", "Hi"),
            ("assistant", "Hello! How is your hair?"),
            ("user", "It feels dry."),
        ])

    def test_each_message_keeps_its_time(self):
        # The models see a break in the chat only when each message has its time (29 December 2026).
        rows = [{"role": "user", "message": "Hi", "at": "2026-12-14T11:20:26+00:00"},
                {"role": "assistant", "message": "Hello! How is your hair?", "at": "2026-12-14T11:20:30+00:00"}]
        messages, _ = _open_turn("harness-times", rows, "It feels dry.")
        self.assertEqual([m["at"] for m in messages[:2]], ["2026-12-14T11:20:26+00:00", "2026-12-14T11:20:30+00:00"])
        self.assertGreater(messages[2]["at"], "2026-12-29", "the new message gets the time of now")
        # The next turn of the same process reads the times from memory.
        with patch.object(harness, "get_db", lambda: FakeDatabase([])):
            self.assertEqual([m["at"] for m in harness.load_chat("harness-times")], [m["at"] for m in messages])


class _ChatMessagesTable:
    """chat_messages with a real order and limit, so a test sees which messages a restart reads."""

    def __init__(self, rows):
        self.rows, self.column, self.desc, self.count = rows, None, False, None

    def table(self, name):
        return self

    def select(self, *columns):
        return self

    def eq(self, column, value):
        return self

    def order(self, column, desc=False):
        self.column, self.desc = column, desc
        return self

    def limit(self, count):
        self.count = count
        return self

    def execute(self):
        rows = sorted(self.rows, key=lambda row: row[self.column], reverse=self.desc)[:self.count]
        return type("Response", (), {"data": rows})()


class ChatHistoryReadTests(unittest.TestCase):
    def test_a_restart_reads_the_newest_messages_oldest_first_with_their_times(self):
        # Until 29 December 2026 a restart read the oldest messages of a long chat, and lost the newest.
        rows = [{"role": "user" if n % 2 == 0 else "assistant", "content": f"message {n}",
                 "created_at": f"2026-12-14T11:{n:02d}:00+00:00"} for n in range(12)]
        with patch.object(database, "get_supabase", lambda: _ChatMessagesTable(rows)), \
             contextlib.redirect_stdout(io.StringIO()):
            history = database.DatabaseService().get_chat_history("chat-1", limit=10)
        self.assertEqual([m["message"] for m in history], [f"message {n}" for n in range(2, 12)])
        self.assertEqual(history[-1]["at"], "2026-12-14T11:11:00+00:00")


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


class StreamTurnAlertTests(unittest.TestCase):
    """Step 5: harness.stream_turn runs chat_alerts for both engines after signals are known."""

    def _run_stream(self, engine_fn, engine_name="fixed", metadata=None, alert_side_effect=None,
                    leave_at_first_alert=False):
        import json
        from app.tracking.alerts import alert_service, chat_alerts

        metadata_calls = []
        logged_alerts = []

        class StubDB(FakeDatabase):
            def get_user_metadata(self, user_id):
                metadata_calls.append(user_id)
                return dict(metadata or {})

        db = StubDB([])
        saved_turns = []

        async def collect():
            events = []
            stream = harness.stream_turn(
                "u-alert", f"sess-{engine_name}", MESSAGES, engine=engine_fn, engine_name=engine_name,
            )
            async for line in stream:
                events.append(json.loads(line))
                if leave_at_first_alert and events[-1].get("type") == "alert":
                    break   # the guest closes the page
            await stream.aclose()
            await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()])
            return events

        alert_patches = [
            patch.object(alert_service, "filter_unsent", lambda user_id, alerts: alerts),
            patch.object(alert_service, "log_sent", lambda user_id, alert: logged_alerts.append(alert.alert_type)),
        ]
        if alert_side_effect is not None:
            alert_patches = [patch.object(chat_alerts, "process_alerts", side_effect=alert_side_effect)]

        with patch.object(harness, "get_db", lambda: db), \
             patch.object(harness, "save_turn_in_background", saved_turns.append), \
             alert_patches[0], \
             (alert_patches[1] if len(alert_patches) > 1 else patch.object(alert_service, "log_sent", lambda *a: None)):
            events = asyncio.run(collect())

        return events, db, saved_turns, metadata_calls, logged_alerts

    def test_both_engines_emit_alerts_and_record_them_without_duplicate_metadata_read(self):
        import json

        async def fake_engine(ctx, recorder):
            recorder.note("detect_signals", {"signals": {"buildup_present": True}, "intent": {}})
            yield json.dumps({"type": "content", "content": "Start with a clarifying wash."}) + "\n"

        for engine_name in ("fixed", "loop"):
            with self.subTest(engine=engine_name):
                events, db, saved_turns, metadata_calls, logged_alerts = self._run_stream(
                    fake_engine,
                    engine_name=engine_name,
                    metadata={"location": "Dubai, UAE"},
                )
                self.assertEqual(metadata_calls, ["u-alert"])
                self.assertEqual(db.saved, [("assistant", "Start with a clarifying wash.")])
                # The chat does not look up the weather, so no weather alert comes from a turn.
                self.assertEqual(set(logged_alerts), {"buildup_filtration_check", "hard_water_cleansing"})

                alert_events = [e for e in events if e.get("type") == "alert"]
                self.assertEqual(
                    {e["alert_type"] for e in alert_events},
                    {"buildup_filtration_check", "hard_water_cleansing"},
                )

                self.assertEqual(len(saved_turns), 1)
                recorded_alerts = [a["output"] for a in saved_turns[0]["actions"] if a["action_type"] == "alert"]
                self.assertEqual(
                    {a["alert_type"] for a in recorded_alerts},
                    {"buildup_filtration_check", "hard_water_cleansing"},
                )
                for item in recorded_alerts:
                    self.assertNotIn("message", item)

    def test_a_guest_with_a_water_filter_gets_no_hard_water_alert(self):
        """On 11 December 2026 a guest with a water filter got the hard water alert."""
        import json

        async def fake_engine(ctx, recorder):
            recorder.note("detect_signals", {"signals": {"buildup_present": True}, "intent": {}})
            yield json.dumps({"type": "content", "content": "Start with a clarifying wash."}) + "\n"

        for answer, expected in (
            ("Yes, I have filtration", {"buildup_filtration_check"}),
            ("No filtration", {"buildup_filtration_check", "hard_water_cleansing"}),
        ):
            with self.subTest(has_filtration=answer):
                events, _, _, _, logged_alerts = self._run_stream(
                    fake_engine, metadata={"location": "Dubai, UAE", "has_filtration": answer},
                )
                self.assertEqual(set(logged_alerts), expected)
                self.assertEqual({e["alert_type"] for e in events if e.get("type") == "alert"}, expected)

    def test_the_turn_record_saves_when_the_guest_leaves_during_the_alerts(self):
        import json

        async def fake_engine(ctx, recorder):
            recorder.note("detect_signals", {"signals": {"buildup_present": True}, "intent": {}})
            yield json.dumps({"type": "content", "content": "Start with a clarifying wash."}) + "\n"

        events, _, saved_turns, _, _ = self._run_stream(
            fake_engine, metadata={"location": "UAE"}, leave_at_first_alert=True,
        )
        self.assertEqual([e["type"] for e in events], ["content", "alert"])
        self.assertEqual(len(saved_turns), 1)
        recorded = [a["output"]["alert_type"] for a in saved_turns[0]["actions"] if a["action_type"] == "alert"]
        self.assertEqual(len(recorded), 1)

    def test_fallback_uses_the_latest_signal_snapshot(self):
        import json

        async def fallback_engine(ctx, recorder):
            # Loop ran first with no signals, then fell back to fixed plan which detected coated_feel.
            recorder.note("detect_signals", {"signals": {"coated_feel": False}, "intent": {}})
            recorder.note("fallback", "the time limit")
            recorder.note("detect_signals", {"signals": {"coated_feel": True}, "intent": {}})
            yield json.dumps({"type": "content", "content": "Clarify first."}) + "\n"

        events, _, _, _, _ = self._run_stream(fallback_engine, engine_name="loop")
        alert_events = [e for e in events if e.get("type") == "alert"]
        self.assertEqual([e["alert_type"] for e in alert_events], ["coated_clarify"])

    def test_alert_failure_never_breaks_the_reply(self):
        import json

        async def fake_engine(ctx, recorder):
            recorder.note("detect_signals", {"signals": {"buildup_present": True}, "intent": {}})
            yield json.dumps({"type": "content", "content": "Your reply is safe."}) + "\n"

        events, db, saved_turns, _, _ = self._run_stream(
            fake_engine,
            metadata={"location": "UAE"},
            alert_side_effect=RuntimeError("alert_log unreachable"),
        )
        self.assertEqual([e["type"] for e in events], ["content"])
        self.assertEqual(db.saved, [("assistant", "Your reply is safe.")])
        self.assertEqual(saved_turns[0]["status"], "completed")


class StreamTurnVoiceCheckTests(unittest.TestCase):
    """Section 4.5: harness.stream_turn runs word checks on every final reply and logs the result."""

    def _run_reply(self, event_payload):
        import json

        class StubDB(FakeDatabase):
            def get_user_metadata(self, user_id):
                return {}

        db = StubDB([])
        saved_turns = []

        async def fake_engine(ctx, recorder):
            yield json.dumps(event_payload) + "\n"

        async def collect():
            async for _ in harness.stream_turn("u-voice", "sess-voice", MESSAGES, engine=fake_engine):
                pass
            await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()])

        with patch.object(harness, "get_db", lambda: db), \
             patch.object(harness, "save_turn_in_background", saved_turns.append):
            asyncio.run(collect())
        return saved_turns[0]

    def test_clean_reply_logs_clean_voice_check(self):
        record = self._run_reply({
            "type": "content",
            "content": "Start with a clarifying wash to lift buildup from low-porosity strands.",
        })
        checks = [a["output"] for a in record["actions"] if a["action_type"] == "voice_check"]
        self.assertEqual(checks, [{"clean": True, "violations": []}])

    def test_advice_reply_logs_dash_and_banned_word_violations(self):
        record = self._run_reply({
            "type": "content",
            "content": "Start with a detox wash—this amazing cleanser clears the barrier.",
        })
        [check_out] = [a["output"] for a in record["actions"] if a["action_type"] == "voice_check"]
        self.assertFalse(check_out["clean"])
        self.assertEqual(
            check_out["violations"],
            [
                {"category": "dash", "found": ["—"]},
                {"category": "banned_word", "found": ["amazing"]},
            ],
        )

    def test_clarification_question_also_runs_voice_check(self):
        record = self._run_reply({
            "type": "clarification",
            "content": {
                "question": "You said your curls feel coated – when did you last clarify?",
                "options": [{"label": "This week", "signal_hint": None}, {"label": "Never", "signal_hint": None}],
            },
        })
        [check_out] = [a["output"] for a in record["actions"] if a["action_type"] == "voice_check"]
        self.assertFalse(check_out["clean"])
        self.assertEqual(check_out["violations"], [{"category": "dash", "found": ["–"]}])


class ProfileCheckHarnessTests(unittest.TestCase):
    """Right after the profile builder, harness confirms the curl profile before calling the engine."""

    METADATA = {
        "texture": "Loose curls",
        "moisture_behaviour": "Mixed Porosity",
        "density": "Medium Density",
        "scalp": "Dry",
    }

    def _run_turn(self, session_id, messages, metadata=None, intake=None, summary_json=None):
        import json
        from app.chat.tools.summarize_profile import tool as summarize_profile

        engine_calls = []
        saved_turns = []
        summary_prompts = []
        added_intake = []

        class StubDB(FakeDatabase):
            def get_user_metadata(self, user_id):
                return dict(metadata if metadata is not None else {})

        db = StubDB([])

        async def fake_engine(ctx, recorder):
            engine_calls.append(list(ctx.messages))
            yield json.dumps({"type": "content", "content": "Engine handled the turn."}) + "\n"

        async def fake_summary_model(prompt, model=None):
            summary_prompts.append(prompt)
            return summary_json if summary_json is not None else {
                "summary": "You have loose curls with mixed porosity, medium density, and a dry scalp, and your main concern is frizz."
            }

        async def collect():
            events = []
            async for line in harness.stream_turn(
                "u-profile", session_id, messages, engine=fake_engine, engine_name="loop", intake=intake,
            ):
                events.append(json.loads(line))
            await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()])
            return events

        with patch.object(harness, "get_db", lambda: db), \
             patch.object(harness, "save_turn_in_background", saved_turns.append), \
             patch.object(harness.read, "get_active_records", lambda customer_id: []), \
             patch.object(write, "add_records", lambda records: added_intake.extend(records) or records), \
             patch.object(summarize_profile, "generate_json", fake_summary_model):
            events = asyncio.run(collect())

        return events, db, saved_turns[0], engine_calls, summary_prompts, added_intake

    def test_intake_turn_summarizes_profile_and_saves_non_question_status(self):
        from app.chat.turn.intake import Intake
        from app.core.behaviour.prompts.profile_summary import (
            PROFILE_CHANGED_OPTION,
            PROFILE_CONFIRM_OPTION,
            PROFILE_SUMMARY_QUESTION,
        )

        harness._chat_cache.pop("sess-summary-1", None)
        intake = Intake(concern="frizz", concern_label="Frizz & humidity", current_products="SheaMoisture Smoothie")
        first_messages = [{"role": "user", "content": "Here is my curl profile."}]

        events, db, record, engine_calls, summary_prompts, added_intake = self._run_turn(
            "sess-summary-1", first_messages, metadata=self.METADATA, intake=intake,
        )

        # Intake facts still save on Turn 1, while the engine waits for confirmation.
        self.assertEqual({r.field for r in added_intake}, {"main_concern", "products_used"})
        self.assertEqual(engine_calls, [])
        # Even when user_metadata lacks main_concern and current_products columns, intake supplies them.
        self.assertIn("Main concern: Frizz & humidity.", summary_prompts[0])
        self.assertIn("Current products: SheaMoisture Smoothie.", summary_prompts[0])

        self.assertEqual([e["type"] for e in events], ["status", "clarification"])
        clarification = events[-1]["content"]
        self.assertTrue(clarification["question"].endswith(f"\n\n{PROFILE_SUMMARY_QUESTION}"))
        self.assertEqual(
            [o["label"] for o in clarification["options"]],
            [PROFILE_CONFIRM_OPTION, PROFILE_CHANGED_OPTION],
        )
        self.assertEqual(record["status"], "profile_summary")
        self.assertEqual(
            [a["output"] for a in record["actions"] if a["action_type"] == "summarize_profile"],
            [{"source": "model"}],
        )
        self.assertEqual(db.saved, [("assistant", clarification["question"])])

    def test_confirming_or_changing_the_profile_routes_cleanly(self):
        from app.core.behaviour.prompts.profile_summary import (
            PROFILE_CHANGED_OPTION,
            PROFILE_CONFIRM_OPTION,
            PROFILE_SUMMARY_QUESTION,
            PROFILE_WHAT_CHANGED,
        )

        summary_msg = f"You have loose curls with mixed porosity.\n\n{PROFILE_SUMMARY_QUESTION}"

        # 1. Tapping "Yes, that's me" goes straight to the engine.
        confirmed_msgs = [
            {"role": "user", "content": "Here is my curl profile."},
            {"role": "assistant", "content": summary_msg},
            {"role": "user", "content": PROFILE_CONFIRM_OPTION},
        ]
        events, _, record, engine_calls, _, _ = self._run_turn(
            "sess-summary-yes", confirmed_msgs, metadata=self.METADATA,
        )
        self.assertEqual(len(engine_calls), 1)
        self.assertEqual(events[-1], {"type": "content", "content": "Engine handled the turn."})
        self.assertEqual(record["status"], "completed")

        # 2. Tapping "Something has changed" asks an open question without calling the engine.
        changed_msgs = [
            {"role": "user", "content": "Here is my curl profile."},
            {"role": "assistant", "content": summary_msg},
            {"role": "user", "content": PROFILE_CHANGED_OPTION},
        ]
        events, db, record, engine_calls, _, _ = self._run_turn(
            "sess-summary-changed", changed_msgs, metadata=self.METADATA,
        )
        self.assertEqual(engine_calls, [])
        self.assertEqual([e["type"] for e in events], ["clarification"])
        self.assertEqual(events[0]["content"], {"question": PROFILE_WHAT_CHANGED, "options": []})
        self.assertEqual(record["status"], "profile_summary")
        self.assertEqual(db.saved, [("assistant", PROFILE_WHAT_CHANGED)])

        # 3. Typing what changed on the next turn goes to the engine.
        typed_change_msgs = changed_msgs + [
            {"role": "assistant", "content": PROFILE_WHAT_CHANGED},
            {"role": "user", "content": "My scalp gets oily now."},
        ]
        events, _, record, engine_calls, _, _ = self._run_turn(
            "sess-summary-changed-next", typed_change_msgs, metadata=self.METADATA,
        )
        self.assertEqual(len(engine_calls), 1)
        self.assertEqual(record["status"], "completed")

    def test_empty_metadata_skips_profile_summary_and_runs_engine(self):
        from app.chat.turn.intake import Intake

        events, _, record, engine_calls, summary_prompts, _ = self._run_turn(
            "sess-summary-empty",
            [{"role": "user", "content": "Here is my curl profile."}],
            metadata={},
            intake=Intake(concern="frizz"),
        )
        self.assertEqual(summary_prompts, [])
        self.assertEqual(len(engine_calls), 1)
        self.assertEqual(events[-1]["type"], "content")
        self.assertEqual(record["status"], "completed")


class RememberProfileUpdatesTests(unittest.TestCase):
    """harness.remember_profile_updates keeps user_metadata and situation_records in sync."""

    def test_upserts_metadata_and_supersedes_older_reported_fact(self):
        old_fact = SituationRecord(
            customer_id="guest-1",
            category="user_reported_fact",
            field="porosity",
            value="high",
            content="porosity: high",
            quote="high porosity",
            source="loop_model",
            id="fact-old-porosity",
        )
        upserts = []
        superseded = []
        added = []

        async def run_save():
            harness.remember_profile_updates(
                CTX,
                {"moisture_behaviour": "Low Porosity", "scalp": "Oily"},
                [
                    {"field": "moisture_behaviour", "value": "Low Porosity", "quote": "never clarified"},
                    {"field": "scalp", "value": "Oily", "quote": "only co-wash"},
                ],
                [old_fact],
            )
            others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            await asyncio.gather(*others)

        with patch.object(write, "update_user_metadata", lambda uid, patch: upserts.append((uid, patch)) or True), \
             patch.object(write, "add_records", lambda recs: added.extend(recs) or recs), \
             patch.object(write, "supersede_records", lambda ids, rec: superseded.append((ids, rec)) or [rec]):
            asyncio.run(run_save())

        self.assertEqual(upserts, [("guest-1", {"moisture_behaviour": "Low Porosity", "scalp": "Oily"})])
        self.assertEqual([(ids, r.field, r.value, r.source) for ids, r in superseded], [
            (["fact-old-porosity"], "porosity", "low", "loop_model"),
        ])
        self.assertEqual([(r.field, r.value, r.source) for r in added], [
            ("scalp", "Oily", "loop_model"),
        ])

    def test_update_user_metadata_saves_only_the_changed_fields_in_one_upsert(self):
        calls = []

        class RecordingTable:
            def upsert(self, row, **kwargs):
                calls.append((dict(row), kwargs))
                return self

            def execute(self):
                return None

        class StubClient:
            def table(self, name):
                self.name = name
                return RecordingTable()

        with patch.object(write, "get_supabase", lambda: StubClient()):
            ok = write.update_user_metadata("guest-1", {"scalp": "Oily", "has_filtration": "Yes, I have filtration"})

        self.assertTrue(ok)
        self.assertEqual(calls, [(
            {"user_id": "guest-1", "scalp": "Oily", "has_filtration": "Yes, I have filtration"},
            {"on_conflict": "user_id"},
        )])
