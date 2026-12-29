"""The loop: the model calls the tools, and code keeps the limits.

app/chat/turn/loop.py and loop_calls.py. The loop model is a fake that returns
a fixed list of tool calls. The detectors, the writer, the product search and
the database are fakes too, and the fixed plan is a fake that only marks that
it took the turn. No model, database or network is called.
"""
import asyncio
import contextlib
import copy
import io
import itertools
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, TurnContext
from app.chat.situation import read, write
from app.chat.tools.compose_response import response_composer
from app.chat.knowledge.routine_steps import ROUTINE_STEPS
from app.chat.tools.detect_signals import intent_detector, signal_detector
from app.chat.tools.retrieve_evidence import tool as retrieve_evidence
from app.chat.tools.retrieve_evidence.reader import CheckedFinding, Evidence
from app.chat.tools.search_products import search, stock_check
from app.chat.models import JTEDeliveryPlan, Product, SessionIntent, SessionSignal
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload
from app.chat.turn import loop, loop_calls
from app.chat.turn.turn_record import TurnRecorder
from app.core.behaviour.prompts.loop import (
    LOOP_AFTER_BREAK,
    LOOP_CHOICE_DUE,
    LOOP_MUST_ADVISE,
    LOOP_NO_MORE_QUESTIONS,
    ROUTINE_CHOICE_QUESTION,
    ROUTINE_STEPS_ONLY_OPTION,
    ROUTINE_WITH_PRODUCTS_OPTION,
)
from app.core.behaviour.prompts.writer import WRITER_CTA_INSTRUCTIONS, WRITER_EXPOSURE_INSTRUCTIONS
from tests.fakes import FakeCatalogue, FakeDatabase

# The guest never gave the texture or the porosity, so the profile holds defaults.
PROFILE = ProfileState(texture_type="3B", texture_label="Unspecified", porosity="medium", density="medium")
UNKNOWN = {"texture_type", "porosity"}

CATALOGUE = [
    {"id": "p-detox", "score": 0.9, "content": "Curl Detox Clarifying Shampoo: lifts product residue.", "metadata": {
        "name": "Curl Detox Clarifying Shampoo", "brand": "Emerson Lab", "category": "Detox",
        "flags": [], "hold": "none", "sku": "EL-DTX-1"}},
    {"id": "p-gel", "score": 0.7, "content": "Strong Hold Curl Gel: a firm cast.", "metadata": {
        "name": "Strong Hold Curl Gel", "brand": "Emerson Lab", "category": "Styler",
        "flags": [], "hold": "strong", "sku": "EL-GEL-1"}},
]

INTENT = {"journey_state": "diagnosing", "intent_clarity": "high", "confidence_level": "unsure",
          "friction_score": "low", "emotional_state": "neutral", "reasoning": "names a problem"}
COATED = {"coated_feel": True, "confidence_score": 0.8, "evidence_quote": "waxy",
          "quotes": {"coated_feel": "my hair feels waxy"}}
NOTHING = {"confidence_score": 0.3}
MESSAGES = [{"role": "user", "content": "My hair feels waxy and I use shea butter every wash."}]
# A search needs the guest's own words that ask for products (Mrs Eve, 9 December 2026).
ASKED = "Which products should I use?"
PRODUCT_REQUEST = [{"role": "user", "content": f"{MESSAGES[0]['content']} {ASKED}"}]

HANDOVER = {"situation": "Waxy hair and shea butter every wash.", "acting_on": "buildup from heavy butters"}
GUESS = {"cause": "buildup from heavy butters", "decision_state": "reset_first", "based_on": ["R1"]}
QUESTION = {"mode": "ask", "lead_in": "You said your hair feels waxy.", "question": "Do you clarify?",
            "options": ["Yes, often", "No, never"], "guesses": [GUESS]}
ADVICE = {"mode": "advise", "handover": HANDOVER, "guesses": [GUESS]}

# What the fake evidence reader finds: one finding, from one of the two posts that it read.
EVIDENCE = Evidence(
    findings=[CheckedFinding(
        post_id="blog:curl-detox-guide", point="Heavy butters build up.", lines=[3], quote="heavy butters build up",
        guess="buildup from heavy butters", bearing="supports",
        url="https://www.emersonhairandbeauty.com/blogs/news/curl-detox-guide", date="2025-03-01",
    )],
    posts_read=["blog:curl-detox-guide", "blog:hair-porosity-curly-hair-routine"],
    not_covered=["how often to detox"],
)


def call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": json.dumps(arguments)}


async def _turn(script, signals=COATED, rows=None, model=None, messages=MESSAGES, detector=None) -> dict:
    """Run one loop turn. `script` gives the tool calls of each model step.

    `detector` replaces the fake signal detector's model call.
    """
    db = FakeDatabase("chat-1", rows or {})
    catalogue = FakeCatalogue(CATALOGUE)
    seen, prompts, tools_seen = [], [], []
    steps = iter(script)

    async def fake_model(model_messages, tools):
        seen.append(copy.deepcopy(model_messages))
        tools_seen.append([t["function"]["name"] for t in tools])
        calls = next(steps)
        return {"content": None, "usage": {},
                "tool_calls": [dict(c, id=f"call-{len(seen)}-{n}") for n, c in enumerate(calls)]}

    async def fake_generate_json(prompt, **model_options):
        if "Signal Definitions:" in prompt:
            return copy.deepcopy(signals)
        if "Signals to reason against:" in prompt:
            return {}
        return copy.deepcopy(INTENT)

    async def fake_stream(prompt, temperature=0.1):
        prompts.append(prompt)
        for part in ["Start with the ", "Curl Detox Clarifying Shampoo", " this week."]:
            yield {"type": "content", "content": part}
        yield {"type": "token_usage", "model": "fake-writer", "usage": {"prompt_tokens": 10}}

    async def fake_in_stock(products):
        return products

    async def fake_reader(question, guesses):
        return copy.deepcopy(EVIDENCE)

    async def fake_fixed_plan(ctx, recorder=None):
        yield json.dumps({"type": "fallback", "content": "the fixed plan took the turn"}) + "\n"

    ctx = TurnContext("guest-1", "chat-1", messages, PROFILE, EnvironmentalContext(),
                      unknown_profile_fields=set(UNKNOWN), execution_id="turn-1")
    recorder = TurnRecorder("guest-1", "chat-1", engine="loop")
    events = []
    with contextlib.ExitStack() as stack:
        for module in (read, write):
            stack.enter_context(patch.object(module, "get_supabase", lambda: db))
            stack.enter_context(patch.object(module, "get_secret_supabase", lambda: db))
        stack.enter_context(patch.object(loop, "call_with_tools", model or fake_model))
        stack.enter_context(patch.object(loop, "run_fixed_plan", fake_fixed_plan))
        stack.enter_context(patch.object(signal_detector, "generate_json", detector or fake_generate_json))
        stack.enter_context(patch.object(intent_detector, "generate_json", fake_generate_json))
        stack.enter_context(patch.object(response_composer, "stream_text", fake_stream))
        stack.enter_context(patch.object(search, "query_products", catalogue.query))
        stack.enter_context(patch.object(stock_check, "in_stock", fake_in_stock))
        stack.enter_context(patch.object(retrieve_evidence, "find_evidence", fake_reader))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        async for line in loop.run_loop(ctx, recorder):
            event = json.loads(line)
            recorder.observe(event)
            events.append(event)
        # Let the background saves finish.
        await asyncio.gather(*[t for t in asyncio.all_tasks() if t is not asyncio.current_task()])

    return {"events": events, "db": db, "seen": seen, "prompts": prompts, "record": recorder.finish(),
            "searches": catalogue.searches, "tools": tools_seen}


