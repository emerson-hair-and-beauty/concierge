"""search_products returns up to 5 products that are in stock, and prefers products the guest has not seen.

The catalogue search and the stock check are replaced by fakes, so no index or
shop is called. test_first_choice_products.py and test_stock_check.py check the
rules inside the search.
"""
import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app.chat.models import EnvironmentalContext, ProfileState, SessionIntent, SessionSignal, TurnContext
from app.chat.tools.build_strategy.decision_engine import build_strategy_payload
from app.chat.tools.search_products import search, stock_check, tool

PROFILE = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")
SIGNALS = SessionSignal(hold_loss=True)
CATALOGUE = [
    {"id": f"p{i}", "metadata": {"name": f"Curl Gel {i}", "category": "Styler", "flags": [], "hold": "strong"}}
    for i in range(8)
]
CATALOGUE[1]["metadata"]["sold_out"] = True


async def fake_query_products(query_text, top_k=5, filter=None):
    return {"products": [dict(p) for p in CATALOGUE]}


async def fake_in_stock(products):
    return [p for p in products if not p["metadata"].get("sold_out")]


def _search(shown=frozenset()):
    intent = SessionIntent(journey_state="evaluating", intent_clarity="medium", confidence_level="unsure",
                           friction_score="low", emotional_state="neutral")
    ctx = TurnContext(
        user_id="u1",
        session_id="s1",
        messages=[{"role": "user", "content": "My curls drop by noon."}],
        profile=PROFILE,
        env=EnvironmentalContext(),
        shown_product_ids=set(shown),
    )
    with patch.object(search, "query_products", fake_query_products), \
         patch.object(stock_check, "in_stock", fake_in_stock), \
         redirect_stdout(io.StringIO()):
        strategy = build_strategy_payload(PROFILE, SIGNALS, EnvironmentalContext(), intent)
        out = asyncio.run(tool.run(tool.Input(strategy=strategy, signals=SIGNALS), ctx))
    return [p.id for p in out.products]


class SearchProductsToolTests(unittest.TestCase):
    def test_returns_five_products_in_stock(self):
        self.assertEqual(_search(), ["p0", "p2", "p3", "p4", "p5"])

    def test_prefers_products_the_guest_has_not_seen(self):
        self.assertEqual(_search(shown={"p0", "p2"}), ["p3", "p4", "p5", "p6", "p7"])
