# Rebuild plan: tools and a ReAct loop

Written 1 December 2026 on branch `ship-decision-fix`. Every citation is
`file:line` at that commit (`6b9d8ea`) plus the files that are not committed yet.
Line numbers move when code changes, so check a citation before you edit it.

This plan has three parts:

1. What runs today, and what is wrong with it (sections 1–3).
2. The target design (sections 4–5).
3. A full list of the files, and what happens to each one, then the order of the
   work (sections 6–9).

---

## 0. Decisions already made

You gave these answers on 1 December 2026. The plan follows them.

| Question | Answer |
|---|---|
| Which model runs the loop? | `o3` at `low` effort. This is the same model and effort as the thesis step today (`app/agents/llm_call/provider.py:78-79`). |
| What stays as code? | The decision engine and the JTE stay as code. The model calls them as tools and treats their results as facts. |
| How do we roll out? | Side by side. The new loop lives next to the current pipeline. We compare both on the focus-group data before we switch. |

### Conflicts to settle before the work starts

- **`CLAUDE.md` rule 5 conflicts with this plan.** The rule says: "Use the model
  only for judgment calls … not for routing." A ReAct loop uses the model to pick
  the next step, which is routing. Your instruction is more recent, so this plan
  follows it. Rule 5 needs new words. A proposal: "The model picks which tool to
  use. Code enforces the limits, writes the data, and holds the expert rules."
- **`CLAUDE.md` rule 6 sets a budget of 4,000 tokens for each task.** This plan,
  and the reading that it needed, went far past that budget. A rebuild of this size
  cannot fit in 4,000 tokens per task. Change the budget for this work, or split the
  work into the phases in section 8 and treat each phase as one task.
- **A real customer chat is in git.** `_chat.txt` (5,653 bytes, added in commit
  `2cf16a1`) is a WhatsApp export with customer names in it. Section 8, phase 2,
  removes it. You must decide if git history must also be rewritten (decision D4).

---

## 1. What runs today

### 1.1 Live entry points

| Service | File | Deploy file |
|---|---|---|
| Main API | `app/main.py:14-45` | `render.yaml:1-22`, `Dockerfile:1-17` |
| Phase 1 plan API | `app/phase1_main.py:13-22` | `render.phase1.yaml:1-14` |

`app/main.py:27-34` mounts eight routers. Phase 1 mounts only when
`PHASE1_ENABLED=true` (`app/main.py:36-37`).

### 1.2 The live chat path, step by step

The website calls `POST /api/advisor/chat/stream`. One message goes through these
steps:

1. **Load history.** `_get_history` reads the in-memory cache, or reads
   `chat_messages` after a restart (`app/api/advisor_chat.py:51-63`).
2. **Save the guest message** before any model call
   (`app/api/advisor_chat.py:124-128`).
3. **Build the profile** from `user_metadata`. Missing values become "medium" or
   "3B" (`app/api/advisor_chat.py:79-105`).
4. **Build the environment.** Only hard water is set. Humidity and heat stay empty
   (`app/api/advisor_chat.py:108-118`).
5. **Run the pipeline** `run_concierge_pipeline`
   (`app/services/decision_state/pipeline.py:339-461`):
   1. Read the earlier decision states of the session in a thread (`:352`).
   2. Run the signal detector and the intent detector at the same time
      (`:353-356`). Each one is a model call. The signal detector also starts a
      second "fallback" model call on every message
      (`app/services/session_signal/signal_detector.py:128-139`).
   3. Old clarification gate. It runs only when `THESIS_CLARIFY=0`
      (`pipeline.py:362-371`). The default is `1`
      (`app/services/thesis/thesis_reasoner.py:29`), so this gate never runs in
      production.
   4. **Decision engine** (code): `build_strategy_payload` (`pipeline.py:382`,
      `app/services/decision_state/decision_engine.py:378-416`).
   5. Save the answer to the last thesis question in the background
      (`pipeline.py:384-394`).
   6. **Thesis step** (an `o3` call): it can ask one question instead of advice
      (`pipeline.py:397-409`, `thesis_reasoner.py:205-236`).
   7. Save the decision state (`pipeline.py:411-415`).
   8. **JTE** (code): `resolve_delivery_plan` (`pipeline.py:422`,
      `app/services/decision_state/jte.py:27-148`).
   9. **Product search** when products are not hidden (`pipeline.py:428-432`):
      Pinecone search, expert first choices, a rerank, then a live Shopify stock
      check. It keeps a maximum of 5 products (`pipeline.py:261-302`).
   10. **Reply writer** (a `gpt-4.1` call, streamed): `compose_response`
       (`pipeline.py:437-451`, `app/services/decision_state/response_composer.py:589-645`).
   11. **Product cards** for the products that the reply names
       (`pipeline.py:453-459`).
6. **Save the reply** (`app/api/advisor_chat.py:169-171`).

The stream sends one JSON object on each line. The event types are `status`,
`clarification`, `thesis`, `strategy`, `delivery_plan`, `content`,
`token_usage`, `products`, and `error` (`pipeline.py:349, 368, 402, 408, 416,
423, 431, 435, 451, 456`; `advisor_chat.py:163-166`). The website reads these
events. **The new loop must send the same events**, so the website does not change.

### 1.3 Model calls on one advice turn today

| Call | Model | Where |
|---|---|---|
| Signal detector | `gpt-4.1-mini` | `signal_detector.py:132`, `provider.py:30` |
| Fallback signal detector | `gpt-4.1-mini` | `signal_detector.py:128-130` |
| Intent detector | `gpt-4.1-mini` | `app/services/session_intent/intent_detector.py:57` |
| Thesis reasoner | `o3`, low effort | `thesis_reasoner.py:220`, `provider.py:78-79` |
| Reply writer | `gpt-4.1` | `response_composer.py:643`, `provider.py:42` |
| Product search embedding | `text-embedding-3-small`, 384 dimensions | `provider.py:43-44` |

### 1.4 Other chat surfaces that still exist