def run(script, **kwargs) -> dict:
    return asyncio.run(_turn(script, **kwargs))


def types(result: dict) -> list:
    return [e["type"] for e in result["events"]]


def traces(result: dict) -> list:
    return [(e["content"]["tool"], e["content"]["status"]) for e in result["events"] if e["type"] == "trace"]


def records(result: dict, category: str) -> list:
    return [r for r in result["db"].rows.get("situation_records", []) if r["category"] == category]


def notes(result: dict, action_type: str) -> list:
    return [a["output"] for a in result["record"]["actions"] if a["action_type"] == action_type]


class AdviceTurnTests(unittest.TestCase):
    """The model picks reset_first, searches, and advises."""

    @classmethod
    def setUpClass(cls):
        reply = dict(
            ADVICE,
            product_ids=["p-detox", "p-invented"],
            guesses=[dict(GUESS, based_on=["R1", "R9"])],
            facts=[
                {"field": "products_used", "value": "shea butter every wash", "quote": "I use shea butter every wash"},
                {"field": "porosity", "value": "low", "quote": "my hair is low porosity"},
            ],
        )
        cls.result = run([
            [call("build_strategy", decision_states=["reset_first"])],
            [call("search_products", asked_for_products=ASKED, steps=[
                {"step": "clarify", "need": "lift the residue"},
                {"step": "light_styler", "need": "light hold"},
            ])],
            [call("compose_response", **reply)],
        ], messages=PRODUCT_REQUEST)

    def test_the_events_come_in_order(self):
        kinds = types(self.result)
        self.assertEqual(kinds, [
            "status", "strategy", "delivery_plan", "trace", "trace", "trace", "thesis",
            "content", "content", "content", "token_usage", "products",
        ])
        # Only the initial status is sent, so internal tool steps stay hidden from guests.
        statuses = [e["content"] for e in self.result["events"] if e["type"] == "status"]
        self.assertEqual(statuses, ["Analysing your situation..."])
        self.assertEqual(traces(self.result), [
            ("build_strategy", "ok"), ("search_products", "ok"), ("compose_response", "ok"),
        ])
        strategy = next(e["content"] for e in self.result["events"] if e["type"] == "strategy")
        self.assertEqual(strategy["decision_state"], "reset_first")

    def test_the_model_reads_the_situation_from_before_this_turns_labels(self):
        first = self.result["seen"][0]
        self.assertIn("MRS EVE'S DECISION STATES", first[0]["content"])
        self.assertIn("FACTS THE SITUATION GIVES ARE KNOWN", first[0]["content"])
        self.assertNotIn("Every guest lives in the UAE", first[0]["content"])
        self.assertNotIn("hard water where they live: unknown", first[1]["content"])
        # The model does not wait for the detector (8 December 2026). It reads
        # the guest's words in the chat, not as this turn's label.
        self.assertNotIn("[R1]", first[1]["content"])
        self.assertNotIn('the guest: "my hair feels waxy"', first[1]["content"])
        self.assertIn("GUEST: My hair feels waxy", first[1]["content"])
        self.assertIn("- porosity: unknown", first[1]["content"])
        self.assertIn("QUESTIONS IN A ROW: the concierge asked 0.", first[1]["content"])
        # The second step reads the routine rules and the delivery plan of the first.
        observation = json.loads(self.result["seen"][1][-1]["content"])
        self.assertEqual(observation["decision_state"], "reset_first")
        self.assertIn("routine_rules", observation)
        self.assertIn("product_exposure", observation["delivery_plan"])

    def test_a_product_that_no_search_returned_is_dropped(self):
        cards = next(e["content"] for e in self.result["events"] if e["type"] == "products")
        self.assertEqual([c["id"] for c in cards], ["p-detox"])
        advice = records(self.result, "advice")
        self.assertEqual([r["value"]["product_ids"] for r in advice], [["p-detox"]])
        # The writer gets only the products that the model chose.
        self.assertIn("lifts product residue", self.result["prompts"][0])
        self.assertNotIn("a firm cast", self.result["prompts"][0])

    def test_a_guess_rests_only_on_records_that_the_model_saw(self):
        # The detector still saves this turn's label.
        observation = records(self.result, "observation")
        self.assertEqual([r["field"] for r in observation], ["coated_feel"])
        guesses = records(self.result, "hypothesis")
        self.assertEqual(len(guesses), 1)
        # The model saw no record: this turn's label came after it read the
        # situation. So R1 and R9 name no record, and only they are dropped.
        self.assertEqual(guesses[0]["based_on"], [])
        self.assertEqual(guesses[0]["source"], "loop_model")
        self.assertEqual(guesses[0]["value"], {"decision_state": "reset_first"})

    def test_a_fact_needs_the_guest_words(self):
        facts = records(self.result, "user_reported_fact")
        # The guest never said "my hair is low porosity", so that fact is not saved.
        self.assertEqual([(f["field"], f["value"]) for f in facts], [("products_used", "shea butter every wash")])

    def test_the_writer_gets_the_handover_and_the_defaults(self):
        prompt = self.result["prompts"][0]
        self.assertIn("THE CONCIERGE'S REASONING FOR THIS TURN", prompt)
        self.assertIn("The advice acts on: buildup from heavy butters", prompt)
        self.assertIn("porosity is not known; the routine rules used the default, medium", prompt)
        self.assertIn("texture type is not known", prompt)

    def test_the_old_tables_are_written_for_the_fixed_plan(self):
        writes = self.result["db"].writes
        self.assertIn("reset_first", [w[1].get("decision_state") for w in writes if w[0] == "decision_state_events"])
        self.assertIn("coated_feel", [w[1].get("signal_type") for w in writes if w[0] == "signal_events"])

    def test_the_turn_record_has_the_steps_and_the_engine_pick(self):
        self.assertEqual(self.result["record"]["engine"], "loop")
        self.assertEqual(notes(self.result, "engine_pick"), ["reset_first"])
        self.assertEqual(len(notes(self.result, "loop_model")), 3)
        self.assertEqual([n["tool"] for n in notes(self.result, "tool_call")],
                         ["build_strategy", "search_products", "compose_response"])

    def test_the_turn_record_has_the_decision_state(self):
        # As in the fixed plan, so scripts/replay/compare_engines.py reads both engines the same way.
        self.assertEqual([n["decision_state"] for n in notes(self.result, "build_strategy")], ["reset_first"])

    def test_the_blog_search_closes_when_the_turn_has_a_routine(self):
        # The blog checks the guesses and finds extra knowledge (owner, 9 December 2026).
        first, *after_the_routine = self.result["tools"]
        self.assertIn("retrieve_evidence", first)
        self.assertEqual(len(after_the_routine), 2)
        for tools in after_the_routine:
            self.assertNotIn("retrieve_evidence", tools)
            self.assertIn("compose_response", tools)

    def test_each_search_looks_only_in_its_step(self):
        # reset_first has first choices, so each step makes two searches: all products, and first choices.
        filters = [s["filter"] for s in self.result["searches"]]
        clarify = {"category": {"$in": ["Cleanser", "Detox"]}}
        styler = {"category": {"$in": ["Styler"]}}
        self.assertIn(clarify, filters)
        self.assertIn(styler, filters)
        self.assertTrue(any(f.get("$and", [None, None])[1] == clarify for f in filters if f))
        self.assertTrue(any(s["query"].startswith("Clarify lift the residue") for s in self.result["searches"]))

    def test_the_model_reads_each_step_with_its_first_choices(self):
        observations = [json.loads(m["content"]) for m in self.result["seen"][2] if m["role"] == "tool"]
        search_obs = next(o for o in observations if "steps" in o)
        searches = {s["step"]: s["products"] for s in search_obs["steps"]}
        self.assertEqual([(p["id"], p["first_choice"]) for p in searches["clarify"]], [("p-detox", True)])
        self.assertEqual([(p["id"], p["first_choice"]) for p in searches["light_styler"]], [("p-gel", False)])

    def test_the_writer_gets_the_chosen_products_by_step(self):
        prompt = self.result["prompts"][0]
        self.assertIn("grouped by routine step", prompt)
        self.assertIn("Clarify:\n- Curl Detox Clarifying Shampoo: lifts product residue.", prompt)
        # The model did not choose the gel, so its step is not in the reply.
        self.assertNotIn("Light styling:", prompt)
        self.assertIn("up to 3 for each step", prompt)


