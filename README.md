# Concierge — Emerson AI Hair Concierge

This is the backend for Emerson Hair and Beauty's AI concierge. It chats with
curly-hair customers, tracks their hair state across a session, and
recommends routines and products from Emerson's own catalog, in Emerson's
brand voice.

The backend is a FastAPI app (`app/main.py`). It has two live surfaces:

- **The main app** (`app/main.py`) — chat, recommendations, alerts, user
  routes. This is what `render.yaml` deploys as `concierge-api`.
- **Phase 1** (`app/phase1_main.py`) — a separate, feature-flagged
  personalized-plan service, gated by `PHASE1_ENABLED`. `render.phase1.yaml`
  deploys this as `concierge-phase1-api`. See the files in
  [`docs/phase1/`](docs/phase1/) for its full spec.

## Architecture at a glance

**There are three ways to talk to this system.**

1. `POST /api/advisor/chat/stream` — the customer chat. The website and the
   app call only this chat route. It runs the fixed plan
   (`app/chat/turn/fixed_plan.py`): signal and intent detection,
   the decision engine, the thesis step, the JTE delivery plan, the product
   search, and the brand-voice reply writer. The loop
   (`app/chat/turn/loop.py`), where a model calls the same tools, is built
   but not live; see [`docs/chat-orchestration.md`](docs/chat-orchestration.md). See
   [`docs/decision-state-and-tone.md`](docs/decision-state-and-tone.md),
   [`docs/signal-detection.md`](docs/signal-detection.md), and
   [`docs/session-intent.md`](docs/session-intent.md).
2. `POST /orchestrator/run-orchestrator` — not a chat turn. A one-shot
   pipeline that turns quiz answers into a routine. See
   [`docs/chat-orchestration.md`](docs/chat-orchestration.md).

The old chats (`/api/chat` and `/api/web/chat`) were deleted on 3 December
2026. Git history keeps them. The plan to rebuild the chat as tools is in
[`docs/REBUILD_PLAN.md`](docs/REBUILD_PLAN.md).

- **Alerts** — turn signals plus weather into proactive prompts. The daily
  cron runs the rules through `POST /api/scenarios/run`, and the chat harness
  runs `app/tracking/alerts/chat_alerts.py` after each turn's signals are known.
  Only the daily run uses the weather. The chat alerts do not look it up.
  Documented in [`docs/ROADMAP.md`](docs/ROADMAP.md).
- **Tone checks** — the word checks (`app/core/voice_check.py`, re-exported by
  `scripts/review/tone_rules.py`) run on every live reply in `harness.stream_turn`
  and log violations to the turn record; the reply judge
  (`scripts/review/tone_judge.py`) serves the review scripts. The Simasia tone
  model was deleted on 3 December 2026.

- **Recommendations** — a Pinecone-backed product search over Emerson's
  catalog. See [`docs/recommendations.md`](docs/recommendations.md).

Supporting subsystems:

- [`docs/clarification.md`](docs/clarification.md) — follow-up questions
  when the system is not confident enough to answer directly.
- [`docs/review-tooling.md`](docs/review-tooling.md) — the human review loop
  the brand expert uses to approve or reject draft replies.
- [`docs/enrichment-klaviyo.md`](docs/enrichment-klaviyo.md) — the pipeline
  that connects Klaviyo customer exports to signal detection.
- [`docs/testing.md`](docs/testing.md) — what is actually tested, and how to
  run it.
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — the features planned for later, and
  the record of the environmental factors (hard water, sweat) and the alerts
  pipeline.
- [`docs/TONE_HANDOFF.md`](docs/TONE_HANDOFF.md) — the narrative history of
  the tone system: what broke, what was learned, and why.
- [`docs/PUSH_NOTIFICATIONS_SETUP.md`](docs/PUSH_NOTIFICATIONS_SETUP.md) — web
  push setup.
- [`docs/telemetry-shopify-integration-brief.md`](docs/telemetry-shopify-integration-brief.md) —
  what the telemetry module tracks, and the staged low-friction Shopify integration plan.
- [`docs/shopify-attribution-integration-guide.md`](docs/shopify-attribution-integration-guide.md) —
  step-by-step technical guide (`theme.liquid`, webhook, Custom Web Pixel, and verification commands) for Shopify order attribution.

Old outputs live in `data/`: review pages and comparison reports in
`data/reports/`, the product spreadsheets in `data/catalogue/`, and recorded
Phase 1 runs in `data/phase1_runs/`.

## How the AI behaves: one folder

Everything that shapes how the AI behaves, for the chat and the quiz, is in
[`app/core/behaviour/`](app/core/behaviour/), one file for each part:

```
app/core/behaviour/
  ai_models.py       which model does which job, and its effort
  limits.py          model steps, seconds, questions in a row, messages read
  switches.py        the engine, the default country, the thesis step
  voice_rules.py     the words and marks that a reply never uses
  prompts/           every prompt that a model reads, one file for each reader:
    loop.py            the loop model and its tool descriptions
    detectors.py       the signal detector and the intent detector
    fixed_plan.py      the question steps of the fixed plan
    blog_reader.py     the blog reader
    blog_map.py        the map builder of the blog (a script, before any chat)
    writer.py          the reply writer, with the history of why it reads as it does
    quiz.py            the quiz routine and its product search
    telemetry.py       the background conversation theme and job-to-be-done tagger
```

To change how the AI behaves, change the file for that part. The modules
import each name from its file and fill in the templates, and
`tests/test_behaviour.py` fails if a module keeps its own copy of a prompt.
Mrs Eve's knowledge (the decision states, the guards), the blog and the quiz
answer tables stay with their own code; `app/core/behaviour/__init__.py` says
where.

## Where things live

The folders go from broad to narrow. `app/` holds three feature groups and
`core/`. Each group holds its features, and each feature holds its own route
(`route.py`), its own data models (`models.py`), and its other files. Code that
many features use lives in `app/core/`, and code in `app/core/` never imports
a feature.

```
app/
  main.py, phase1_main.py   the two apps that Render starts
  core/             shared code: the behaviour manifest (behaviour/), config,
                    model calls (llm), Supabase, the database helpers, the
                    product catalogue (Pinecone), environment (weather, hard
                    water, sweat), error logging, word-for-word quote checks (text)
  chat/             the advisor chat
    route.py        POST /api/advisor/chat/stream: saves the message, picks the engine
    search_route.py POST /search/products
    models.py       the data models of the chat, and the TurnContext that every tool reads
    knowledge/      Mrs Eve's rules as data (one entry for each decision state), the routine
                    steps and their catalogue categories, the blog posts, and the map of
                    the blog (what each post teaches, built by scripts/catalogue/build_blog_map.py)
    situation/      what the concierge remembers: read.py (tools may read), write.py (harness only)
    turn/           runs one turn:
      fixed_plan.py     the tools below, in one fixed order (the live site)
      loop.py           the loop: a model reads the situation and calls the tools (not live yet)
      loop_calls.py     the three tools that the loop model can call, and what code does for each
      system_prompt.py  what the loop model reads
      harness.py        the work of every turn: the chat messages, every save
      turn_record.py    the record of each turn (Supabase `executions` table)
      product_cards.py  the products that the reply names, shaped for the website
    tools/          one folder for each tool, with a tool.py (input, output, run);
                    registry.py lists them:
      get_history/       1  the profile, and what earlier turns remember
      detect_signals/    2  signal detector and intent detector
      generate_thesis/   3  thesis step (one question when the cause is unclear); fixed plan only
      retrieve_evidence/ 3  a reader finds evidence in the map of the Emerson blog; loop only
      build_strategy/    4  decision engine (Mrs Eve's rules)
      delivery_plan/     5  JTE delivery plan
      search_products/   6  product search and stock check
      compose_response/  7  reply writer
      email_routine/        validates and queues sending the guest's routine via Resend
  routine/          builds routines and plans
    quiz/             the quiz-to-routine generator
    email/            direct customer routine emails via Resend
    plans/            Phase 1 personalised plans
    recommendations/  product picks and push messages
  tracking/         follows the guest over time
    hair_events/      hair events and vitals
    alerts/           alert rules, chat alerts, the daily alert run
    user/             wash log and location
    telemetry/        usage themes, product view/click/purchase tracking, Shopify, Klaviyo & team email alerts
scripts/            tools that you run by hand
  catalogue/        index and merge the product matrix, the Emerson blog corpus
  replay/           replay real sessions
  review/           Mrs Eve's reviews: the scripts, the word checks, the reply judge
  phase1/           Phase 1 checks
  enrichment/       WhatsApp enrichment for Klaviyo
  telemetry/        backfill conversation themes and print Markdown telemetry reports
  sql/              table definitions for Supabase
tests/              tests and demo scripts; tools/, turn/ and loop/ follow app/chat/ (see docs/testing.md)
docs/               documentation, and the rebuild plan
data/               recorded outputs and source data
```

## API surface

