"""The fixed plan does what the pipeline did before phase 3 of the rebuild.

Phase 3 rebuilt app/chat/pipeline.py as app/chat/turn/fixed_plan.py, made of
tools. This test runs a set of turns with fake models, a fake database and a
fake product search. It compares everything that each turn produced with
fixed_plan_golden.json. The file was recorded from the pipeline before the
move. It was recorded again in phase 4a, when the detector prompt and the
situation records changed on purpose; nothing else changed. It holds:

- every event that the stream sent,
- the turn record, without the times,
- every row written to the database,
- every product search, and a fingerprint of every prompt sent to a model.

No model, database or network is called.

After a change that is meant to alter the turn, record the file again:

    FIXED_PLAN_GOLDEN=update python -m pytest tests/turn/test_fixed_plan.py
"""
import asyncio
import contextlib
import copy
import hashlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, TurnContext
from app.chat.situation import read, write
from app.chat.tools.compose_response import response_composer
from app.chat.tools.detect_signals import intent_detector, signal_detector
from app.chat.tools.generate_thesis import clarification_generator, thesis_reasoner
from app.chat.tools.search_products import search, stock_check
from app.chat.turn.fixed_plan import run_fixed_plan
from app.chat.turn.turn_record import TurnRecorder

GOLDEN = Path(__file__).with_name("fixed_plan_golden.json")

# The modules that call get_supabase() and get_secret_supabase() for the memory.
DATABASE_MODULES = [read, write]

PROFILE = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")

CATALOGUE = [
    {"id": "p-detox-1", "score": 0.9, "metadata": {
        "name": "Curl Detox Clarifying Shampoo", "brand": "Emerson Lab", "category": "Detox",
        "flags": ["sulfate_free"], "hold": "none", "sku": "EL-DTX-1",
        "product_url": "https://shop.example/detox", "image_url": "https://img.example/detox"}},
    {"id": "p-detox-2", "score": 0.8, "metadata": {
        "name": "Scalp Detox Scrub", "brand": "Emerson Lab", "category": "Detox",
        "flags": [], "hold": "none", "sku": "EL-DTX-2"}},
    {"id": "p-scalp-1", "score": 0.8, "metadata": {
        "name": "Dry & Itchy Scalp Care Shampoo", "brand": "As I Am", "category": "Cleanser",
        "flags": ["fragrance_free"], "hold": "none", "sku": "AIA-DIS-1"}},
    {"id": "p-scalp-2", "score": 0.7, "metadata": {
        "name": "Dry & Itchy Scalp Care Conditioner", "brand": "As I Am", "category": "Conditioner",
        "flags": [], "hold": "none", "sku": "AIA-DIS-2"}},
    {"id": "p-gel-1", "score": 0.7, "metadata": {
        "name": "Strong Hold Curl Gel", "brand": "Emerson Lab", "category": "Styler",
        "flags": ["glycerin_free"], "hold": "strong", "sku": "EL-GEL-1"}},
    {"id": "p-gel-2", "score": 0.6, "metadata": {
        "name": "Soft Hold Curl Cream", "brand": "Emerson Lab", "category": "Styler",
        "flags": [], "hold": "soft", "sku": "EL-CRM-1"}},
    {"id": "p-leave-1", "score": 0.5, "metadata": {
        "name": "Lightweight Leave-In Conditioner", "brand": "Emerson Lab", "category": "Leave-In",
        "flags": ["lightweight"], "hold": "none", "sku": "EL-LVI-1"}},
    {"id": "p-sold-1", "score": 0.5, "metadata": {
        "name": "Sold Out Curl Mousse", "brand": "Emerson Lab", "category": "Styler",
        "flags": [], "hold": "medium", "sku": "EL-MSE-1", "sold_out": True}},
]

INTENT_DIAGNOSING = {"journey_state": "diagnosing", "intent_clarity": "high", "confidence_level": "unsure",
                     "friction_score": "low", "emotional_state": "neutral", "reasoning": "names a problem"}