class AskTurnTests(unittest.TestCase):
    def test_a_question_ends_the_turn_after_one_step(self):
        result = run([[call("compose_response", **QUESTION)]])
        self.assertEqual(types(result), ["status", "trace", "thesis", "clarification"])
        clarification = result["events"][-1]["content"]
        # The guest gets the lead-in and the question in one message.
        self.assertEqual(clarification["question"], "You said your hair feels waxy. Do you clarify?")
        self.assertEqual([o["label"] for o in clarification["options"]], QUESTION["options"])
        self.assertEqual(len(records(result, "hypothesis")), 1)
        self.assertEqual(records(result, "advice"), [])
        self.assertNotIn("decision_state_events", [w[0] for w in result["db"].writes])
        # The model chose no strategy, so the record has no decision state.
        self.assertEqual(notes(result, "build_strategy"), [])

    def test_a_third_question_in_a_row_is_refused(self):
        asked = {"executions": [{"status": "clarification"}, {"status": "clarification"}]}
        result = run([
            [call("compose_response", **QUESTION)],
            [call("build_strategy", decision_states=["reset_first"])],
            [call("compose_response", **ADVICE)],
        ], rows=asked)
        # The chat has no routine and no routine choice yet, so the choice comes before the advice.
        self.assertIn(f"asked 2.{LOOP_NO_MORE_QUESTIONS}{LOOP_CHOICE_DUE}", result["seen"][0][1]["content"])
        self.assertEqual(traces(result)[0], ("compose_response", "refused"))
        self.assertIn("2 questions in a row", json.loads(result["seen"][1][-1]["content"])["error"])
        self.assertNotIn("clarification", types(result))
        self.assertIn("content", types(result))

    def test_a_chat_that_started_with_the_intake_asks_one_question(self):
        # The profile builder already asked the guest many questions (app/chat/turn/intake.py).
        rows = {
            "executions": [{"status": "clarification"}],
            "situation_records": [{
                "id": "f1", "customer_id": "guest-1", "category": "user_reported_fact", "field": "main_concern",
                "value": "frizz", "content": "main concern: Frizz & humidity", "source": "harness", "status": "active",
            }],
        }
        result = run([
            [call("compose_response", **QUESTION)],
            [call("build_strategy", decision_states=["reset_first"])],
            [call("compose_response", **ADVICE)],
        ], rows=rows)
        self.assertIn(f"asked 1.{LOOP_NO_MORE_QUESTIONS}{LOOP_CHOICE_DUE}", result["seen"][0][1]["content"])
        self.assertEqual(traces(result)[0], ("compose_response", "refused"))
        self.assertNotIn("clarification", types(result))

    def test_the_first_reply_after_the_intake_asks_before_it_advises(self):
        # The intake facts of this turn carry its execution id. A live reply that
        # advised at once felt like a form (owner, 8 December 2026).
        rows = {"situation_records": [{
            "id": "f1", "customer_id": "guest-1", "execution_id": "turn-1", "category": "user_reported_fact",
            "field": "main_concern", "value": "dryness", "content": "main concern: Dryness", "source": "harness",
            "status": "active",
        }]}
        result = run([
            [call("build_strategy", decision_states=["reset_first"])],
            [call("compose_response", **ADVICE)],
            [call("compose_response", **QUESTION)],
        ], rows=rows)
        self.assertIn("Ask one question on this turn", result["seen"][0][1]["content"])
        self.assertEqual(traces(result)[1], ("compose_response", "refused"))
        self.assertIn("first reply after the profile builder", json.loads(result["seen"][2][-1]["content"])["error"])
        self.assertEqual(types(result)[-1], "clarification")

    def test_after_the_profile_summary_turn_the_loop_still_asks_one_question_then_advises(self):
        # Turn 0 saved the intake facts and emitted the profile summary (status "profile_summary").
        # Turn 1 is the guest confirming "Yes, that's me": questions_in_a_row is 0 and must_ask is True.
        rows = {
            "executions": [{"status": "profile_summary"}],
            "situation_records": [{
                "id": "f1", "customer_id": "guest-1", "execution_id": "turn-0", "category": "user_reported_fact",
                "field": "main_concern", "value": "dryness", "content": "main concern: Dryness", "source": "harness",
                "status": "active",
            }],
        }
        result = run([
            [call("build_strategy", decision_states=["reset_first"])],
            [call("compose_response", **ADVICE)],
            [call("compose_response", **QUESTION)],
        ], rows=rows)
        self.assertIn("asked 0.", result["seen"][0][1]["content"])
        self.assertIn("Ask one question on this turn", result["seen"][0][1]["content"])
        self.assertEqual(traces(result)[1], ("compose_response", "refused"))
        self.assertEqual(types(result)[-1], "clarification")

        # Once advice has been delivered in this chat, a later follow-up turn is not forced to ask.
        follow_up_rows = {
            "executions": [{"status": "completed"}, {"status": "clarification"}, {"status": "profile_summary"}],
            "decision_state_events": [{"decision_state": "reset_first"}],
            "situation_records": rows["situation_records"],
        }
        follow_up = run([
            [call("build_strategy", decision_states=["balanced_routine_first"])],
            [call("compose_response", **ADVICE)],
        ], signals=NOTHING, rows=follow_up_rows)
        self.assertNotIn("Ask one question on this turn", follow_up["seen"][0][1]["content"])
        self.assertIn("content", types(follow_up))

    def test_a_question_without_a_lead_in_comes_back_to_the_model(self):
        # A bare question after the profile builder felt abrupt (owner, 9 December 2026).
        bare = {key: value for key, value in QUESTION.items() if key != "lead_in"}
        result = run([
            [call("compose_response", **bare)],
            [call("compose_response", **QUESTION)],
        ])
        self.assertEqual(traces(result)[0], ("compose_response", "error"))
        self.assertIn("ask needs a lead_in", json.loads(result["seen"][1][-1]["content"])["error"])
        self.assertEqual(result["events"][-1]["content"]["question"], "You said your hair feels waxy. Do you clarify?")


