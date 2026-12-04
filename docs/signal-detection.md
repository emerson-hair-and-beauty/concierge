# Signal detection

Lives in `app/chat/tools/detect_signals/signal_detector.py`, with the saved signals in `app/chat/situation/` (`read.py` and `write.py`). Its job is to notice hair-health
problems the user mentions in passing during a chat, even if they never ask
about them directly, so the alerts pipeline (`ROADMAP.md`) can follow up.

## The six signals

Defined in `signal_detector.py`:

- `absorption_blocked` — hair repels moisture/product rather than absorbing it
- `hold_loss` — curls or styles lose shape and definition over time
- `breakage_active` — snapping, shedding, thinning, weak strands
- `buildup_present` — scalp or strands blocked by old product or sebum
- `coated_feel` — a waxy/filmy layer on the strand blocking moisture
- `scalp_sensitivity` — scalp irritation, itching, flaking, not from buildup

`scalp_sensitivity` is a later addition — older notes on this subsystem
describe only five signals. Check `signal_detector.py` itself, not past
write-ups, for the current list.

## Two-layer detection

`detect_signals()` runs a primary prompt (`_DETECTION_PROMPT`) with detailed
per-signal example phrases and explicit "do not flag for" exclusions (e.g.
`hold_loss` requires the curl's *shape* to degrade, not just frizz in one
spot). If every signal comes back false, it automatically runs a second,
different prompt (`_FALLBACK_PROMPT`), which reasons from the implied
situation rather than phrase-matching — meant to catch indirect descriptions
that don't hit any example phrase. The returned snapshot carries
`fallback_used: bool` so callers can tell which path produced the result.

On any exception, `detect_signals` returns all-false with
`fallback_used: False` rather than raising — detection failure degrades
silently rather than breaking the chat turn.

## Persistence

On each turn of the fixed plan (`app/chat/turn/fixed_plan.py`):

1. The `get_history` tool reads the signals already logged for this
   `session_id` (`app/chat/situation/read.py`, `get_logged_signals()`).
2. The `detect_signals` tool runs `detect_signals()` on the last 10 messages
   of the conversation, at the same time.
3. The harness (`app/chat/turn/harness.py`, `remember_signals()`) writes any
   newly-seen signal to the Supabase `signal_events` table
   (`app/chat/situation/write.py`, `log_new_signals()`) — additive only, it
   never un-logs a signal once seen in this session. Then it merges the logged
   signals with anything detected this turn, so a signal mentioned once early
   in a long conversation is still "on" many turns later.

`process_session_signals()`, in the harness, does the same three steps in one
call, for the dashboard and the demo scripts.

If Supabase is unreachable, `get_logged_signals` and `log_new_signals`
degrade to a no-op / all-false result via `app/core/resilience.py`'s
`safe_call` rather than raising. The practical effect of an outage: the
concierge loses memory of signals from *earlier* turns, but still acts on
whatever it detects in the *current* message, since the freshly-detected
result is OR'd onto the (possibly empty) snapshot.

This is a separate state store from the Observer's hair-trait profile
described in [`chat-orchestration.md`](chat-orchestration.md) — that one is
in-memory and per-process; this one is Supabase-backed and durable.

## The guest's words behind each label (phase 4a)

Both prompts now end with a request for `quotes`: for each label that is on,
the customer's exact words that show it (`QUOTES_FORMAT`). A quote is not a
condition for a label, so the fixed plan routes on the same labels as before.
`DETECTION_PROMPT` itself is unchanged, so Phase 1 and the enrichment scripts
read the same text.

The harness saves each label as a situation record (`app/chat/situation/`),
but only when its quote is in the guest's own messages, word for word. These
records belong to the guest, not to one chat, so later chats can read them. When
the caller gives the detector the situation text (`known`), the detector also
reports `corrections`: a known label that the guest now says is not true. Then
the harness supersedes the earlier record. The fixed plan does not give the
detector the text; the loop of phase 4b will. See `docs/REBUILD_PLAN.md`,
section 5.6.

## Where this connects to customer data

[`enrichment-klaviyo.md`](enrichment-klaviyo.md) covers a pipeline that
appears to run this same kind of signal judging against Klaviyo guest
data, outside the live chat path — worth reading alongside this file if
you're trying to improve detection accuracy from real conversation data.