# Each scenario is one chat: a list of turns in the same session.
SCENARIOS = {
    "advice_reset": {"turns": [{
        "messages": [{"role": "user", "content": "My hair feels waxy and coated, and products just sit on top."}],
        # The quote under buildup_present is dropped: that label is false.
        "signals": {"coated_feel": True, "confidence_score": 0.8, "evidence_quote": "waxy and coated",
                    "quotes": {"coated_feel": "waxy and coated", "buildup_present": "sit on top"}},
        "intent": INTENT_DIAGNOSING,
        "thesis": {"rival": "repair_first", "deciding_fact": "residue", "already_known": [], "confidence": "high",
                   "decision": "advise", "decision_reason": "the guest describes a coating",
                   "user_wants_answer": False, "symptoms": ["waxy and coated"], "lead_in": "",
                   "question": "", "options": []},
        "reply": ["Start with the ", "Curl Detox Clarifying Shampoo", " this week."],
    }]},
    "ask_then_answer": {"turns": [
        {
            "messages": [{"role": "user", "content": "My scalp itches a few days after I wash."}],
            "signals": {"scalp_sensitivity": True, "confidence_score": 0.7, "evidence_quote": "scalp itches",
                        "quotes": {"scalp_sensitivity": "My scalp itches"}},
            "intent": INTENT_DIAGNOSING,
            "thesis": {"rival": "reset_first", "deciding_fact": "when the itch starts", "already_known": [],
                       "confidence": "medium", "decision": "ask", "decision_reason": "the rival is open",
                       "user_wants_answer": False, "symptoms": ["scalp itches a few days after I wash"],
                       "lead_in": "Itching a few days after a wash usually comes from one of two things: "
                                  "a sensitive scalp, or residue.",
                       "question": "does the itch build up slowly over the days after a wash?",
                       "options": ["Yes, slowly", "No, right away"]},
        },
        {
            "messages": [
                {"role": "user", "content": "My scalp itches a few days after I wash."},
                {"role": "assistant", "content": "Itching a few days after a wash usually comes from one of two "
                                                 "things: a sensitive scalp, or residue. Does the itch build up "
                                                 "slowly over the days after a wash?"},
                {"role": "user", "content": "Yes, slowly, over three days."},
            ],
            # The scalp quote is the same words as on turn 1, so it is not saved again.
            "signals": {"scalp_sensitivity": True, "buildup_present": True, "confidence_score": 0.7,
                        "evidence_quote": "over three days",
                        "quotes": {"scalp_sensitivity": "My scalp itches", "buildup_present": "over three days"}},
            "intent": INTENT_DIAGNOSING,
            "thesis": {"rival": "reset_first", "deciding_fact": "when the itch starts", "already_known": [],
                       "confidence": "high", "decision": "advise", "decision_reason": "the answer settles it",
                       "user_wants_answer": False, "symptoms": ["itches"], "lead_in": "", "question": "",
                       "options": []},
            "reply": ["Try the ", "Dry & Itchy Scalp Care Shampoo", " twice a week."],
        },
    ]},
    "prior_memory_climate": {
        "env": {"humidity_level": "high"},
        "shown": ["p-gel-1"],
        "rows": {"signal_events": [{"signal_type": "hold_loss"}],
                 "decision_state_events": [{"decision_state": "climate_control_first"}]},
        "turns": [{
            "messages": [{"role": "user", "content": "My curls frizz and drop by noon."}],
            # The guest never said these words, so the label is not saved as a record.
            "signals": {"hold_loss": True, "confidence_score": 0.6, "evidence_quote": "drop by noon",
                        "quotes": {"hold_loss": "curls fall apart by midday"}},
            "intent": {"journey_state": "evaluating", "intent_clarity": "medium", "confidence_level": "unsure",
                       "friction_score": "low", "emotional_state": "neutral", "reasoning": "weighs options"},
            "thesis": {"rival": "repair_first", "deciding_fact": "", "already_known": [], "confidence": "high",
                       "decision": "advise", "decision_reason": "hold", "user_wants_answer": False,
                       "symptoms": ["frizz"], "lead_in": "", "question": "", "options": []},
            "reply": ["A ", "Soft Hold Curl Cream", " will not hold in this humidity. Use a gel."],
        }],
    },
    "hidden_products": {"turns": [{
        "messages": [{"role": "user", "content": "I have tried everything and I am exhausted. Just tell me one thing."}],
        "signals": {"confidence_score": 0.3},
        "fallback": {"confidence_score": 0.3},
        "intent": {"journey_state": "reassurance", "intent_clarity": "low", "confidence_level": "overwhelmed",
                   "friction_score": "high", "emotional_state": "fatigued", "reasoning": "worn out"},
        "thesis": {"rival": "reset_first", "deciding_fact": "", "already_known": [], "confidence": "low",
                   "decision": "advise", "decision_reason": "the guest wants an answer",
                   "user_wants_answer": True, "symptoms": [], "lead_in": "", "question": "", "options": []},
        "reply": ["One step: rinse with cool water after you condition."],
    }]},
    "old_question_gate": {
        "thesis_clarify": False,
        "turns": [{
            "messages": [{"role": "user", "content": "My hair is acting up."}],
            "signals": {"confidence_score": 0.2},
            "fallback": {"confidence_score": 0.2},
            "intent": INTENT_DIAGNOSING,
            "clarification": {"question": "When you say your hair is acting up, which is closest?",
                              "options": [{"label": "Curls lose shape fast", "signal_hint": "hold_loss"},
                                          {"label": "Not sure — it just feels off"}]},
        }],
    },
    "thesis_model_fails": {"turns": [{
        "messages": [{"role": "user", "content": "My hair keeps snapping when I detangle."}],
        "signals": {"breakage_active": True, "confidence_score": 0.9, "evidence_quote": "keeps snapping",
                    "quotes": {"breakage_active": "keeps snapping"}},
        "intent": INTENT_DIAGNOSING,
        "thesis": "fail",
        "reply": ["Detangle with a ", "Lightweight Leave-In Conditioner", " on damp hair."],
    }]},
}