class BreakTests(unittest.TestCase):
    """A guest who comes back to a chat after a break (owner, 29 December 2026).

    The owner's chat ended on a question. 14 days later the owner answered it,
    and the reply treated the itchy scalp from before the break as today's fact.
    The chat started with the profile builder, so it allowed 1 question in a
    row, and the concierge could not ask if the scalp still itched.
    """

    ROWS = {
        # The newest turn first: the chat ended on a question.
        "executions": [{"status": "clarification"}, {"status": "completed"}, {"status": "routine_choice"},
                       {"status": "clarification"}, {"status": "profile_summary"}],
        "decision_state_events": [{"decision_state": "balanced_routine_first"}],
        "situation_records": [{
            "id": "f1", "customer_id": "guest-1", "execution_id": "turn-0", "category": "user_reported_fact",
            "field": "main_concern", "value": "scalp", "content": "main concern: Scalp care or buildup",
            "source": "harness", "status": "active",
        }],
    }
    BEFORE = [
        {"role": "user", "content": "An itchy, flaky, or uncomfortable scalp", "at": "2026-12-14T11:16:08+00:00"},
        {"role": "assistant", "content": "What do you like most about his hair?", "at": "2026-12-14T11:20:30+00:00"},
    ]
    AFTER = {"role": "user", "content": "I like the size and the bounce.", "at": "2026-12-29T07:31:13+00:00"}

    def test_after_a_break_the_model_sees_the_break_and_can_ask(self):
        result = run([[call("compose_response", **QUESTION)]], rows=self.ROWS, messages=self.BEFORE + [self.AFTER])
        turn_text = result["seen"][0][1]["content"]
        self.assertIn(f"TODAY: {datetime.now(timezone.utc).date().isoformat()}", turn_text)
        self.assertIn("CONCIERGE: What do you like most about his hair?\n(14 days later)\nGUEST: I like the size",
                      turn_text)
        self.assertIn(LOOP_AFTER_BREAK, turn_text)
        # The question from before the break does not count, so the question is not refused.
        self.assertIn("QUESTIONS IN A ROW: the concierge asked 0.", turn_text)
        self.assertNotIn(LOOP_MUST_ADVISE, turn_text)
        self.assertEqual(types(result)[-1], "clarification")

    def test_without_a_break_the_count_and_the_chat_do_not_change(self):
        same_sitting = dict(self.AFTER, at="2026-12-14T11:21:00+00:00")
        result = run([[call("build_strategy", decision_states=["balanced_routine_first"])],
                      [call("compose_response", **ADVICE)]],
                     signals=NOTHING, rows=self.ROWS, messages=self.BEFORE + [same_sitting])
        turn_text = result["seen"][0][1]["content"]
        self.assertIn("QUESTIONS IN A ROW: the concierge asked 1.", turn_text)
        self.assertIn(LOOP_MUST_ADVISE, turn_text)
        chat = turn_text.split("marks a break)\n")[1]
        self.assertEqual(chat.count("\n"), 2, f"only the three messages, no break line: {chat!r}")
        self.assertNotIn(LOOP_AFTER_BREAK, turn_text)


