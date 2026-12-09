# Chat orchestration

There is one chat and one quiz flow. The old chats (`/api/chat` and
`/api/web/chat`) and their orchestrators were deleted on 3 December 2026. Git
history keeps them.

## The advisor chat

`POST /api/advisor/chat/stream` (`app/chat/route.py`) is the only chat
route. The website and the app call it. The route saves the guest's message
and streams the turn:

- The harness (`app/chat/turn/harness.py`) loads the history and the curl
  profile, and does every save.
- An engine runs the tools of the chat. `CONCIERGE_ENGINE` picks it, `loop` by
  default since 8 December 2026. A request can ask for another engine with its
  `engine` field.
  - The fixed plan (`app/chat/turn/fixed_plan.py`) runs the tools in one fixed
    order. It takes a turn that the loop cannot finish.
  - The loop (`app/chat/turn/loop.py`) lets a model (`gpt-6-luna`, no reasoning) read the
    guest's situation, make its guesses, and call the tools that it chooses:
    `retrieve_evidence` (the Emerson blog), `build_strategy`, `search_products`
    and `compose_response`
    (`app/chat/turn/loop_calls.py`). Its instructions are in
    `app/core/behaviour/prompts/loop.py`, and `app/chat/turn/system_prompt.py` fills them
    in. On a time-out, a model error, or too many
    steps, the fixed plan takes the turn. The owner took it live on
    8 December 2026, before the phase 5 test (`docs/REBUILD_PLAN.md`, D13).
- The website's profile builder saves the curl profile in `user_metadata`,
  and the harness reads it from there. The first message after the builder
  can carry `intake`: the main concern and the products in use
  (`app/chat/turn/intake.py`). The harness saves them as facts before the
  engine runs. In the loop, the first reply after the builder asks one
  question, and the next reply advises.

Each tool has its own folder in `app/chat/tools/`, with a `tool.py`: an input,
an output, and one `run` function. `app/chat/tools/registry.py` lists them.

| Step | Tool | What it does |
|---|---|---|
| 1 | `get_history/` | What the chat remembers from earlier turns: past signals and past decision states, read through `app/chat/situation/read.py` |
| 2 | `detect_signals/` | The signal detector and the intent detector |
| 3 | `generate_thesis/` | The thesis step, which can ask one question (the fixed plan only) |
| 3 | `retrieve_evidence/` | A reader model reads the Emerson blog posts that bear on the question, and returns findings (the loop only) |
| 4 | `build_strategy/` | The decision engine (Mrs Eve's rules) |
| 5 | `delivery_plan/` | The JTE delivery plan |
| 6 | `search_products/` | The product search and the stock check |
| 7 | `compose_response/` | The reply writer |

After the reply, `app/chat/turn/product_cards.py` finds the products that the
reply names. The harness saves the chat messages, the memory
(`app/chat/situation/write.py`), and a record of each turn
(`app/chat/turn/turn_record.py`). A tool never saves anything.
See [`decision-state-and-tone.md`](decision-state-and-tone.md),
[`signal-detection.md`](signal-detection.md), and
[`session-intent.md`](session-intent.md).

The harness (`app/chat/turn/harness.py`, `stream_turn`) runs the deterministic
voice word checks (`app/core/voice_check.py`) on every final reply and runs
`app/tracking/alerts/chat_alerts.py` for both engines after each turn's signals
are known. The chat alerts do not look up the weather. The chat does not look up
the weather at any step.

## The quiz-based routine generator

`app/routine/quiz/generator.py` is not a chat. It is wired to
`POST /orchestrator/run-orchestrator` (`app/routine/quiz/route.py`). It takes a
one-shot `OrchestratorInput` (`app/routine/quiz/models.py`): a completed
hair-profile questionnaire, not a conversation. It runs a straight-line
pipeline: `collateAdvice` → `generateRoutine` → `createRecommendations`, and
saves the result as the user's active routine via `db.save_routine`.
`GET /orchestrator/routine/{user_id}` reads it back.

The routine generator also runs the decision engine from the advisor chat
(`build_form_strategy`). The optional `concerns` field holds signal names from
form checkboxes. Code sets the signals from these names, and the intent is
fixed, so this step uses no LLM. The engine output does three things:

- A `strategy` event tells the client the decision state and the step rules.
- `routine_prompt` gets the step count and the steps to include or leave out.
- `createRecommendations` reranks the products of each step with the same
  `rerank_products` rule as the advisor chat
  (`app/chat/tools/search_products/search.py`).

Callers that send no `concerns` still get a strategy from the profile alone.
