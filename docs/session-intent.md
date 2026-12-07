# Session intent

Lives in `app/chat/tools/detect_signals/intent_detector.py`. One LLM call
(`detect_intent()`) classifies the last 10 messages of a conversation
across five dimensions:

- `journey_state` — discovering / diagnosing / evaluating / conversion_ready
  / reassurance / post_purchase / troubleshooting
- `intent_clarity` — low / medium / high
- `confidence_level` — certain / unsure / overwhelmed
- `friction_score` — low / moderate / high
- `emotional_state` — frustrated / hopeful / neutral / fatigued

`process_session_intent()`, in the same file, wraps this into a
`SessionIntent` object (defined in
`app/chat/models.py` — this module's output type is
owned by decision_state, not by session_intent itself).

On any detector exception, it returns a fixed neutral default
(`discovering` / `low` / `unsure` / `low` / `neutral`) rather than raising.

Its only caller in the app is the `detect_signals` tool
(`app/chat/tools/detect_signals/tool.py`), so session intent detection runs on
every turn of the customer chat, in both engines. See
[`decision-state-and-tone.md`](decision-state-and-tone.md). It also runs in
several offline scripts
(`scripts/replay/replay_whatsapp.py`, `tests/chat_demo.py`,
`tests/demo_pipeline.py`, `tests/qa_scenarios.py`).