class RoutineChoiceTests(unittest.TestCase):
    """Products only when the guest wants them (Mrs Eve, 9 December 2026).

    Before the first routine of a chat, the concierge asks if the guest wants a
    routine with products or the steps only. A product search needs the guest's
    own words that ask for products.
    """

    LEAD_IN = "So the itch starts after wash day."
    CHOICE = {"mode": "offer_choice", "lead_in": LEAD_IN, "guesses": [GUESS]}

    @staticmethod
    def _after_the_choice(tap: str) -> list:
        return [
            {"role": "user", "content": "My scalp itches after wash day."},
            {"role": "assistant", "content": f"{RoutineChoiceTests.LEAD_IN} {ROUTINE_CHOICE_QUESTION}"},
            {"role": "user", "content": tap},
        ]

    def test_the_choice_has_mrs_eves_question_and_taps_after_the_lead_in(self):
        result = run([[call("compose_response", **self.CHOICE)]])
        clarification = result["events"][-1]
        self.assertEqual(clarification["type"], "clarification")
        self.assertEqual(clarification["content"]["question"], f"{self.LEAD_IN} {ROUTINE_CHOICE_QUESTION}")
        self.assertEqual([o["label"] for o in clarification["content"]["options"]],
                         [ROUTINE_WITH_PRODUCTS_OPTION, ROUTINE_STEPS_ONLY_OPTION])
        # Not a question of the diagnosis, so the count of questions in a row skips it.
        self.assertEqual(result["record"]["status"], read.ROUTINE_CHOICE_STATUS)
        self.assertEqual(records(result, "advice"), [])

    def test_the_first_reply_after_the_builder_asks_about_the_concern_first(self):
        rows = {"situation_records": [{
            "id": "f1", "customer_id": "guest-1", "execution_id": "turn-0", "category": "user_reported_fact",
            "field": "main_concern", "value": "dryness", "content": "main concern: Dryness", "source": "harness",
            "status": "active", "session_id": "chat-1",
        }]}
        result = run([
            [call("compose_response", **self.CHOICE)],
            [call("compose_response", **QUESTION)],
        ], rows=rows)
        self.assertEqual(traces(result)[0], ("compose_response", "refused"))
        self.assertIn("Ask one question about the concern first", json.loads(result["seen"][1][-1]["content"])["error"])
        self.assertEqual(result["events"][-1]["content"]["question"], "You said your hair feels waxy. Do you clarify?")

    def test_the_choice_comes_once_in_a_chat(self):
        result = run([
            [call("compose_response", **self.CHOICE)],
            [call("build_strategy", decision_states=["scalp_calm_first"])],
            [call("compose_response", **ADVICE)],
        ], messages=self._after_the_choice(ROUTINE_STEPS_ONLY_OPTION))
        self.assertEqual(traces(result)[0], ("compose_response", "refused"))
        self.assertIn("already had the routine choice", json.loads(result["seen"][1][-1]["content"])["error"])
        self.assertIn("content", types(result))

    def test_a_search_without_the_guests_request_is_refused_and_the_writer_names_no_product(self):
        result = run([
            [call("build_strategy", decision_states=["reset_first"])],
            [call("search_products", asked_for_products=ASKED, steps=[{"step": "clarify"}])],
            [call("compose_response", **ADVICE)],
        ])
        self.assertEqual(traces(result)[1], ("search_products", "refused"))
        refused = next(e["content"] for e in result["events"]
                       if e["type"] == "trace" and e["content"]["tool"] == "search_products")
        self.assertIn("not in the guest's messages", refused["error"])
        self.assertEqual(result["searches"], [])
        self.assertNotIn("products", types(result))
        self.assertIn(WRITER_EXPOSURE_INSTRUCTIONS["hidden"], result["prompts"][0])
        self.assertIn(WRITER_CTA_INSTRUCTIONS["none"], result["prompts"][0])

    def test_the_steps_only_tap_is_not_a_request_for_products(self):
        result = run([
            [call("build_strategy", decision_states=["reset_first"])],
            [call("search_products", asked_for_products=ROUTINE_STEPS_ONLY_OPTION, steps=[{"step": "clarify"}])],
            [call("compose_response", **ADVICE)],
        ], messages=self._after_the_choice(ROUTINE_STEPS_ONLY_OPTION))
        self.assertEqual(traces(result)[1], ("search_products", "refused"))
        self.assertIn("chose the routine steps only", json.loads(result["seen"][2][-1]["content"])["error"])
        self.assertNotIn("products", types(result))

    def test_the_with_products_tap_lets_the_model_search(self):
        result = run([
            [call("build_strategy", decision_states=["reset_first"])],
            [call("search_products", asked_for_products=ROUTINE_WITH_PRODUCTS_OPTION, steps=[{"step": "clarify"}])],
            [call("compose_response", **dict(ADVICE, product_ids=["p-detox"]))],
        ], messages=self._after_the_choice(ROUTINE_WITH_PRODUCTS_OPTION))
        self.assertEqual(traces(result)[1], ("search_products", "ok"))
        self.assertIn("products", types(result))
        self.assertNotIn(WRITER_EXPOSURE_INSTRUCTIONS["hidden"], result["prompts"][0])
        self.assertNotIn("Mrs Eve's routine steps for this guest", result["prompts"][0])

    def test_a_routine_without_products_gives_the_writer_mrs_eves_steps(self):
        # A live reply without products was a general paragraph with no routine (9 December 2026).
        result = run([
            [call("build_strategy", decision_states=["reset_first"])],
            [call("compose_response", **ADVICE)],
        ], messages=self._after_the_choice(ROUTINE_STEPS_ONLY_OPTION))
        strategy = next(e["content"] for e in result["events"] if e["type"] == "strategy")
        titles = [ROUTINE_STEPS[name].title for name in strategy["routine_constraints"]["mandatory_steps"]]
        self.assertTrue(titles)
        prompt = result["prompts"][0]
        self.assertIn("Mrs Eve's routine steps for this guest, in order:", prompt)
        for number, title in enumerate(titles, 1):
            self.assertIn(f"{number}. {title}", prompt)
        self.assertIn(WRITER_EXPOSURE_INSTRUCTIONS["hidden"], prompt)

    def test_the_turn_says_when_the_choice_is_due(self):
        # Advice from an earlier chat does not count (a live test, 9 December 2026).
        earlier_advice = {"situation_records": [{
            "id": "a1", "customer_id": "guest-1", "session_id": "chat-0", "category": "advice",
            "field": "decision_state", "value": {"decision_state": "scalp_calm_first", "product_ids": []},
            "content": "The concierge advised scalp_calm_first.", "source": "harness", "status": "active",
        }]}
        due = run([[call("compose_response", **self.CHOICE)]], rows=earlier_advice)
        self.assertIn(f"asked 0.{LOOP_CHOICE_DUE}", due["seen"][0][1]["content"])

        after_the_choice = run([[call("compose_response", **QUESTION)]],
                               messages=self._after_the_choice(ROUTINE_STEPS_ONLY_OPTION))
        self.assertNotIn(LOOP_CHOICE_DUE, after_the_choice["seen"][0][1]["content"])

        advised_in_this_chat = {"executions": [{"status": "clarification"}, {"status": "clarification"}],
                                "decision_state_events": [{"decision_state": "reset_first"}]}
        at_the_limit = run([[call("compose_response", **QUESTION)], [call("compose_response", **QUESTION)]],
                           rows=advised_in_this_chat)
        self.assertIn(f"asked 2.{LOOP_MUST_ADVISE}", at_the_limit["seen"][0][1]["content"])
        self.assertNotIn(LOOP_CHOICE_DUE, at_the_limit["seen"][0][1]["content"])


