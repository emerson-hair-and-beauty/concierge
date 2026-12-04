"""search_products: find products in Emerson's catalogue that are in stock.

Step 6 of the chat (docs/REBUILD_PLAN.md, section 4.4). It searches the index,
adds Mrs Eve's first choices, reranks, and checks the live stock in Shopify.
Products that the guest already saw in this chat come last, when enough new
products exist.
"""
from typing import List

from pydantic import BaseModel

from app.chat.models import Product, SessionSignal, StrategyPayload, TurnContext
from app.chat.tools.search_products import search


class Input(BaseModel):
    strategy: StrategyPayload
    signals: SessionSignal


class Output(BaseModel):
    products: List[Product]


async def run(inp: Input, ctx: TurnContext) -> Output:
    products = await search.fetch_candidate_products(
        inp.strategy,
        session_signal=inp.signals,
        shown_product_ids=ctx.shown_product_ids,
        messages=ctx.messages,
    )
    return Output(products=products)
