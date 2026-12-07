"""
The shared failure report for subsystems that are allowed to fail without taking
a reply down with them.

Originally this covered only Supabase-backed session state (signal history,
decision-state history): best-effort persistence for cross-turn memory, not the
source of truth for a single turn's response, so an outage should degrade to
stateless behaviour rather than crash the conversation. Other optional
subsystems can report here too, which is why `subsystem` and `consequence` are
parameters rather than baked into the message.

Every degradation is logged loudly, so an outage is visible in the logs instead
of silent. Session memory loss is a real, user-facing capability regression
(decision states repeat instead of progressing, signals mentioned in earlier
turns are forgotten), not a cosmetic error.
"""
from typing import Callable, TypeVar

T = TypeVar("T")


_SUPABASE_CONSEQUENCE = (
    "There is no fallback data store configured for this path — every\n"
    "  outage silently degrades every active conversation until Supabase\n"
    "  is reachable again."
)


def record_degraded_call(
    source: str,
    detail: str,
    error: Exception,
    subsystem: str = "Supabase",
    consequence: str = _SUPABASE_CONSEQUENCE,
) -> None:
    print(
        f"\n{'=' * 70}\n"
        f"[RESILIENCE GAP] {subsystem} unreachable in {source}\n"
        f"  Impact  : {detail}\n"
        f"  Error   : {error}\n"
        f"  {consequence}\n"
        f"{'=' * 70}\n"
    )


def safe_call(fn: Callable[[], T], fallback: T, source: str, detail: str) -> T:
    try:
        return fn()
    except Exception as e:
        record_degraded_call(source, detail, e)
        return fallback
