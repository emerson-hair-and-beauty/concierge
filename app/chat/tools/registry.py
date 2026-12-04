"""The tools of the chat, by name: the input, the output, and the function to run.

Each tool folder has a tool.py with the same contract (docs/REBUILD_PLAN.md,
section 8.2): its own Input model, its own Output model, and one function,
`async def run(inp: Input, ctx: TurnContext)`. Data that passes from one tool
to the next (the signals, the strategy, the delivery plan, the products) uses
the shared models in app/chat/models.py, because a tool never imports another
tool. compose_response streams the reply, so its run() yields one Output for
each piece.

The fixed plan calls every tool as code. In phase 4b, the loop reads this list,
and the model sees the Input of each tool that it can call as the tool's
description. tests/tools/test_tool_boundaries.py checks that every tool folder
is in this list.
"""
from dataclasses import dataclass
from typing import Callable, Type

from pydantic import BaseModel

from app.chat.tools.build_strategy import tool as build_strategy
from app.chat.tools.compose_response import tool as compose_response
from app.chat.tools.delivery_plan import tool as delivery_plan
from app.chat.tools.detect_signals import tool as detect_signals
from app.chat.tools.generate_thesis import tool as generate_thesis
from app.chat.tools.get_history import tool as get_history
from app.chat.tools.search_products import tool as search_products


@dataclass(frozen=True)
class Tool:
    name: str
    input_model: Type[BaseModel]
    output_model: Type[BaseModel]
    run: Callable


# The order of the steps in your list (section 4.4).
TOOLS = {
    tool.name: tool
    for tool in (
        Tool("get_history", get_history.Input, get_history.Output, get_history.run),
        Tool("detect_signals", detect_signals.Input, detect_signals.Output, detect_signals.run),
        Tool("generate_thesis", generate_thesis.Input, generate_thesis.Output, generate_thesis.run),
        Tool("build_strategy", build_strategy.Input, build_strategy.Output, build_strategy.run),
        Tool("delivery_plan", delivery_plan.Input, delivery_plan.Output, delivery_plan.run),
        Tool("search_products", search_products.Input, search_products.Output, search_products.run),
        Tool("compose_response", compose_response.Input, compose_response.Output, compose_response.run),
    )
}
