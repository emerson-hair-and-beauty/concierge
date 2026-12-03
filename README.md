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
   app call only this chat route. It runs the decision-state pipeline
   (`app/concierge/pipeline.py`): signal and intent detection,
   the decision engine, the thesis step, the JTE delivery plan, the product
   search, and the brand-voice reply writer. See
   [`docs/decision-state-and-tone.md`](docs/decision-state-and-tone.md),
   [`docs/signal-detection.md`](docs/signal-detection.md), and
   [`docs/session-intent.md`](docs/session-intent.md).
2. `POST /orchestrator/run-orchestrator` — not a chat turn. A one-shot
   pipeline that turns quiz answers into a routine. See
   [`docs/chat-orchestration.md`](docs/chat-orchestration.md).
3. **The dashboard chat** (`dashboard.py`, run with `streamlit run
   dashboard.py`) — internal tooling. It drives the same pipeline by hand,
   with a blind A/B mode to compare tone variants.

The old chats (`/api/chat` and `/api/web/chat`) were deleted on 3 December
2026. Git history keeps them. The plan to rebuild the chat as tools is in
[`docs/REBUILD_PLAN.md`](docs/REBUILD_PLAN.md).

- **Alerts** — turn signals plus weather into proactive prompts. The daily
  cron runs the rules through `POST /api/scenarios/run`. The chat-time code
  is in `app/alerts/chat_alerts.py`, but no chat calls it yet.
  Documented in [`docs/ROADMAP.md`](docs/ROADMAP.md).
- **Tone checks** — the word checks (`app/tone/tone_rules.py`) and the
  reply judge (`app/tone/tone_judge.py`) serve the review scripts. The
  live reply path does not run them yet. The Simasia tone model was deleted
  on 3 December 2026.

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
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — environmental factors (hard water,
  sweat) and the alerts pipeline.
- [`docs/TONE_HANDOFF.md`](docs/TONE_HANDOFF.md) — the narrative history of
  the tone system: what broke, what was learned, and why.
- [`docs/PUSH_NOTIFICATIONS_SETUP.md`](docs/PUSH_NOTIFICATIONS_SETUP.md) — web
  push setup.

Old outputs live in `data/`: review pages and comparison reports in
`data/reports/`, the product spreadsheets in `data/catalogue/`, and recorded
Phase 1 runs in `data/phase1_runs/`.

## Where things live

Each folder in `app/` holds one feature. Code that is shared by many
features lives in `app/core/`. Business code never imports from `app/api/`.

```
app/
  main.py, phase1_main.py   the two apps that Render starts
  api/              web routes only
  core/             shared plumbing: config, model calls (llm), Supabase,
                    the database helpers, the product catalogue (Pinecone),
                    weather and hard water, error logging
  concierge/        the advisor chat
    pipeline.py     runs the tools below in order
    models.py       the data models of the chat
    turn_record.py  the record of each turn (Supabase `executions` table)
    product_cards.py  the products that the reply names, shaped for the website
    tools/          one folder for each tool of the chat:
      get_history/       1  profile, past signals, past states, pending question
      detect_signals/    2  signal detector and intent detector
      generate_thesis/   3  thesis step (one question when the cause is unclear)
      build_strategy/    4  decision engine (Rita's rules)
      delivery_plan/     5  JTE delivery plan
      search_products/   6  product search and stock check
      compose_response/  7  reply writer
  routine/          the quiz-to-routine generator
  alerts/           alert rules, chat alerts
  plans/            Phase 1 personalised plans
  recommendations/  push notifications and adaptive nudges
  hair_events/      hair events and vitals
  tone/             word checks and the reply judge
  review/           Rita's review store and prompt versions
scripts/            offline tools: replays, reviews, the catalogue indexer
tests/              tests and demo scripts (see docs/testing.md)
sql/                table definitions for Supabase
docs/               documentation, and the rebuild plan
data/               recorded outputs and source data
```

## API surface

| Router | Mounted at | Routes |
|---|---|---|
| `app/api/advisor_chat.py` | `/api/advisor` | `POST /chat/stream` (the customer chat) |
| `app/api/events.py` | `/api` | `POST /event`, `GET /vitals/{user_id}`, `GET /events/{user_id}`, `DELETE /session/{session_id}` |
| `app/api/routine.py` | `/orchestrator` | `POST /run-orchestrator`, `GET /routine/{user_id}` |
| `app/api/recommendations.py` | `/api` | `GET /recommendations/{user_id}`, `POST /push/subscribe`, `DELETE /push/subscribe` |
| `app/api/scenarios.py` | `/api/scenarios` | `POST /run` (the daily cron entry point for alert rules) |
| `app/api/search.py` | `/search` | `POST /products` |
| `app/api/user.py` | `/api/user` | `POST /wash`, `POST /location`, `GET /alerts`, `POST /alerts/{alert_id}/read` |
| `app/plans/runtime.py` | — (Phase 1, mounted only if `PHASE1_ENABLED=true`) | see `docs/phase1/PHASE1_API_CONTRACT.md` |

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
   SUPABASE_KEY=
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

4. Run the real test suite — see
   [`docs/testing.md`](docs/testing.md) for which files in `tests/` are
   actual tests versus demo scripts.

## Open questions

These surfaced while writing this documentation and were deliberately left
unresolved rather than guessed at:

- **Two chat orchestrators — resolved.** The web chat orchestrators were
  deleted on 3 December 2026. `app/routine/generator.py` stays as the
  quiz-to-routine generator.
- **"Empath" naming — resolved.** "Empath" was the internal name of the old
  `POST /api/chat`. That chat was deleted on 3 December 2026.
- **The decision-state engine — resolved.** It now serves customers through
  `POST /api/advisor/chat/stream`.
- **Two tables the code expected didn't exist in Supabase — fixed.** Confirmed
  missing by querying the live database directly (2026-10-21):
  `push_subscriptions` (read/written by
  `app/recommendations/push_service.py`, for Web Push) and
  `routine_recommendations` (backing `GET
  /api/recommendations/{user_id}`'s adaptive-nudges feature). The fix already
  existed in the repo, unused — `sql/01_recommendations_tables.sql`. Ran it
  against the live database on 2026-10-21; both tables now exist.