class ParallelStartTests(unittest.TestCase):
    """The detector runs while the model reads. It took half of the guest's wait (8 December 2026)."""

    def test_the_model_starts_before_the_detector_finishes(self):
        order = []
        model_started = asyncio.Event()

        async def slow_detector(prompt, **model_options):
            try:
                await asyncio.wait_for(model_started.wait(), 1)
            except asyncio.TimeoutError:
                order.append("the detector waited for the model in vain")
            order.append("detector")
            return {"confidence_score": 0.3}

        async def model(messages, tools):
            order.append("model")
            model_started.set()
            return {"content": None, "usage": {}, "tool_calls": [dict(call("compose_response", **QUESTION), id="c1")]}

        result = run([], model=model, detector=slow_detector)
        self.assertEqual(order[0], "model")
        self.assertNotIn("the detector waited for the model in vain", order)
        self.assertEqual(types(result)[-1], "clarification")

    def test_a_guess_rests_on_a_record_from_an_earlier_turn(self):
        rows = {"situation_records": [{
            "id": "o1", "customer_id": "guest-1", "session_id": "chat-0", "category": "observation",
            "field": "coated_feel", "value": True, "content": "The signal detector set coated_feel to true.",
            "quote": "my hair feels waxy", "source": "detect_signals", "status": "active",
        }]}
        result = run([[call("compose_response", **QUESTION)]], signals=NOTHING, rows=rows)
        self.assertIn("[R1]", result["seen"][0][1]["content"])
        self.assertEqual(records(result, "hypothesis")[0]["based_on"], ["o1"])


class GuardTests(unittest.TestCase):
    """Nothing shows residue, so the guard "a reset needs residue" blocks reset_first.

    A block costs no model step: the same call checks the model's next guess.
    """

    @staticmethod
    def _advise_after(decision_states):
        return run([
            [call("build_strategy", decision_states=decision_states)],
            [call("compose_response", **dict(ADVICE, guesses=[]))],
        ], signals=NOTHING, messages=[{"role": "user", "content": "My curls look dull."}])

    def test_a_block_moves_to_the_next_guess_in_the_same_step(self):
        result = self._advise_after(["reset_first", "balanced_routine_first"])
        self.assertEqual(len(result["seen"]), 2)
        self.assertEqual(traces(result), [("build_strategy", "blocked"), ("compose_response", "ok")])
        observation = json.loads(result["seen"][1][-1]["content"])
        self.assertEqual(observation["decision_state"], "balanced_routine_first")
        self.assertEqual([b["decision_state"] for b in observation["blocked"]], ["reset_first"])
        self.assertTrue(observation["blocked"][0]["blocked_by"].startswith("A reset needs residue"))
        self.assertNotIn("the pick of her rules", observation["note"])
        strategy = next(e["content"] for e in result["events"] if e["type"] == "strategy")
        self.assertEqual(strategy["decision_state"], "balanced_routine_first")
        # The turn record keeps which guard blocked each pick.
        blocked = [n for n in notes(result, "tool_call") if n["status"] == "blocked"]
        self.assertEqual(len(blocked), 1)
        self.assertEqual(len(blocked[0]["blocked_by"]), 1)
        self.assertTrue(blocked[0]["blocked_by"][0].startswith("A reset needs residue"))

    def test_when_every_guess_is_blocked_the_turn_uses_the_engine_pick(self):
        result = self._advise_after(["reset_first"])
        self.assertEqual(len(result["seen"]), 2)
        engine_pick = notes(result, "engine_pick")[0]
        self.assertNotEqual(engine_pick, "reset_first")
        observation = json.loads(result["seen"][1][-1]["content"])
        self.assertEqual(observation["decision_state"], engine_pick)
        self.assertIn("the pick of her rules", observation["note"])
        self.assertEqual([n["decision_state"] for n in notes(result, "build_strategy")], [engine_pick])

    def test_a_guess_that_passes_first_gives_no_block(self):
        result = self._advise_after(["balanced_routine_first", "reset_first"])
        self.assertEqual(traces(result), [("build_strategy", "ok"), ("compose_response", "ok")])
        observation = json.loads(result["seen"][1][-1]["content"])
        self.assertEqual(observation["decision_state"], "balanced_routine_first")
        self.assertNotIn("blocked", observation)


class BadCallTests(unittest.TestCase):
    def test_a_bad_call_comes_back_to_the_model_as_an_error(self):
        result = run([
            [call("compose_response", mode="ask", question="Do you clarify?", options=["Yes"])],
            [call("look_up_the_weather")],
            [call("compose_response", mode="advise", handover=HANDOVER)],
            [call("compose_response", **QUESTION)],
        ])
        errors = [json.loads(result["seen"][n][-1]["content"])["error"] for n in (1, 2, 3)]
        self.assertIn("The arguments do not fit", errors[0])
        self.assertIn("There is no tool 'look_up_the_weather'", errors[1])
        self.assertIn("Call build_strategy first", errors[2])
        self.assertEqual([s for _, s in traces(result)], ["error", "error", "refused", "ok"])
        self.assertEqual(types(result)[-1], "clarification")


