"""search_products: find products in Emerson's catalogue that are in stock.

Step 6 of the chat (docs/REBUILD_PLAN.md, section 4.4). It searches the index,
adds Mrs Eve's first choices, reranks, and checks the live stock in Shopify.
Products that the guest already saw in this chat come last, when enough new
products exist. It has two modes:

- No step (the fixed plan): one search for the whole strategy, up to 5 products.
- A step (the loop): one search for that routine step, in the catalogue
  categories of the step, up to CHAT_PRODUCTS_PER_STEP products (decision D3).
"""
from typing import List, Optional

from pydantic import BaseModel, field_validator

from app.chat.knowledge.routine_steps import PRODUCT_STEPS
from app.chat.models import Product, SessionSignal, StrategyPayload, TurnContext
from app.chat.tools.search_products import search


class Input(BaseModel):
    strategy: StrategyPayload
    signals: SessionSignal
    # The routine step to search, e.g. "condition". None: one search for the whole strategy.
    step: Optional[str] = None
    # What the guest needs from the step, in a few words, e.g. "light hold for fine curls".
    need: str = ""

    @field_validator("step")
    @classmethod
    def _step_with_products(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and value not in PRODUCT_STEPS:
            raise ValueError(f"{value!r} is not a routine step with products: {', '.join(PRODUCT_STEPS)}")
        return value


class Output(BaseModel):
    products: List[Product]
    # The ids of Mrs Eve's first choices among the products (a step search only).
    first_choice_ids: List[str] = []


async def run(inp: Input, ctx: TurnContext) -> Output:
    if inp.step is None:
        products = await search.fetch_candidate_products(
            inp.strategy,
            session_signal=inp.signals,
            shown_product_ids=ctx.shown_product_ids,
            messages=ctx.messages,
        )
        return Output(products=products)

    products, first_choices = await search.fetch_step_products(
        inp.strategy,
        inp.step,
        need=inp.need,
        session_signal=inp.signals,
        shown_product_ids=ctx.shown_product_ids,
        messages=ctx.messages,
    )
    return Output(products=products, first_choice_ids=[p["id"] for p in products if p["id"] in first_choices])
