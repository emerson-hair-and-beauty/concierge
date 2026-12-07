# Clarification

`app/chat/tools/generate_thesis/clarification_generator.py` — one LLM call.
When signal detection can't confidently place a customer's message, this
writes one short clarifying question plus 3-4 plain-language answer
options (always ending in "Not sure — it just feels off"), each mapped to
one of the six signals from [`signal-detection.md`](signal-detection.md).
The prompt is explicit that options must read like "a knowledgeable friend
speaking, not a medical form," and must quote the customer's own wording
back to them.

On any failure, it falls back to a fixed, hand-written version of the same
question covering four of the six signals, rather than raising.

Its only caller is the old question gate in `app/chat/turn/fixed_plan.py`.
The gate runs only when the thesis step is off (`THESIS_CLARIFY=0`), so the
live chat does not reach it today. Phase 6 of
[`REBUILD_PLAN.md`](REBUILD_PLAN.md) deletes it. See also
[`decision-state-and-tone.md`](decision-state-and-tone.md).