class FakeDatabase:
    """Stands in for Supabase. Keeps the rows, so a later turn reads what an earlier turn wrote."""

    def __init__(self, session_id: str, seeded: dict):
        self.rows = {table: [dict(row, session_id=session_id) for row in rows] for table, rows in seeded.items()}
        self.writes = []

    def table(self, name):
        return _FakeQuery(self, name)


class _FakeQuery:
    def __init__(self, db, name):
        self.db, self.name, self.filters, self.rows, self.changes = db, name, [], None, None

    def select(self, *columns, **kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, lambda v, wanted=value: v == wanted))
        return self

    def in_(self, column, values):
        self.filters.append((column, lambda v, wanted=set(values): v in wanted))
        return self

    def order(self, column, **kwargs):
        return self

    def insert(self, rows, **kwargs):
        self.rows = rows if isinstance(rows, list) else [rows]
        return self

    def update(self, changes, **kwargs):
        self.changes = changes
        return self

    def _matching(self):
        return [r for r in self.db.rows.get(self.name, []) if all(test(r.get(c)) for c, test in self.filters)]

    def execute(self):
        if self.rows is not None:
            for row in self.rows:
                self.db.writes.append([self.name, {k: v for k, v in row.items() if not k.endswith("_at")}])
                # The database gives each row an id. A counter keeps the test the same on each run.
                self.db.rows.setdefault(self.name, []).append({"id": f"row-{len(self.db.writes)}", **row})
            return _Response([])
        if self.changes is not None:
            for row in self._matching():
                row.update(self.changes)
                self.db.writes.append([self.name, {"updated": row["id"], **self.changes}])
            return _Response([])
        return _Response(self._matching())


class _Response:
    def __init__(self, data):
        self.data = data


def _fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _clean_record(record: dict) -> dict:
    # The id is new on each run, like the times.
    kept = {k: v for k, v in record.items()
            if k not in ("id", "started_at", "completed_at", "first_content_ms", "total_ms")}
    kept["actions"] = [{k: v for k, v in a.items() if k != "at_ms"} for a in record["actions"]]
    return kept