| Route | Code | Status |
|---|---|---|
| `POST /api/chat`, `/chat/stream`, `/chat/warmup` | `app/api/chat.py:59-283`, `app/agents/empath_diagnostic.py` | Mounted (`app/main.py:29`). One model call. No decision engine. |
| `POST /api/web/chat`, `/chat/stream` | `app/web_chat_agent/router.py:47-106`, `app/web_chat_agent/orchestrator.py` | Mounted (`app/main.py:33`). Observer plus triage. **This is the only chat path that runs the alerts** (`app/web_chat_agent/orchestrator.py:124-135`). |
| `POST /orchestrator/run-orchestrator` | `app/api/orchestrator.py:7-17`, `app/agents/orchestrator.py:72` | Mounted. A quiz-to-routine generator, not a chat. It uses the decision engine (`app/agents/orchestrator.py:37-44`). |
| `streamlit run dashboard.py` | `dashboard.py` | An internal test bench for the pipeline. |

The README says that the decision pipeline is not open to customers
(`README.md:50-57`). That is no longer true. `advisor_chat.py` now serves it.

---

## 2. Problems that this plan fixes

### 2.1 Problems from the focus group (29 November 2026)

| Problem | Cause in the code |
|---|---|
| The concierge jumps to buildup. It does not look at porosity, density, or what the guest already tried. | The signal detector sees only the last 10 messages and no profile (`session_signal_service.py:15`, `signal_detector.py:118-123`). The engine then turns `buildup_present` or `coated_feel` into `reset_first` (`decision_engine.py:76-82`). The profile can only shape the result after the signal fires. |
| It ignores "I clarified last week." | The signal `clarified_recently` exists (`app/services/decision_state/models.py:33`) and the engine uses it (`decision_engine.py:69-82`). The detector did not set it. A separate small model reads the chat without the full context. |
| It shows one product for each step. | The JTE sets `product_exposure = "selective"` on almost every path (`jte.py:37-121`). The writer then gives the model only the first product (`response_composer.py:571`) and says "You may reference one product only" (`response_composer.py:75`). The search keeps only 5 products for the whole turn (`pipeline.py:302`). |

### 2.2 Problems in the code

| Problem | Where |
|---|---|
| One file fixes the order of every step, so a change to one step can break the turn. | `pipeline.py:339-461` |
| Three chat systems and four files that look like orchestrators. | Section 1.4; `docs/chat-orchestration.md:3-56` |
| Dead code with no callers. | Section 6 marks each file with **DELETE** |
| Private names are imported across modules. | `thesis_reasoner.py:27` imports `_DECISION_EXPLANATIONS`; `app/services/plans/generator.py:88` imports `_DETECTION_PROMPT`; `dashboard.py:25, 33` import `_STRUCTURAL_PRIORITY_STATES` and `_fetch_candidate_products`; `scripts/train_emerson_tone.py` and `scripts/check_corpus_separation.py` import `_artifact_path`, `_embedding_key`, and `_read_config` from `tone_guard.py` |
| Services import from the API layer. | `app/services/db_service.py:7` imports `app.api.models.HairEvent`; `app/agents/orchestrator.py:8` imports `_build_profile` from `app.api.advisor_chat` |
| The same list is in two places. | `SIGNAL_NAMES` at `signal_detector.py:6-15` and `signal_state.py:9-18` |
| Three dictionaries describe the same 8 decision states. | `pipeline.py:30-39` (search words), `response_composer.py:154` (notes for the writer), `thesis_reasoner.py:35-42` (the cause of each path) |
| A read path can delete the product index. | `app/pinecone_config.py:30-39` deletes and creates the index again when the size is not 384 |
| A route returns a coroutine, not a result. | `app/api/search.py:20` calls the async `query_products` without `await` |
| A wrapper ignores its arguments. | `app/agents/llm_call/llm_call.py:4` takes `model` and `max_retries` and ignores both. Every caller that passes a model name gets the default model. |
| The tone check is not in the live path. | `pipeline.py:448` calls `compose_response` with no `tone_floor` and no `candidates`, so `tone_guard` and `tone_rules` never run on live replies (`response_composer.py:633-644`) |
| Climate advice cannot use the weather. | `advisor_chat.py:108-118` never sets `humidity_level`. `climate_control_first` can fire only from the profile (`decision_engine.py:355-358`). |
| A conversation summary is never passed. | `run_concierge_pipeline` accepts `conversation_summary` (`pipeline.py:345`). `advisor_chat.py:142-145` never sends it. |
| Tests do not fail loud. | 11 `test_*.py` files have no `assert`. They print PASS or FAIL. Some newer files exit with code 1 on failure, but there is no single test command. See section 6.12. |
| Generated files and caches are in git. | 13 tracked `__pycache__` files; 7 run outputs in `tests/`; HTML and Markdown reports at the repo root |

---

## 3. What we keep, and why

These parts work and have tests. The rebuild moves them. It does not rewrite them.

- **The decision engine** (`decision_engine.py`, 416 lines). It holds Rita's
  expert rules. `tests/test_decision_routing.py` has 59 asserts.
- **The JTE** (`jte.py`, 148 lines). The plan changes only the product limits.
- **The product search rules**: the expert first choices (`pipeline.py:173-258`),
  the rerank (`pipeline.py:112-170`), and the stock check
  (`app/services/decision_state/stock_check.py`).
- **The single-call reply writer** (`response_composer.py:365-416`, `:894-929`).
  Your own test compared one call against two calls. One call scored 4.36. Two
  calls scored 4.03, and only 41% of the facts survived the second call
  (`chained_comparison_v2.md:3-5`). So the new loop must **not** send its notes
  through the two-call voice pass (`response_composer.py:830-891`). It fills the
  single-call prompt.
- **The question rules** (`thesis_reasoner.py:177-195`): a maximum of 2 questions
  in a row, at least 2 tap options, and a lead-in sentence.
- **Tone tools**: `tone_rules.py` (exact word checks), `tone_guard.py` with
  `app/simasia_emerson_head.joblib` (a trained tone score), and `tone_judge.py` (a
  `gpt-5` judge, `tone_judge.py:48`, for offline tests).
- **Persistence**: `chat_messages`, `signal_events`, `decision_state_events`, and
  `thesis_answers`.

---

## 4. Target design

### 4.1 One rule for the whole design

> The model picks the next step. Code holds the expert rules, enforces the limits,
> and writes the data.