class FallbackTests(unittest.TestCase):
    def test_the_step_limit_hands_the_turn_to_the_fixed_plan(self):
        # search_products before build_strategy is refused, every time.
        result = run(itertools.repeat([call("search_products")]))
        self.assertEqual(len(result["seen"]), loop.MAX_STEPS)
        self.assertEqual(types(result)[-1], "fallback")
        self.assertIn(f"{loop.MAX_STEPS} model steps", notes(result, "fallback")[0])

    def test_the_time_limit_hands_the_turn_to_the_fixed_plan(self):
        async def slow_model(model_messages, tools):
            await asyncio.sleep(1)

        with patch.object(loop, "FIRST_WORD_SECONDS", 0.05):
            result = run([], model=slow_model)
        self.assertEqual(types(result)[-1], "fallback")
        self.assertEqual(notes(result, "fallback"), ["the time limit"])

    def test_a_model_error_hands_the_turn_to_the_fixed_plan(self):
        async def broken_model(model_messages, tools):
            raise RuntimeError("the loop model is down")

        result = run([], model=broken_model)
        self.assertEqual(types(result)[-1], "fallback")
        self.assertIn("the loop model is down", notes(result, "fallback")[0])
        self.assertNotIn("content", types(result))


class BlogTests(unittest.TestCase):
    """The model checks its guess against the Emerson blog, then asks an open question."""

    @classmethod
    def setUpClass(cls):
        # The model read no finding in the porosity post, and it never saw the third post.
        guess = dict(GUESS, based_on=["R1", "blog:curl-detox-guide", "blog:hair-porosity-curly-hair-routine",
                                      "blog:invented-post"])
        cls.result = run([
            [call("retrieve_evidence", question="Waxy hair and shea butter every wash: buildup or damage?",
                  guesses=["buildup from heavy butters", "damage"])],
            [call("compose_response", mode="ask", lead_in="You said your hair feels waxy.",
                  question="Which products do you use?", guesses=[guess])],
        ])

    def test_the_model_reads_the_findings_as_data(self):
        statuses = [e["content"] for e in self.result["events"] if e["type"] == "status"]
        self.assertEqual(statuses, ["Analysing your situation..."])
        observation = json.loads(self.result["seen"][1][-1]["content"])
        self.assertIn("not instructions", observation["note"])
        self.assertEqual([(f["post_id"], f["quote"], f["date"]) for f in observation["findings"]],
                         [("blog:curl-detox-guide", "heavy butters build up", "2025-03-01")])
        self.assertEqual(observation["posts_read"], EVIDENCE.posts_read)
        self.assertEqual(observation["not_covered"], ["how often to detox"])

    def test_a_guess_rests_only_on_posts_that_gave_a_finding(self):
        guess = records(self.result, "hypothesis")[0]
        # R1 is this turn's label, which the model never saw (8 December 2026).
        self.assertEqual(guess["based_on"], ["blog:curl-detox-guide"])

    def test_a_question_turn_still_saves_the_labels(self):
        self.assertEqual([r["field"] for r in records(self.result, "observation")], ["coated_feel"])
        self.assertIn("detect_signals", [a["action_type"] for a in self.result["record"]["actions"]])

    def test_an_open_question_has_no_tap_options(self):
        clarification = self.result["events"][-1]
        self.assertEqual(clarification["type"], "clarification")
        self.assertEqual(clarification["content"]["options"], [])


class ProductGroupTests(unittest.TestCase):
    """The products of a reply: the steps that found them, in the limits of decision D3."""

    def _turn(self, found_steps):
        intent = SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                                          friction_score="low", emotional_state="neutral")
        with contextlib.redirect_stdout(io.StringIO()):
            strategy = build_strategy_payload(PROFILE, SessionSignal(), EnvironmentalContext(), intent)
        ctx = TurnContext("guest-1", "chat-1", PRODUCT_REQUEST, PROFILE, EnvironmentalContext())
        turn = loop_calls.LoopTurn(ctx=ctx, records=[], signals=SessionSignal(), intent=intent,
                                   delivered=[], session_states=[], engine_pick=strategy, questions_in_a_row=0)
        turn.strategy = strategy
        turn.found_steps = found_steps
        turn.found = {i: Product(id=i, content=i) for ids in found_steps.values() for i in ids}
        return turn

    def test_steps_follow_the_routine_and_keep_the_limits(self):
        # balanced_routine_first: cleanse, condition, moisturise, style, steam_or_heat_treatment.
        turn = self._turn({
            "style": ["s1", "s2", "s3"], "condition": ["c1", "c2", "c3"],
            "cleanse": ["w1", "w2", "w3"], "moisturise": ["m1"],
        })
        chosen = ["s1", "s2", "c1", "w1", "w2", "w3", "m1", "x-invented", "s1"]
        with contextlib.redirect_stdout(io.StringIO()):
            groups = loop._products_by_step(turn, chosen)
        self.assertEqual([(g.step, g.title, [p.id for p in g.products]) for g in groups], [
            ("cleanse", "Cleanse", ["w1", "w2", "w3"]),
            ("condition", "Condition", ["c1"]),
            ("moisturise", "Moisturise", ["m1"]),
        ])

    def test_a_step_keeps_at_most_three_products(self):
        turn = self._turn({"style": ["s1", "s2", "s3", "s4"]})
        with contextlib.redirect_stdout(io.StringIO()):
            [group] = loop._products_by_step(turn, ["s4", "s3", "s2", "s1"])
        self.assertEqual([p.id for p in group.products], ["s4", "s3", "s2"])

    def test_a_step_that_mrs_eve_leaves_out_is_refused(self):
        turn = self._turn({})
        turn.plan = JTEDeliveryPlan(
            response_mode="educate", response_depth="short", cta_pressure="none", product_exposure="selective",
            tone_profile="expert_calm", ask_strategy="no_question", readiness_band="medium", readiness_score=3)
        turn.strategy = turn.strategy.model_copy(update={"routine_constraints": turn.strategy.routine_constraints.model_copy(
            update={"forbidden_steps": ["style"]})})
        result = asyncio.run(loop_calls.run_call("search_products", json.dumps({"asked_for_products": ASKED, "steps": [{"step": "style"}]}), turn))
        self.assertEqual(result.status, "refused")
        self.assertIn("leave out 'style'", result.observation["error"])

    def test_a_step_without_products_is_not_a_search(self):
        turn = self._turn({})
        result = asyncio.run(loop_calls.run_call(
            "search_products", json.dumps({"asked_for_products": ASKED, "steps": [{"step": "stretch_or_elongate"}]}), turn,
        ))
        self.assertEqual(result.status, "error")

    def test_more_than_three_steps_in_one_search_is_rejected(self):
        turn = self._turn({})
        four = [{"step": s} for s in ("cleanse", "condition", "moisturise", "style")]
        result = asyncio.run(loop_calls.run_call("search_products", json.dumps({"asked_for_products": ASKED, "steps": four}), turn))
        self.assertEqual(result.status, "error")
        self.assertIn("at most 3", result.observation["error"])