| Router | Mounted at | Routes |
|---|---|---|
| `app/chat/route.py` | `/api/advisor` | `POST /chat/stream` (the customer chat) |
| `app/tracking/hair_events/route.py` | `/api` | `POST /event`, `GET /vitals/{user_id}`, `GET /events/{user_id}`, `DELETE /session/{session_id}` |
| `app/routine/quiz/route.py` | `/orchestrator` | `POST /run-orchestrator`, `GET /routine/{user_id}` |
| `app/routine/email/route.py` | `/api/routine` | `POST /email` (sends a guest's saved quiz or chat routine via Resend; it takes no email text, and each address and user has a daily limit). With `kind: "check_in"` it sends a check-in about the latest chat, and needs `CHECK_IN_KEY` in the `X-Check-In-Key` header; `CONCIERGE_CHAT_URL` adds a button to the chat |
| `app/routine/recommendations/route.py` | `/api` | `GET /recommendations/{user_id}`, `POST /push/subscribe`, `DELETE /push/subscribe` |
| `app/tracking/alerts/route.py` | `/api/scenarios` | `POST /run` (the daily cron entry point for alert rules) |
| `app/chat/search_route.py` | `/search` | `POST /products` |
| `app/tracking/user/route.py` | `/api/user` | `POST /wash`, `POST /location`, `GET /alerts`, `POST /alerts/{alert_id}/read` |
| `app/tracking/telemetry/route.py` | `/api/telemetry` | `POST /events`, `GET /go`, `POST /webhooks/shopify/orders-paid`, `GET /summary`, `GET /themes`, `GET /products`, `GET /gaps` |
| `app/routine/plans/runtime.py` | — (Phase 1, mounted only if `PHASE1_ENABLED=true`) | see `docs/phase1/PHASE1_API_CONTRACT.md` |

## Running locally

1. Create and activate a Python virtual environment, then install
   dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python3 -m pip install -r requirements.txt
   ```

2. Create `app/.env` with the keys the code actually reads. As of this
   writing, that is:

   ```
   LLM_PROVIDER=openai        # or "gemini"
   OPENAI_API_KEY=
   GEMINI_API_KEY=
   PINECONE_API_KEY=
   PINECONE_INDEX=
   SUPABASE_URL=
   SUPABASE_KEY=              # the publishable key
   SUPABASE_SECRET_KEY=       # the secret key; server only; for situation_records and the turn records
   # Optional: each value below overrides its default in app/core/behaviour/.
   CONCIERGE_ENGINE=loop      # "loop" (default) or "fixed"
   DEFAULT_COUNTRY=UAE        # the country of a guest who saved no location
   LOOP_MODEL=gpt-6-luna      # the loop model, and LOOP_EFFORT its reasoning effort
   EVIDENCE_MODEL=gpt-6-luna  # the model that reads the blog
   SIGNAL_MODEL=gpt-6-luna    # the signal detector, and SIGNAL_EFFORT its reasoning effort
   SERVICE_TIER=priority      # OpenAI's fast tier for the calls with an effort; empty turns it off
   LLM_LOG_FILE=              # optional, local only: log every model call to this file.
                              # The lines hold the guests' words, so never set it on Render.
   WEATHER_API_KEY=
   OPEN_WEATHER_API_KEY=
   VAPID_PRIVATE_KEY=
   KLAVIYO_PRIVATE_API_KEY=
   KLAVIYO_LIST_ID=
   ```

   Never commit this file — `.gitignore` already excludes `.env` and
   `.env.*`, keeping only `.env.example`-style files.

3. Run the main app:

   ```bash
   uvicorn app.main:app --reload
   ```

   Or run Phase 1 on its own:

   ```bash
   python3 -m pip install -r requirements-phase1.txt
   PHASE1_ENABLED=true uvicorn app.phase1_main:app --reload
   ```

4. Run the tests. This command runs every offline test and exits with code 1
   on a failure:

   ```bash
   python -m pytest tests
   ```

   Add `--live` to also run the tests that call real services. See
   [`docs/testing.md`](docs/testing.md).

## Open questions

These surfaced while writing this documentation and were deliberately left
unresolved rather than guessed at:

- **Two chat orchestrators — resolved.** The web chat orchestrators were
  deleted on 3 December 2026. `app/routine/quiz/generator.py` stays as the
  quiz-to-routine generator.
- **"Empath" naming — resolved.** "Empath" was the internal name of the old
  `POST /api/chat`. That chat was deleted on 3 December 2026.
- **The decision-state engine — resolved.** It now serves customers through
  `POST /api/advisor/chat/stream`.
- **Two tables the code expected didn't exist in Supabase — fixed.** Confirmed
  missing by querying the live database directly (2026-10-21):
  `push_subscriptions` (read/written by
  `app/routine/recommendations/push_service.py`, for Web Push) and
  `routine_recommendations` (backing `GET
  /api/recommendations/{user_id}`'s adaptive-nudges feature). The fix already
  existed in the repo, unused — `scripts/sql/01_recommendations_tables.sql`. Ran it
  against the live database on 2026-10-21; both tables now exist.