The model never writes to the database. The model never invents a product. The
model cannot ask more than 2 questions in a row. Code makes these rules true, not
the prompt.

### 4.2 Folder layout

```
app/
  main.py                    one FastAPI app (Phase 1 stays a second app)
  api/
    advisor.py               POST /api/advisor/chat/stream  (from advisor_chat.py)
    routine.py               the quiz-to-routine routes    (from api/orchestrator.py)
    user.py, recommendations.py, scenarios.py, plan.py   unchanged
  concierge/
    harness.py               the work that code always does on each turn
    loop.py                  the ReAct loop (o3, low effort)
    fixed_plan.py            today's pipeline order, built from the same tools
    system_prompt.py         the role, the tool rules, and the limits
    contracts.py             the Pydantic models   (from decision_state/models.py)
    knowledge/
      decision_states.py     one entry per decision state: notes, cause, search words
    tools/
      registry.py            tool name -> schema and run function
      decide_strategy/       decision_engine.py + texture_modifiers.py + jte.py
      search_products/       query, first choices, rerank, stock check
      get_weather/           weather_service.py
      detect_signals/        signal_detector.py (optional second opinion)
      ask_question/          the question rules from thesis_reasoner.py
      write_reply/           response_composer.py
  core/
    config.py                every environment variable in one place
    llm.py                   provider.py + a new call_with_tools()
    db.py                    supabase_service.py + db_service.py
    catalogue.py             pinecone_config.py + query_products.py
    environment.py           hard water, sweat, weather helpers
    resilience.py            unchanged
  services/
    alerts/, plans/, recommendations/    kept, not part of the chat
    tone/                    tone_rules, tone_guard, tone_judge, tone_registers
    review/                  prompt_version, review_store
scripts/
  eval/  tone/  review/  catalogue/  phase1/  demo/
tests/
  unit/  tools/  loop/  live/   (live tests skip when no API key is set)
```

### 4.3 The tool contract

Each tool folder holds these files:

- `schema.py`: a Pydantic input model and a Pydantic output model. The JSON
  schema for the model comes from the input model.
- `run.py`: one function, `async def run(inp: Input, ctx: TurnContext) -> Output`.
- `test_*.py` next to the tool, or in `tests/tools/<name>/`.

Rules:

1. A tool can import `app.core`, `app.concierge.contracts`, and
   `app.concierge.knowledge`. **A tool must not import another tool.**
2. A tool does not write to the database. It returns data. The harness writes.
3. A tool does not raise an error to the loop. It returns an `error` field. The
   loop shows the error to the model as an observation.
4. A test in `tests/loop/test_boundaries.py` reads the imports of each tool and
   fails if rule 1 or rule 2 is broken.

With these rules, a change to one tool can break only that tool and its own tests.

### 4.4 The tools

| Tool | What it does | Comes from | Model or code |
|---|---|---|---|
| `decide_strategy` | Takes the signals and the intent. Returns the decision state, the routine rules, the product filters, and the delivery plan. | `decision_engine.py:378-416`, `texture_modifiers.py:25`, `jte.py:27-148` | Code |
| `search_products` | Takes one routine step (for example "cleanse"), the decision state, and a short need. Returns up to N products that are in stock, with a reason for each. The model can call it once for each step, at the same time. | `pipeline.py:29-302`, `stock_check.py:60`, `query_products.py:32-70`, per-step search idea from `app/agents/recommendation/lib/create_recommendations.py:3-63` | Code (one embedding call) |
| `get_weather` | Takes a city. Returns humidity and heat bands. Lets the climate path fire from live weather. | `app/services/environmental_factors/weather_service.py:6` | Code (one HTTP call) |
| `detect_signals` | The current detector, as a second opinion. Off by default (decision D1). | `signal_detector.py:118-151` | Model (`gpt-4.1-mini`) |
| `ask_question` | **Ends the turn** with one question. The harness checks the question rules first. If a rule fails, the model gets the observation "advise now". | `thesis_reasoner.py:177-202` | Code |
| `write_reply` | **Ends the turn** with advice. Takes the model's notes and the chosen product ids. Fills the single-call prompt and streams the reply. | `response_composer.py:589-645, 894-929` | Model (`gpt-4.1`, streamed) |

The loop model fills the signals and the intent itself, inside the
`decide_strategy` call. It must give a quote from the guest for each signal that
it sets to true. This replaces three small model calls (signal, fallback, and
intent) and the separate `o3` thesis call. It also fixes the main focus-group
problem: the model that reads the signals now also sees the profile, the full
session, and what the guest already tried.

### 4.5 The loop

```
harness loads: history, profile, environment, session memory
loop (max 6 steps, max 20 seconds before the first word of the reply):
    o3 (low effort) reads: system prompt + turn facts + earlier observations
    o3 returns one or more tool calls
    the harness checks each call against its input schema
    the tools run (calls in the same step run at the same time)
    each result goes back to the model as an observation
    stop when the model calls ask_question or write_reply
on any failure: run fixed_plan.py for this turn
```

**What the model sees first.** The harness puts the facts that every turn needs
into the first message, so the model does not spend a step to fetch them:

- the last 10 messages (`advisor_chat.py:51`),
- the profile (`advisor_chat.py:79-105`),
- the hard water flag (`advisor_chat.py:108-118`),
- the signals logged earlier in this session (`signal_state.py:44`),
- the decision states already given in this session
  (`decision_state_history.py:67`),
- the pending thesis question, if there is one (`thesis_answers.py:33`),
- the number of questions asked in a row (`thesis_reasoner.py:52`),
- the products already shown (`advisor_chat.py:42`).

**A normal advice turn** has 3 model steps:

1. `decide_strategy` (and `get_weather` if the guest talks about frizz or humidity).
2. `search_products` once for each routine step, at the same time.
3. `write_reply`.

