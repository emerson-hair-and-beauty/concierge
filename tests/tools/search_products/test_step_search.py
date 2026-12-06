"""The search of one routine step: its categories, Mrs Eve's first choices, and the limits of decision D3.

app/chat/tools/search_products/search.py, fetch_step_products(), and the step
mode of the search_products tool. The product index and the shop are fakes
(tests/fakes.py), so nothing outside is called.
"""
import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SessionSignal, TurnContext
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload
from app.chat.tools.search_products import search, stock_check, tool
from app.core.behaviour.limits import CHAT_PRODUCTS_PER_STEP
from tests.fakes import FakeCatalogue

PROFILE = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")
INTENT = SessionIntent(journey_state="diagnosing", intent_clarity="high", confidence_level="unsure",
                       friction_score="low", emotional_state="neutral")


def _product(product_id, name, category, brand="Emerson Lab", sku="", sold_out=False):
    return {"id": product_id, "content": name, "metadata": {
        "name": name, "category": category, "brand": brand, "sku": sku or product_id, "flags": [], "hold": "none",
        "sold_out": sold_out}}


CATALOGUE = [
    _product("detox-wash", "Miche Detox Gentle Clarifying Shampoo", "Detox"),
    _product("detox-mask", "Innersense Detox Hair Mask", "Detox"),
    _product("detox-mask-small", "Innersense Detox Hair Mask (2 oz)", "Detox"),
    _product("come-clean", "Kinky-Curly Come Clean Shampoo", "Cleanser", brand="Kinky-Curly", sku="KIC-CURS-237"),
    _product("shampoo", "Moisture Shampoo", "Cleanser"),
    _product("cond-1", "Silk Conditioner", "Instant Conditioner"),
    _product("cond-2", "Rich Deep Conditioner", "Deep Conditioner"),
    _product("cond-3", "Light Conditioner", "Instant Conditioner"),
    _product("cond-4", "Sold Out Conditioner", "Instant Conditioner", sold_out=True),
    _product("cond-5", "Daily Conditioner", "Instant Conditioner"),
    _product("gel", "Strong Hold Gel", "Styler"),
]


async def fake_in_stock(products):
    return [p for p in products if not p["metadata"].get("sold_out")]


def _search(step, signal=SessionSignal(), shown=(), need=""):
    catalogue = FakeCatalogue(CATALOGUE)
    with patch.object(search, "query_products", catalogue.query), \
         patch.object(stock_check, "in_stock", fake_in_stock), redirect_stdout(io.StringIO()):
        strategy = build_strategy_payload(PROFILE, signal, EnvironmentalContext(), INTENT)
        products, first = asyncio.run(search.fetch_step_products(
            strategy, step, need=need, session_signal=signal, shown_product_ids=set(shown),
            messages=[{"role": "user", "content": "My hair feels coated."}]))
    return [p["id"] for p in products], first, catalogue.searches, strategy


class StepSearchTests(unittest.TestCase):
    def test_searches_only_the_categories_of_the_step(self):
        ids, first, searches, strategy = _search("condition", need="slip for detangling")
        self.assertEqual(strategy.decision_state, "balanced_routine_first")   # a path without first choices
        self.assertEqual([s["filter"] for s in searches],
                         [{"category": {"$in": ["Instant Conditioner", "Deep Conditioner"]}}])
        self.assertTrue(searches[0]["query"].startswith("Condition slip for detangling "))
        self.assertTrue(all(i.startswith("cond") for i in ids))
        self.assertEqual(first, set())

    def test_mrs_eves_first_choice_leads_the_wash_step_of_a_reset(self):
        ids, first, searches, strategy = _search("clarify", signal=SessionSignal(coated_feel=True))
        self.assertEqual(strategy.decision_state, "reset_first")
        self.assertEqual(ids[0], "detox-wash")
        self.assertIn("detox-wash", first)
        step_filter = {"category": {"$in": ["Cleanser", "Detox"]}}
        self.assertEqual(searches[1]["filter"]["$and"][1], step_filter)

    def test_a_wash_step_with_minerals_offers_only_the_chelating_product(self):
        minerals = SessionSignal(mineral_buildup=True, coated_feel=True)
        ids, first, _, strategy = _search("chelate", signal=minerals)
        self.assertEqual(strategy.decision_state, "reset_first")
        self.assertEqual(ids, ["come-clean"])
        self.assertEqual(first, {"come-clean"})
        # The rule is for the wash. The conditioner step offers its own products.
        condition, _, _, _ = _search("condition", signal=minerals)
        self.assertTrue(condition and all(i.startswith("cond") for i in condition))

    def test_one_size_of_each_product(self):
        ids, _, _, _ = _search("clarify", signal=SessionSignal(coated_feel=True))
        self.assertIn("detox-mask", ids)
        self.assertNotIn("detox-mask-small", ids)

    def test_at_most_three_products_in_stock(self):
        ids, _, _, _ = _search("condition")
        self.assertEqual(len(ids), CHAT_PRODUCTS_PER_STEP)
        self.assertNotIn("cond-4", ids)

    def test_prefers_products_the_guest_has_not_seen(self):
        # Three unseen products exist (one is sold out), so the seen ones drop out.
        ids, _, _, _ = _search("condition", shown={"cond-1", "cond-2"})
        self.assertEqual(ids, ["cond-3", "cond-5"])

    def test_a_step_without_products_makes_no_search(self):
        ids, first, searches, _ = _search("stretch_or_elongate")
        self.assertEqual((ids, first, searches), ([], set(), []))


class StepModeOfTheToolTests(unittest.TestCase):
    def test_the_tool_returns_the_products_and_the_first_choices(self):
        catalogue = FakeCatalogue(CATALOGUE)
        signal = SessionSignal(coated_feel=True)
        ctx = TurnContext("u1", "s1", [{"role": "user", "content": "My hair feels coated."}], PROFILE,
                          EnvironmentalContext())
        with patch.object(search, "query_products", catalogue.query), \
             patch.object(stock_check, "in_stock", fake_in_stock), redirect_stdout(io.StringIO()):
            strategy = build_strategy_payload(PROFILE, signal, EnvironmentalContext(), INTENT)
            out = asyncio.run(tool.run(tool.Input(strategy=strategy, signals=signal, step="clarify"), ctx))
        self.assertEqual(out.products[0].id, "detox-wash")
        self.assertEqual(out.first_choice_ids[0], "detox-wash")

    def test_the_tool_refuses_a_step_without_products(self):
        with redirect_stdout(io.StringIO()):
            strategy = build_strategy_payload(PROFILE, SessionSignal(), EnvironmentalContext(), INTENT)
        for step in ("stretch_or_elongate", "detox_everything"):
            with self.subTest(step=step), self.assertRaises(ValueError):
                tool.Input(strategy=strategy, signals=SessionSignal(), step=step)