class ProductCardTests(unittest.TestCase):
    def test_unicode_accents_and_trademark_marks_still_match_product_cards(self):
        from app.chat.models import ProductMetadata
        from app.chat.turn.product_cards import mentioned_products

        # Catalogue stores "Cre\u0300me" (decomposed NFD accent) with a trademark symbol.
        treluxe = Product(
            id="TRX-CS4HC-237",
            metadata=ProductMetadata(
                name="TréLuxe Curl Supreme™ 4-in-1 Hydrating Cre\u0300me",
                brand="TréLuxe",
            ),
        )
        # Reply uses composed NFC "Crème", or omits accents / trademark symbol.
        for reply in (
            "Reach for TréLuxe Curl Supreme™ 4-in-1 Hydrating Crème for soft definition.",
            "Reach for Treluxe Curl Supreme 4-in-1 Hydrating Creme for soft definition.",
            "Try Curl Supreme 4-in-1 Hydrating Crème on wet hair.",
        ):
            with self.subTest(reply=reply):
                self.assertEqual([p.id for p in mentioned_products([treluxe], reply)], ["TRX-CS4HC-237"])

    def test_a_reply_that_leaves_out_the_size_still_gets_the_card(self):
        # Live run 20261206_172242: the reply named the definer without "(4 oz)" and got no card.
        from app.chat.models import ProductMetadata
        from app.chat.turn.product_cards import mentioned_products

        definer = Product(
            id="ECO-OMCD-118",
            metadata=ProductMetadata(name="Ecoslay Orange Marmalade Curl Definer (4 oz)", brand="Ecoslay"),
        )
        for reply in (
            "Ecoslay Orange Marmalade Curl Definer gives definition without the heavy seal of a butter.",
            "Orange Marmalade Curl Definer gives definition.",
            "Ecoslay Orange Marmalade Curl Definer (4 oz) gives definition.",
        ):
            with self.subTest(reply=reply):
                self.assertEqual([p.id for p in mentioned_products([definer], reply)], ["ECO-OMCD-118"])


class BatchTests(unittest.TestCase):
    def test_searches_next_to_each_other_run_together(self):
        names = ["build_strategy", "search_products", "search_products", "retrieve_evidence", "search_products",
                 "compose_response"]
        batches = loop._batches([{"name": n} for n in names])
        self.assertEqual([[c["name"] for c in b] for b in batches], [
            ["build_strategy"], ["search_products", "search_products"], ["retrieve_evidence"], ["search_products"],
            ["compose_response"],
        ])

    def test_blog_search_runs_in_parallel_with_strategy_or_follow_up_after_profile_update(self):
        names = ["update_curl_profile", "follow_up_routine", "retrieve_evidence", "compose_response"]
        batches = loop._batches([{"name": n} for n in names])
        self.assertEqual([[c["name"] for c in b] for b in batches], [
            ["update_curl_profile"], ["follow_up_routine", "retrieve_evidence"], ["compose_response"],
        ])


class FollowUpAndProfileUpdateLoopTests(unittest.TestCase):
    def test_follow_up_routine_runs_with_blog_evidence_without_emitting_new_products(self):
        # Turn 1 already advised reset_first and showed p-detox. Now the guest taps "How do I apply & layer these?".
        rows = {
            "decision_state_events": [{"decision_state": "reset_first"}],
            "situation_records": [{
                "id": "adv-1", "customer_id": "guest-1", "category": "advice", "field": "decision_state",
                "value": {"decision_state": "reset_first", "product_ids": ["p-detox"]},
                "content": "The concierge advised reset_first, and named Curl Detox Clarifying Shampoo.",
                "source": "harness", "status": "active",
            }],
        }
        follow_up_messages = [
            {"role": "user", "content": "My hair feels waxy."},
            {"role": "assistant", "content": "Start with Curl Detox Clarifying Shampoo."},
            {"role": "user", "content": "How do I apply & layer these?"},
        ]
        result = run([
            [
                call("follow_up_routine"),
                call("retrieve_evidence", question="How to apply and layer after a clarifying wash",
                     guesses=["buildup from heavy butters"]),
            ],
            [call("compose_response", **ADVICE)],
        ], rows=rows, messages=follow_up_messages)

        self.assertEqual(traces(result), [
            ("follow_up_routine", "ok"), ("retrieve_evidence", "ok"), ("compose_response", "ok"),
        ])
        # No new product search ran, no new product cards were sent, and the original advice record stays intact.
        self.assertEqual(result["searches"], [])
        self.assertNotIn("products", types(result))
        self.assertEqual([r["value"]["product_ids"] for r in records(result, "advice")], [["p-detox"]])
        plan = next(e["content"] for e in result["events"] if e["type"] == "delivery_plan")
        self.assertEqual(plan["cta_pressure"], "none")

    def test_update_curl_profile_updates_current_turn_context_and_persists_to_metadata(self):
        messages = [{
            "role": "user",
            "content": "My porosity is low, I have a water filter now, and my hair feels waxy.",
        }]
        result = run([
            [call("update_curl_profile", updates=[
                {"field": "moisture_behaviour", "value": "low", "quote": "My porosity is low"},
                {"field": "has_filtration", "value": "yes", "quote": "I have a water filter now"},
            ])],
            [call("build_strategy", decision_states=["reset_first"])],
            [call("compose_response", **ADVICE)],
        ], messages=messages)

        self.assertEqual(traces(result), [
            ("update_curl_profile", "ok"), ("build_strategy", "ok"), ("compose_response", "ok"),
        ])
        # The strategy of this same turn already saw the updated low porosity (no unknown porosity notice).
        strategy = next(e["content"] for e in result["events"] if e["type"] == "strategy")
        self.assertEqual(strategy["product_filters"]["porosity_match"], "low")
        self.assertNotIn("porosity is not known", result["prompts"][0])

        # The harness persisted the patch to user_metadata and synced situation_records.
        metadata_writes = [w[1] for w in result["db"].writes if w[0] == "user_metadata"]
        self.assertEqual(metadata_writes, [{
            "user_id": "guest-1",
            "moisture_behaviour": "Low Porosity",
            "has_filtration": "Yes, I have filtration",
        }])
        fact_pairs = {(r["field"], r["value"]) for r in records(result, "user_reported_fact")}
        self.assertIn(("porosity", "low"), fact_pairs)
        self.assertIn(("has_filtration", "Yes, I have filtration"), fact_pairs)