async def _run_chat(name: str, scenario: dict) -> dict:
    session_id = f"golden-{name}"
    user_id = "golden-user"
    db = FakeDatabase(session_id, scenario.get("rows", {}))
    env = EnvironmentalContext(**scenario.get("env", {}))
    shown = set(scenario.get("shown", []))
    model_calls, searches, turns = [], [], []
    turn = {}

    async def fake_generate_json(prompt):
        if "Signal Definitions:" in prompt:
            kind, answer = "signals", turn["signals"]
        elif "Signals to reason against:" in prompt:
            kind, answer = "signals_fallback", turn.get("fallback", {})
        elif "conversation analyst" in prompt:
            kind, answer = "intent", turn["intent"]
        elif "clarifying question" in prompt:
            kind, answer = "clarification", turn["clarification"]
        else:
            raise AssertionError(f"Unknown prompt: {prompt[:80]!r}")
        model_calls.append([kind, _fingerprint(prompt)])
        return copy.deepcopy(answer)

    async def fake_reasoning(prompt, model=None, effort=None):
        model_calls.append(["thesis", _fingerprint(prompt)])
        if turn["thesis"] == "fail":
            raise RuntimeError("the reasoning model is down")
        return copy.deepcopy(turn["thesis"])

    async def fake_stream(prompt, temperature=0.1):
        model_calls.append(["reply", _fingerprint(prompt)])
        for part in turn["reply"]:
            yield {"type": "content", "content": part}
        yield {"type": "token_usage", "model": "fake-writer", "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    async def fake_query_products(query_text, top_k=5, filter=None):
        searches.append([query_text, top_k, filter])
        return {"products": copy.deepcopy(CATALOGUE)}

    async def fake_in_stock(products):
        return [p for p in products if not p["metadata"].get("sold_out")]

    with contextlib.ExitStack() as stack:
        for module in DATABASE_MODULES:
            stack.enter_context(patch.object(module, "get_supabase", lambda: db))
            stack.enter_context(patch.object(module, "get_secret_supabase", lambda: db))
        stack.enter_context(patch.object(signal_detector, "generate_json", fake_generate_json))
        stack.enter_context(patch.object(intent_detector, "generate_json", fake_generate_json))
        stack.enter_context(patch.object(clarification_generator, "generate_json", fake_generate_json))
        stack.enter_context(patch.object(thesis_reasoner, "generate_reasoning_json", fake_reasoning))
        stack.enter_context(patch.object(response_composer, "stream_text", fake_stream))
        stack.enter_context(patch.object(search, "query_products", fake_query_products))
        stack.enter_context(patch.object(stock_check, "in_stock", fake_in_stock))
        stack.enter_context(patch.object(thesis_reasoner, "THESIS_CLARIFY", scenario.get("thesis_clarify", True)))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

        for number, turn in enumerate(scenario["turns"]):
            recorder = TurnRecorder(user_id, session_id)
            events = []
            ctx = TurnContext(user_id, session_id, turn["messages"], PROFILE, env, shown_product_ids=shown,
                              execution_id=f"turn-{name}-{number}")
            async for line in run_fixed_plan(ctx, recorder):
                event = json.loads(line)
                recorder.observe(event)
                events.append(event)
                if event.get("type") == "products":
                    shown.update(p["id"] for p in event["content"])
            # Let the background saves finish before the next turn reads the database.
            others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            await asyncio.gather(*others)
            turns.append({"events": events, "record": _clean_record(recorder.finish())})

    return {
        "turns": turns,
        "db_writes": sorted(db.writes, key=lambda w: json.dumps(w, sort_keys=True)),
        "searches": sorted(searches, key=lambda s: json.dumps(s, sort_keys=True)),
        "model_calls": sorted(model_calls),
    }


def _snapshot() -> dict:
    result = {name: asyncio.run(_run_chat(name, scenario)) for name, scenario in SCENARIOS.items()}
    return json.loads(json.dumps(result, sort_keys=True))


class FixedPlanTests(unittest.TestCase):
    def test_the_turns_match_the_recording(self):
        snapshot = _snapshot()
        if os.getenv("FIXED_PLAN_GOLDEN") == "update":
            GOLDEN.write_text(json.dumps(snapshot, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(sorted(snapshot), sorted(golden))
        for name in SCENARIOS:
            with self.subTest(scenario=name):
                self.assertEqual(snapshot[name], golden[name])