**Latency.** The note in `provider.py:73-75` measured about 4.5 seconds for one
`o3` low-effort call. Three steps cost about 13 seconds before the reply starts.
Today the turn has one round of small model calls that run at the same time, then
one `o3` call (the thesis step). So the loop adds about two `o3` calls, which is
about 9 seconds. These numbers are estimates, not measurements. Phase 0 measures
the real baseline, and the A/B test decides if the cost is acceptable. The status events ("Checking your profile…", "Finding
products for your wash step…") show progress while the guest waits.

### 4.6 The harness: what code always does

The model cannot skip these steps:

| Duty | Today |
|---|---|
| Load and save the chat history | `advisor_chat.py:51-76, 124-128, 169-171` |
| Merge the new signals with the signals logged earlier in the session | `session_signal_service.py:28-35` |
| Save new signals | `signal_state.py:48` |
| Save the decision state on advice turns only | `pipeline.py:411-415, 461` |
| Save the pending thesis question and the answer | `pipeline.py:384-394, 404-407`, `thesis_answers.py:24-60` |
| Enforce the question limit | `thesis_reasoner.py:30, 177-195, 214-218` |
| Accept product ids only from `search_products` results | New |
| Prefer products that were not shown before | `pipeline.py:296-299`, `advisor_chat.py:42, 152-153` |
| Send product cards only for products that the reply names | `pipeline.py:305-336, 453-459` |
| Run the alerts after the signals are known | Moved from `web_chat_agent/orchestrator.py:124-135` |
| Run the word checks on the final reply and log the result | `tone_rules.py:137` (not live today) |
| Fall back to `fixed_plan.py` on a time-out, a bad tool call, or an error | New |

### 4.7 How the design fixes the focus-group problems

1. **Buildup over-diagnosis.** The system prompt tells the model to check the
   porosity, the density, and what the guest tried before it names a cause. The
   model must quote the guest for each signal. The engine still applies the expert
   rules, so low porosity still blocks a false repair path
   (`decision_engine.py:84-89`).
2. **"I clarified last week."** The model reads the whole session and sets
   `clarified_recently` with a quote. The engine then blocks a second reset
   (`decision_engine.py:76-82`). The A/B scenario set must include this exact
   focus-group message.
3. **One product for each step.** The model calls `search_products` once for each
   routine step. `write_reply` takes up to 3 products for each step (decision D3).
   The two limits in the writer go away: `response_composer.py:571` and
   `response_composer.py:75`. The JTE keeps its four exposure levels, but each
   level now means a number of products for each step, not a total of one.

---

## 5. The stream events

The loop sends the same event types as today. The order changes a little:

| Event | Today | In the loop |
|---|---|---|
| `status` | 4 fixed texts (`pipeline.py:349, 431, 435`) | One text for each tool call |
| `strategy`, `delivery_plan` | `pipeline.py:416-426` | After `decide_strategy` |
| `thesis` | `pipeline.py:401-402` | The model's notes for a question turn |
| `clarification` | `pipeline.py:403-409` | After `ask_question` passes the rules |
| `content`, `token_usage` | `pipeline.py:448-451` | From `write_reply` |
| `products` | `pipeline.py:453-459` | Unchanged |
| `error` | `advisor_chat.py:163-166` | Unchanged |
| `trace` | (new) | One event for each tool call: name, time, and status. The website ignores unknown types. The A/B script reads them. |

---

## 6. Every part of the codebase, and what happens to it

Labels:

- **TOOL**: becomes a tool or part of a tool.
- **HARNESS**: becomes code that runs on every turn.
- **CORE**: becomes a shared helper in `app/core/`.
- **KEEP**: stays as it is, maybe in a new folder.
- **FIX**: stays, with a named change.
- **DELETE**: has no callers, or is replaced. Removed.
- **VERIFY**: removal depends on an answer from you (section 9).

### 6.1 Entry points, config, and deploy

| Element | Label | What happens |
|---|---|---|
| `app/main.py:5-12, 27-34` | FIX | Mount only the routers that stay. Remove `search`, `chat`, and `web_chat` after D2. |
| `app/main.py:48-65` startup | KEEP | Thread pool size and the route print stay. |
| `app/phase1_main.py` | KEEP | Phase 1 stays a separate app. |
| `render.yaml:7-22` | FIX | Add `CONCIERGE_ENGINE`, `REACT_MODEL`, `REACT_EFFORT`. |
| `render.phase1.yaml`, `Dockerfile` | KEEP | No change. |
| `app/config.py:1-19` | CORE | Becomes `app/core/config.py`. It also takes the scattered reads: `provider.py:30-58`, `thesis_reasoner.py:29`, `tone_judge.py:48`. |
| `app/pinecone_config.py:16-49` | CORE + FIX | Becomes part of `app/core/catalogue.py`. Lines 30-39 delete the live index when the size is wrong. Replace this with an error. A read must never delete data. |
| `app/firebase/config.py` | DELETE | Empty file (0 lines). |
| `app/__init__.py` | KEEP | |
| `.devcontainer/`, `.dockerignore`, `.gitignore` | FIX | Add `__pycache__/` to `.gitignore` and untrack 13 cached files. |
| `requirements.txt`, `requirements-phase1.txt` | KEEP | Remove packages only for deleted code (for example the MiniLM embedder for `embed_knowledge_base.py`). |
| `PHASE1_ENV.example`, `simasia.toml` | KEEP | |

### 6.2 API layer (`app/api/`)

| Element | Label | What happens |
|---|---|---|
| `advisor_chat.py:33-173` | FIX | Becomes `app/api/advisor.py`. The route stays thin. It picks the engine (`fixed` or `react`) and streams. |
| `advisor_chat.py:38-76` history and save | HARNESS | Moves to `harness.py`. |
| `advisor_chat.py:79-105` `_build_profile` | HARNESS | Moves to `app/concierge/profile.py`, so `app/agents/orchestrator.py:8` stops its import from the API layer. |
| `advisor_chat.py:108-118` environment | HARNESS | Moves with the profile. |
| `chat.py:59-283` (Empath chat, stream, warmup) | VERIFY → DELETE | Replaced by the advisor route. Delete after D2. |
| `chat.py:286-408` (`/event`, `/vitals`, `/events`, `/session`) | VERIFY | These feed `hair_events`. Keep them in `app/api/events.py` if the app still logs hair events. |
| `orchestrator.py:7-35` | KEEP | Becomes `app/api/routine.py`. |
| `search.py:13-21` | VERIFY → DELETE | It is broken (no `await` at line 20). `search_products` replaces it. Fix it only if a client calls it. |
| `models.py:10-142` | FIX | `HairEvent` (`:47`) moves to the services, so `db_service.py:7` stops its import from the API layer. The chat models (`:68-83`) go with `chat.py`. |
| `errors.py:3-33` | DELETE | Only `chat.py` uses it. |
| `plan.py:1-214` | KEEP | Phase 1. No change. |
| `recommendations.py`, `scenarios.py`, `user.py` | KEEP | Alerts, push, and cron. Not part of the chat. |
| `CHAT_OPTIMIZATION_PROPOSAL.md` | DELETE | An old proposal for `chat.py`. |

### 6.3 The current pipeline (`app/services/decision_state/`)

| Element | Label | What happens |
|---|---|---|
| `pipeline.py:29-104` query layers | TOOL | `search_products`. The search words move to `knowledge/decision_states.py`. |
| `pipeline.py:107-110` "dashboard backwards compatibility" aliases | DELETE | After the dashboard uses the tools. |
| `pipeline.py:112-170` flag aliases, score, rerank | TOOL | `search_products`. |
| `pipeline.py:173-258` expert first choices | TOOL | `search_products`. The product ids at `:191-195` stay in code (they need review when Rita changes them). |
| `pipeline.py:261-302` fetch | TOOL | `search_products.run`. The total limit of 5 (`:302`) becomes a limit for each step. |
| `pipeline.py:305-336` name match and product card | HARNESS | Product cards. |
| `pipeline.py:339-461` `run_concierge_pipeline` | FIX | Becomes `fixed_plan.py`: the same order, built from the tools. It is the control arm of the A/B test and the fallback of the loop. |
| `decision_engine.py:1-416` | TOOL | `decide_strategy`, moved without logic changes. `_STRUCTURAL_PRIORITY_STATES` (`:16`) becomes public for the dashboard. |
| `jte.py:1-148` | TOOL | `decide_strategy` runs it after the engine. The meaning of `product_exposure` changes per D3. |
| `texture_modifiers.py:1-26` | TOOL | Part of `decide_strategy`. |
| `stock_check.py:1-69` | TOOL | Part of `search_products`. The memory cache (`:28`) stays. |
| `response_composer.py:25-206` the instruction tables | TOOL | `write_reply`. `_DECISION_EXPLANATIONS` (`:154`) moves to `knowledge/decision_states.py`. |
| `response_composer.py:63-78` CTA and exposure | FIX | Line 75 says "one product only". Rewrite it per D3. |
| `response_composer.py:219-357` voice blocks | TOOL | `write_reply`. No text change in this rebuild. Tone work stays separate. |
| `response_composer.py:365-416` single-call prompt | TOOL + FIX | `write_reply`. Add one slot for the loop model's notes (the cause, what the guest tried, the steps). |
| `response_composer.py:436-498, 830-891` two-call variant | KEEP (offline) | It lost the test (`chained_comparison_v2.md:3-5`). Only `scripts/compare_chained.py` uses it. Delete it after D6 if nobody needs it. |
| `response_composer.py:564-582` products section | FIX | Remove `limit = 1` at `:571`. Group the products by step. |
| `response_composer.py:589-811` ranked and floor modes | KEEP | `scripts/evaluate_tone_ranking.py` uses them. The A/B test can turn on the floor mode as a third arm. |
| `models.py:1-182` | KEEP | Becomes `app/concierge/contracts.py`. Check two fields that look unused: `SessionSignal.decision_state` (`:39`) and `EnvironmentalContext.environmental_intent` (`:49`, used only by the dead `router.py`). |
| `decision_state_history.py:1-68` | HARNESS | The read goes into the turn facts. The write runs after advice. |
| `router.py:1-41` | DELETE | No file imports it. |
| `decision_state_resolver.py:1-9` | DELETE | Only `router.py` imports it. |
| `response_handlers.py:1-76` | DELETE | Only `router.py` imports it. |

### 6.4 Signals, intent, questions

| Element | Label | What happens |
|---|---|---|
| `session_signal/signal_detector.py:6-15` `SIGNAL_NAMES` | KEEP | The one source of the list. |
| `signal_detector.py:22-101` prompts | TOOL | `detect_signals`. The signal definitions also go into the loop system prompt, so both readers use the same words. Make `_DETECTION_PROMPT` public, because `plans/generator.py:88` and `enrichment/detect.py` import it. |
| `signal_detector.py:103-151` detection | TOOL | `detect_signals` (optional, D1). |
| `session_signal/session_signal_service.py:8-36` | HARNESS | The merge with earlier signals (`:28-35`) moves to the harness. The file is then empty. DELETE. |
| `session_signal/signal_state.py:9-18` | FIX | Delete the second copy of `SIGNAL_NAMES`. Import it. |
| `signal_state.py:21-82` | HARNESS | Read and write of `signal_events`. |
| `signal_state.py:85` `get_session_snapshot` | DELETE | No callers. |
| `session_intent/intent_detector.py:5-77` | TOOL (optional) | The loop model fills the intent itself. Keep the detector for `fixed_plan.py`. |
| `session_intent/session_intent_service.py:7-19` | KEEP | Used by `fixed_plan.py`. |
| `clarification/clarification_generator.py:1-59` | DELETE | Runs only when `THESIS_CLARIFY=0` (`pipeline.py:364`). Delete it when `fixed_plan.py` drops that gate. |
| `thesis/thesis_reasoner.py:29-53` paths and limits | FIX | `THESIS_PATHS` moves to `knowledge/decision_states.py`. `MAX_QUESTIONS` stays. |
| `thesis_reasoner.py:55-175` prompt | KEEP (fixed plan) | The loop model does this reasoning itself. The prompt stays for `fixed_plan.py`. Its rules about lead-ins move into the loop system prompt. |
| `thesis_reasoner.py:177-202` `should_ask`, `question_text` | TOOL | `ask_question`. |
| `thesis_reasoner.py:205-236` `run_thesis_step` | KEEP (fixed plan) | |
| `thesis/thesis_answers.py:18-65` | HARNESS | The pending question and the save to `thesis_answers`. |

### 6.5 Tone and review

| Element | Label | What happens |
|---|---|---|
| `tone_rules.py:1-171` | HARNESS + KEEP | The harness runs `check()` (`:137`) on each final reply and logs the result. |
| `tone_guard.py:1-314` + `app/simasia_emerson_head.joblib` + `simasia.toml` | KEEP | Move to `services/tone/`. Make `_artifact_path`, `_embedding_key`, and `_read_config` public, because two scripts import them. |
| `tone_judge.py:1-216` | KEEP | The A/B judge. |
| `tone_registers.py:1-242` | KEEP | Used by `tone_guard` guidance and `scripts/build_off_brand_corpus.py`. |
| `prompt_version.py:1-142` | FIX | `collect()` (`:44`) must also read the loop system prompt, so a prompt version covers the new text. |
| `review_store.py:1-179` | KEEP | Rita's review loop. |

### 6.6 Model, data, and catalogue helpers

| Element | Label | What happens |
|---|---|---|
| `agents/llm_call/provider.py:1-239` | CORE + FIX | Becomes `app/core/llm.py`. Add `call_with_tools()` for the loop. Keep `generate_json`, `generate_reasoning_json`, `stream_text`, and `embed`. |
| `agents/llm_call/llm_call.py:1-7` | DELETE | It ignores `model` and `max_retries`. Callers use `stream_text` directly. |
| `agents/recommendation/lib/knowledge_base/query_products.py:32-70` | CORE | `app/core/catalogue.py`. Delete the path hack (`:6-26`) and the commented code (`:73-83`). |
| `…/knowledge_base/index_product_matrix.py:1-256` | KEEP | The offline indexer. Moves to `scripts/catalogue/`. Add `variant_id` and a `chelating` flag (`docs/known-limitations.md`). |
| `…/knowledge_base/embed_knowledge_base.py:1-91` | DELETE | Broken: line 3 imports `index` and `DIMENSION`, which `pinecone_config.py` does not define. |
| `…/knowledge_base/create_json_knowledge_base.py`, `product_kb.json`, `product_vectors.json`, `products_export_1.csv` | VERIFY → DELETE | The old MiniLM index build. Delete after you confirm that `index_product_matrix.py` built the live index. |
| `agents/recommendation/lib/create_recommendations.py:1-63` | KEEP | The routine generator uses it. Its per-step search is the model for `search_products`. |
| `services/db_service.py:1-539` | CORE + FIX | `app/core/db.py`. Fix the import at `:7`. |
| `services/supabase_service.py:1-58` | CORE | |
| `services/resilience.py:1-67` | CORE | |
| `services/environmental_factors/*.py` | CORE + TOOL | `app/core/environment.py`. `get_weather` wraps `weather_service.py:6`. |
| `services/librarian_service.py:1-285` | VERIFY | Only `chat.py` uses it. It reads `hair_events`. If hair events still matter, add them to the turn facts. Else DELETE with `chat.py`. |
| `services/add_user_id_migration.sql`, `services/supabase_migration.sql` | KEEP | Move to `sql/`. |
| `utils/cost_calculator.py` | KEEP | `agents/orchestrator.py:7` uses it. Move to `app/core/`. |
| `utils/error_logger.py` | DELETE | Only `chat.py` uses it. |

### 6.7 The routine generator (`app/agents/`)

| Element | Label | What happens |
|---|---|---|
| `agents/orchestrator.py:1-208` | KEEP + FIX | Stays as the routine generator. Fix the import at `:8`. `build_form_strategy` (`:37-44`) then calls the `decide_strategy` tool. |
| `agents/input/lib/find_advice.py`, `classifier.py` | KEEP | The routine generator uses them. `tests/test_classifiers_new.py` has 14 asserts. |
| `agents/routine/lib/routine_prompt.py`, `save_response.py` | KEEP | The routine generator uses them. |
| `agents/empath_diagnostic.py:1-186`, `agents/summarizer.py:1-103` | VERIFY → DELETE | Only `chat.py` uses them. |
| `agents/web_chat_orchestrator.py:1-69` | DELETE | No file imports it (`docs/chat-orchestration.md:50-56`). |
| `agents/discovery_agent.py`, `agents/faq_agent.py`, `agents/hair_advisor_agent.py` | DELETE | Only `agents/web_chat_orchestrator.py` imports them. |
| `app/old/hair_profile/*` | DELETE | No file imports them. |

### 6.8 The web chat (`app/web_chat_agent/`)

| Element | Label | What happens |
|---|---|---|
| `router.py:1-106`, `orchestrator.py:1-221`, `discovery_agent.py`, `faq_agent.py`, `hair_advisor_agent.py`, `models.py` | VERIFY → DELETE | Replaced by the advisor route. **Move the alerts call (`orchestrator.py:124-135`) into the harness first**, or the chat alerts stop. |
| `orchestrator.py:22-87` `ProfileObserver` | DELETE | The idea stays: the loop model reads hair facts from the chat itself. |
| `orchestrator_v2.py:1-74`, `decomposer.py:1-91` | DELETE | No route. Only `tests/compare_orchestrators.py` and `tests/test_decomposer.py` use them. |

### 6.9 Services that are not part of the chat

| Element | Label | What happens |
|---|---|---|
| `services/alerts/*` | KEEP + FIX | `process_alerts` (`alert_service.py:9`) gets its chat-time call from the harness. |
| `services/recommendations/*` | KEEP | Push and saved recommendations. |
| `services/plans/*` | KEEP + FIX | Phase 1. `generator.py:13-14` then imports from `app.concierge`. `generator.py:88` imports the public detection prompt. |

### 6.10 Tooling outside `app/`

| Element | Label | What happens |
|---|---|---|
| `dashboard.py:1-1162` | FIX | Becomes a tool bench: run one tool, or a full turn with either engine. It stops its imports of private names (`:25, :33`). |
| `enrichment/*.py` | KEEP | The Klaviyo pipeline. `detect.py` and `signal_judge.py` depend on `SIGNAL_NAMES` and the detection prompt. Keep those names stable. |
| `debug_500_error.py`, `debug_chat_error.py`, `debug_chat_quick.py`, `list_models.py` | DELETE | One-time debug files at the repo root. |
| `scripts/compare_chained.py`, `replay_whatsapp.py`, `pipeline_replies.py` | KEEP | Move to `scripts/eval/`. They are the models for `compare_engines.py`. |
| `scripts/train_emerson_tone.py`, `retrain_tone_from_feedback.py`, `build_emerson_simasia_corpus.py`, `build_off_brand_corpus.py`, `check_corpus_separation.py`, `calibrate_judge.py`, `evaluate_tone_ranking.py` | KEEP | Move to `scripts/tone/`. |
| `scripts/reviews.py`, `build_review_artifact.py`, `build_blind_review.py`, `blind_review_template.py`, `prompt_versions.py`, `audit_prompt_rules.py` | KEEP | Move to `scripts/review/`. |
| `scripts/phase1_*.py` | KEEP | Move to `scripts/phase1/`. |
| `scripts/merge_product_matrix.py` | KEEP | Move to `scripts/catalogue/`. |
| `scripts/load_test_report_*.json` | KEEP | Move to `data/load_tests/`. |

### 6.11 Data, SQL, and files at the repo root

| Element | Label | What happens |
|---|---|---|
| `sql/*.sql` | KEEP | Add `sql/create_concierge_trace.sql` only if D5 asks for a trace table. |
| `data/reviews/`, `data/prompt_versions/`, `data/pipeline_runs/`, `data/replays/`, `data/simasia/` | KEEP | |
| `data/focus_group_*.md`, `.pdf` (not committed) | KEEP | The A/B scenario source. Commit only if they hold no personal data. They name guests by email now, so do not commit them as they are. |
| `Emerson Product Matrix_*.xlsx` (2 files at the root) | KEEP | Move to `data/catalogue/`. |
| `_chat.txt` | DELETE | A real customer chat. See D4. |
| `blind_review.html`, `breakage_review.html`, `repair_review.html`, `chained_comparison.md`, `chained_comparison_v2.md` | KEEP | Move to `data/reports/`. |
| `README.md`, `README.dev.md`, `ROADMAP.md`, `TONE_HANDOFF.md`, `PUSH_NOTIFICATIONS_SETUP.md`, `PHASE1_*.md` | FIX | Rewrite the README architecture after the switch. Delete `README.dev.md` (`README.md` says it is out of date). Move `PHASE1_*.md` to `docs/phase1/`. |
| `docs/*.md` | FIX | Update `chat-orchestration.md`, `decision-state-and-tone.md`, `signal-detection.md`, `testing.md`, and `known-limitations.md` after phase 6. |

### 6.12 Tests

| Element | Label | What happens |
|---|---|---|
| `test_decision_routing.py` (59 asserts), `test_form_strategy.py` (15), `test_signal_detector_rules.py` (13), `test_classifiers_new.py` (14), `test_simasia.py` (5), `test_tone_guard.py` (115), `test_enrichment.py` (62), `test_phase1.py` (92) | KEEP | Already real tests. Move into `tests/unit/` or `tests/tools/<tool>/`. |
| `test_first_choice_products.py`, `test_stock_check.py`, `test_product_exposure.py`, `test_thesis_rules.py` | FIX | They print PASS or FAIL and exit with code 1 on failure. Convert them to pytest functions. `test_product_exposure.py` checks the limit of one product, so it must change with D3. |
| `test_alerts_e2e.py`, `test_alerts_pipeline.py`, `test_hard_water.py`, `test_sweat_logic.py`, `test_full_weather.py` | FIX | Convert to asserts. |
| `test_session_signals.py`, `test_signal_scenarios.py` | FIX | Live model calls. Move to `tests/live/`. Skip them when no key is set. |
| `test_decomposer.py`, `compare_orchestrators.py` | DELETE | They test deleted code. |
| `chat_demo.py`, `demo_pipeline.py`, `qa_scenarios.py` | KEEP | Demo scripts. Move to `scripts/demo/`. `qa_scenarios.py` also feeds the A/B test. |
| `routing_cases.py` | KEEP | Fixture data. Move to `tests/fixtures/`. |
| `tests/sql/phase1.mjs` | KEEP | |
| `phase1_*.json`, `phase1_*.txt` (7 files) | KEEP | Run outputs, not tests. Move to `data/phase1_runs/`. |

---

## 7. The A/B test

`scripts/eval/compare_engines.py` follows the pattern of
`scripts/compare_chained.py`. It sends the same conversations through both
engines, three times each, because the model gives different answers on each run.

**Scenario set:**

- the focus-group conversations (11 guests, 112 messages,
  `data/focus_group_investigation_2026-11-29.md`), with the emails removed,
- `tests/routing_cases.py` and `tests/qa_scenarios.py`,
- three cases written for the focus-group problems: a buildup complaint from a
  low-porosity guest, "I clarified last week", and a full routine request.

**What it measures, for each arm:**

| Measure | How |
|---|---|
| Reply quality | `tone_judge.judge()` (`tone_judge.py:146`), same six criteria as `compare_chained.py` |
| Word rule breaks | `tone_rules.check()` (`tone_rules.py:137`) |
| Decision state | Agreement with the expected state in the fixtures |
| Products | Number of products for each routine step, and how many are in stock |
| Questions | Questions asked, and questions in a row |
| Latency | Time to the first `content` event, and the total time |
| Cost | Tokens from `token_usage` events and the loop trace |

**Proposed switch criteria** (decision D5 confirms the numbers):

1. The loop scores the same as the fixed plan, or higher, on reply quality.
2. The loop gives no wrong decision state on the expert fixtures in
   `test_decision_routing.py` and `routing_cases.py`.
3. The loop fixes the three focus-group problems on their own transcripts.
4. The loop starts the reply no more than 8 seconds later than the fixed plan, at
   the median.
5. Rita prefers the loop in a blind review, or rates it the same
   (`scripts/build_blind_review.py`, `review_store.py`).

---

## 8. The order of the work

Each phase ends in a state that works and that you can ship. Do not start a phase
before the previous phase meets its "done when" line.

### Phase 0: a safety net (no change to behaviour)

1. Add `pytest` config and one command: `python -m pytest tests`.
2. Convert the PASS/FAIL files in section 6.12 to asserts. Mark live tests so they
   skip with no API key.
3. Write `scripts/eval/replay_baseline.py`. It sends the A/B scenario set through
   today's pipeline and saves every event to `data/baselines/`.

**Done when:** one command runs all offline tests and exits with code 1 on any
failure. A baseline file exists with the latency of each turn.

### Phase 1: delete dead code (no change to routes)

1. Delete every file marked **DELETE** that has no callers: `router.py`,
   `decision_state_resolver.py`, `response_handlers.py`, `orchestrator_v2.py`,
   `decomposer.py`, `agents/web_chat_orchestrator.py`, the three agent files in
   `app/agents/`, `app/old/`, `app/firebase/config.py`,
   `embed_knowledge_base.py`, `get_session_snapshot`, the debug files at the root,
   and their tests.
2. Untrack the 13 `__pycache__` files.

**Done when:** all tests pass, the app starts, and the startup route list
(`app/main.py:59-65`) is the same as before.

### Phase 2: sanity fixes (no change to behaviour)

1. Remove the second copy of `SIGNAL_NAMES`.
2. Make the private names public where other modules use them (section 2.2).
3. Fix the two imports from the API layer (`db_service.py:7`,
   `agents/orchestrator.py:8`).
4. Put the three decision-state dictionaries into
   `app/concierge/knowledge/decision_states.py`.
5. Replace the index delete in `pinecone_config.py:30-39` with an error.
6. Remove `llm_call.py`. Callers use the provider.
7. Move the SQL files, the reports, the run outputs, and the product matrix files.
8. Remove `_chat.txt` from git (D4).

**Done when:** all tests pass. The baseline replay gives the same decision states
and the same product ids as phase 0. (The reply text can differ, because the model
is not deterministic.)

### Phase 3: tools behind a registry (no change to behaviour)

1. Create `app/core/` and `app/concierge/` as in section 4.2.
2. Move each module into its tool folder, with its schema and its tests.
3. Rewrite `run_concierge_pipeline` as `fixed_plan.py`. It calls the tools in
   today's order.
4. Add the import boundary test (section 4.3, rule 4).
5. Point the dashboard and Phase 1 at the public tool functions.

**Done when:** the baseline replay gives the same structured events. Each tool has
its own tests. The boundary test passes.

### Phase 4: the loop, next to the fixed plan

1. Add `call_with_tools()` to `app/core/llm.py` for `o3` at low effort.
2. Write `system_prompt.py`, `loop.py`, and `harness.py`.
3. Move the alerts call into the harness, for both engines.
4. Change the product limits: `search_products` for each step, and the writer
   groups up to N products for each step (D3).
5. Add `CONCIERGE_ENGINE` (`fixed` by default). Add an `engine` field on the
   request for internal testers and the dashboard.
6. Write loop tests with a fake model that returns a fixed list of tool calls.
   They test the step limit, the time limit, the fallback, a bad tool call, the
   question limit, product ids that did not come from a search, and the event
   types.

**Done when:** the loop tests pass. A live run of 3 scenarios ends with a reply.
The live site still uses the fixed plan.

### Phase 5: measure and switch

1. Run `compare_engines.py` on the full scenario set.
2. Send the results to Rita for a blind review.
3. If the loop meets the switch criteria, set `CONCIERGE_ENGINE=react` on Render.
   Keep `fixed_plan.py` as the fallback.

**Done when:** the switch criteria pass, and you approve the switch.

### Phase 6: remove the old surfaces and update the docs

1. After D2, delete the `/api/chat`, `/api/web`, and `/search` routes and the files
   that only they use.
2. Delete `clarification_generator.py` and the gate at `pipeline.py:362-371`.
3. Rewrite the README architecture and the docs in section 6.11.
4. Update `CLAUDE.md` rules 5 and 6.

**Done when:** the route list holds only the routes that stay. The docs describe
the code as it is.

---

## 9. Risks

| Risk | What reduces it |
|---|---|
| The loop is too slow for a chat. | The time limit and the fallback. A third A/B arm with `gpt-4.1` as the loop model, if `o3` fails criterion 4. |
| The same message takes a different path on each run. | The expert rules stay in code. The A/B test runs each scenario three times. |
| The reply tone gets worse. | The loop fills the same single-call writer prompt that won the tone tests. The judge and Rita check it. |
| The model invents a product. | The harness accepts only product ids from `search_products` results in the same turn. |
| Text in the catalogue tells the model what to do. | Tool results go to the model as data, with a label. The writer already labels catalogue copy (`response_composer.py:572-578`). |
| Memory that lives in one process is lost on a restart: the question count (`thesis_reasoner.py:52`), the stock cache (`stock_check.py:28`), the history cache (`advisor_chat.py:38`). | Unchanged in this plan. The history already reloads from `chat_messages`. Record the question count in `thesis_answers` later if restarts cause repeat questions. |
| The chat alerts stop when the web chat goes. | Phase 4 moves the alerts call before phase 6 deletes the web chat. |
| A file is deleted that the website still calls. | Phase 6 waits for D2. |

---

## 10. Open decisions for you

| ID | Question | Recommendation |
|---|---|---|
| D1 | Does the loop model read the signals itself, or does it always call the current detector? | The model reads them itself and quotes the guest. Keep the detector as an optional tool and for Klaviyo enrichment. This is the change that fixes the buildup problem. |
| D2 | Which routes do the website and the app call today? `/api/chat`, `/api/web/chat`, `/search/products`, `/orchestrator/run-orchestrator`, `/api/event`, `/api/vitals`? | Check the frontend code before phase 6. Nothing is deleted from a route before that. |
| D3 | How many products for each routine step? | Up to 3 for each step, for a maximum of 3 steps. `hidden` stays at 0. |
| D4 | `_chat.txt` holds a real customer chat. Untrack it only, or also rewrite the git history? | Untrack it now. A history rewrite changes every commit hash, so do it only if the repo is shared outside the team. |
| D5 | Do you confirm the switch criteria in section 7? Do you want a trace table in Supabase? | Confirm the criteria. Start with the `trace` event and logs. Add a table only if you need live analysis. |
| D6 | Can the two-call writer (`response_composer.py:436-498, 830-891`) go? | Yes, after the A/B test. It lost its test. |
