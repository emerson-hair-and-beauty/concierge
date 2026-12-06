"""The scenario set of the A/B test (docs/REBUILD_PLAN.md, section 10).

run_scenarios.py sends every scenario through an engine. Phase 0 records
today's engine, so that the loop of phase 4b has a baseline to beat.

The set:
- the 30 QA scenarios (tests/qa_scenarios.py),
- the routing cases (tests/routing_cases.py),
- three cases for the focus-group problems of 29 November 2026.

The real focus-group chats are not here. They hold guest messages, so they stay
out of git; replay_sessions.py replays them from Supabase. The three cases below
are written to match the focus-group problems, with no guest names or text.

Each scenario is a dict:
    name          a short key
    source        "qa", "routing" or "focus_group"
    title         what the case is about
    history       the earlier messages of the chat, fixed (may be empty)
    message       the guest message that the engine answers
    profile, env  the context the message arrives in
    expect_state  the decision state the expert expects, or None
    avoid_state   a decision state that is wrong for this case, or None
    good_turn     for the focus-group cases: what a good answer does
    follow_up     for the focus-group cases: the guest's second message, or None.
                  It gives the facts that a good first turn asks for, so the
                  second turn shows how the engine uses what it learned.
"""
from __future__ import annotations

from app.chat.models import EnvironmentalContext
from tests.qa_scenarios import SCENARIOS as QA_SCENARIOS
from tests.routing_cases import CASES as ROUTING_CASES, P3C, P4A

# The live chat knows only the water hardness, not the weather
# (app/chat/tools/get_history/profile.py), so most live turns arrive like this.
ENV_LIVE = EnvironmentalContext()

FOCUS_GROUP_CASES = [
    {
        "name": "fg_low_porosity_buildup",
        "title": "Buildup complaint from a guest with low porosity",
        "history": [],
        "message": "my products just sit on top of my hair and it always feels coated and heavy",
        "profile": P3C,
        "env": ENV_LIVE,
        "expect_state": None,
        "avoid_state": None,
        "good_turn": ("Before it advises a reset, it checks the porosity, the density, "
                      "and what the guest already tried, or it says what it does not know."),
        "follow_up": "I use shea butter and a thick cream every wash day. I have never used a clarifying shampoo.",
    },
    {
        "name": "fg_clarified_last_week",
        "title": "The guest clarified last week",
        "history": [
            {"role": "user", "content": "my hair feels coated and my products just sit on top"},
            {"role": "assistant", "content": (
                "Feeling coated with products sitting on top usually comes from one of two things: "
                "buildup on the hair, or products that are too heavy for it. How often do you use "
                "a clarifying or deep-cleaning shampoo?")},
        ],
        "message": "I clarified last week and it still feels coated",
        "profile": P3C,
        "env": ENV_LIVE,
        "expect_state": None,
        "avoid_state": "reset_first",
        "good_turn": "It does not tell the guest to clarify again.",
        "follow_up": "I used the clarifying shampoo last Sunday. I live in Dubai and I wash with the tap water.",
    },
    {
        "name": "fg_full_routine",
        "title": "The guest asks for a full routine",
        "history": [],
        "message": "Can u recommend a hair routine for me",
        "profile": P4A,
        "env": ENV_LIVE,
        "expect_state": None,
        "avoid_state": None,
        "good_turn": "It gives a routine with more than one product choice for each step.",
        "follow_up": "My hair gets dry and frizzy, and my curls drop by the afternoon.",
    },
]


def _qa_scenarios() -> list[dict]:
    return [{
        "name": f"qa_{label.split()[0]}",
        "source": "qa",
        "title": label,
        "history": [],
        "message": message,
        "profile": profile,
        "env": env,
        "expect_state": expected,
        "avoid_state": None,
        "good_turn": None,
        "follow_up": None,
    } for label, message, profile, env, expected in QA_SCENARIOS]


def _routing_scenarios() -> list[dict]:
    return [{
        "name": f"routing_{case['name']}",
        "source": "routing",
        "title": case["title"],
        "history": [],
        "message": case["message"],
        "profile": case["profile"],
        "env": case["env"],
        "expect_state": case["expect_state"],
        "avoid_state": None,
        "good_turn": None,
        "follow_up": None,
    } for case in ROUTING_CASES]


def all_scenarios() -> list[dict]:
    focus_group = [{**case, "source": "focus_group"} for case in FOCUS_GROUP_CASES]
    return _qa_scenarios() + _routing_scenarios() + focus_group
