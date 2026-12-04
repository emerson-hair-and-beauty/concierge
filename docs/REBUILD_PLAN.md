# Concierge rebuild plan, version 2

Written 3 December 2026 on branch `ship-decision-fix`. You approved it on 3
December 2026. It replaces the first plan, which git keeps at commit `9f7865d`.
It joins three inputs into one plan:

- the first plan (1 December 2026),
- your arrangement of the tools (2 December 2026),
- the design "Emerson Hair Intelligence: Technical Architecture & Data Model",
  version 0.1, reduced for now (3 December 2026).

In this plan, "the design" means that version 0.1 document, and "design §3.5"
means its section 3.5. Every code citation is `file:line` at commit `9f7865d`.
The code at that commit is the same as at `6b9d8ea`. Line numbers move when code
changes, so check a citation before you edit it.

**Progress (3 December 2026):**

- Phase 1 is done. Commit `241f6aa` deleted the dead code. Phase 0 did not run
  first, so the safety net in phase 0 still waits.
- The old chat systems are deleted (commit `b9598a5`), before phase 6. You
  confirmed that the website and the app call only the advisor chat (D2).
- The alerts code of the old web chat is now in
  `app/tracking/alerts/chat_alerts.py`. Nothing calls it yet.
- The routes `/api/event`, `/api/vitals`, `/api/events`, and `/api/session`
  moved to `app/tracking/hair_events/route.py`, with the same web addresses.
- The files at the top level moved into `docs/` and `data/` (the moves in
  section 9.11 and phase 2, step 7, except the SQL files). `README.dev.md` is
  deleted. `_chat.txt` is no longer in git, but older commits still hold it
  (D4).
- `CLAUDE.md` is deleted, so its rules no longer limit this work. The
  `Dockerfile`, `.dockerignore`, and `.devcontainer/` are deleted too: Render
  builds with pip (`render.yaml:4-6`), and nothing used the other two.
- The two-call writer and `scripts/compare_chained.py` are deleted (D6). So is
  the Simasia tone model: `tone_guard.py`, `tone_registers.py`, the model file,
  `simasia.toml`, 5 scripts, and the ranked and retried reply modes in the
  composer. The shared review cases moved to `scripts/review/review_scenarios.py`,
  and the tone tests to `tests/test_tone.py`.
- Section 3.1 now quotes the product limits as they are at `9f7865d`. The
  first version of this plan quoted an older text.
- Phase 0, step 3 is partly done. `scripts/replay/replay_sessions.py` replays one day
  of real chats through the pipeline of today, and records each turn in
  `data/baselines/`, which git ignores. It writes nothing to Supabase.
- The live advisor chat now records each turn for the `executions` table
  (`app/chat/turn_record.py`, `scripts/sql/create_executions.sql`),
  before phase 4a. The record holds the signals, the earlier states, the
  decision, the delivery plan, the question, every product that the search
  returned, the products shown, the token use, and the timing. It holds no
  message text.
- The code moved into feature folders (`README.md`, "Where things live"). The
  citations in this plan still use the paths at commit `9f7865d`. Appendix A
  maps each old path to its new path, and lists what the move left for later.
- Section 9 still lists the files as they were at commit `9f7865d`.
- Phase 0 is done (4 December 2026). See its progress note in section 11.

---

## 1. Summary

**The problem.** The focus group of 29 November 2026 found three faults:

1. The concierge jumps to buildup. It does not look at the porosity, the density,
   or what the guest already tried.
2. It ignores "I clarified last week."
3. It shows only one product for each routine step.

Each fault has a cause in the code (section 3.1). The first two faults have the
same root: the concierge treats a guess as a fact, and it forgets what the guest
told it.

**What we build.** A concierge with two parts:

- **The Situation Model** remembers the situation of the guest. It keeps apart
  what the guest said, what the app guesses, and what Rita confirmed. It never
  deletes an old fact.
- **The evidence engine** investigates before it advises. It holds more than one
  possible cause, finds evidence for each cause, finds the facts that it does not
  have, and checks if it knows enough to advise.

Both parts run as tools. A model (`o3` at low effort) picks the next tool in a
loop. Code holds Rita's rules, enforces the limits, and writes all data. A change
to one tool can break only that tool.

**How we roll out.** The new loop runs next to the pipeline of today. We compare
both on the focus-group conversations. We switch only when the loop is as good
or better (section 10).

**What waits.** Some parts of the design wait for a later build: the science and
expert knowledge, image checks, live expert review, and 9 of the 18 tables. Each
part that waits keeps its name and its fields. Thus a later build adds to the
design and does not change it (section 7).

---

## 2. Decisions

### 2.1 Decisions already made

| Date | Question | Answer |
|---|---|---|
| 1 Dec | Which model runs the loop? | `o3` at low effort. This is the same model and effort as the thesis step today (`app/agents/llm_call/provider.py:78-79`). |
| 1 Dec | What stays as code? | The decision engine and the JTE. The model calls them as tools and treats their results as facts. |
| 1 Dec | How do we roll out? | Side by side. We compare the loop and the pipeline of today before we switch. |
| 2 Dec | How are the tools arranged? | Your 7 steps: get history, signal detector, thesis, build strategy, delivery plan (the JTE), product search, and compose response (section 4.4). |
| 3 Dec | What design do the memory and the reasoning follow? | The design, version 0.1. Reduce some parts for now, but not so much that the plan changes. |

### 2.2 Conflicts to settle before the work starts

- **A real customer chat is in git.** `_chat.txt` (5,653 bytes, added in commit
  `2cf16a1`) is a WhatsApp export with customer names in it. Phase 2 removes it.
  You must decide if the git history must also change (decision D4).
- **The design leaves products out of its first build** (design §3.3, §15). This
  plan keeps the product search, because the focus group asked for more products
  and the shop needs sales. The design says that products can come later without
  a change to its shape (design §15). Thus this plan does not break the design.
- **The design puts the diagnostic rules in a search collection** (design §3.3).
  This plan keeps Rita's rules as code. You decided this on 1 December, and a
  search can miss a rule or find only part of one. Each rule that fires still
  counts as evidence, with the rule as its source (section 6.2).

---

## 3. Why we rebuild

### 3.1 The focus-group problems

| Problem | Cause in the code |
|---|---|
| The concierge jumps to buildup. It does not look at the porosity, the density, or what the guest already tried. | The signal detector sees only the last 10 messages and no profile (`app/services/session_signal/session_signal_service.py:15`, `signal_detector.py:118-123`). The engine then turns `buildup_present` or `coated_feel` into `reset_first` (`decision_engine.py:76-82`). The profile can only shape the result after the signal fires. Also, a hair type that the app does not have becomes "3B", and an unknown porosity or density becomes "medium" (`app/chat/route.py:88-94`). The engine then treats these guesses as facts. |
| It ignores "I clarified last week." | The signal `clarified_recently` exists (`app/services/decision_state/models.py:33`), and the engine uses it (`decision_engine.py:69-82`). The detector did not set it. A separate small model reads the chat without the full context. |
| It shows one product for each step. | The JTE sets `product_exposure = "selective"` on almost every path (`jte.py:37-121`). For "selective", the writer passes at most 3 products (`response_composer.py:571`) and says "You may reference up to three products, one per routine step" (`response_composer.py:75`). The search keeps only 5 products for the whole turn, and it does not search each routine step (`pipeline.py:302`). |

### 3.2 Problems in the code

| Problem | Where |
|---|---|
| One file fixes the order of every step, so a change to one step can break the turn. | `pipeline.py:339-461` |
| Three chat systems, and four files that look like orchestrators. | Section 3.3; `docs/chat-orchestration.md:3-56` |
| Dead code with no callers. | Section 9 marks each file with **DELETE**. |
| Private names are imported across modules. | `thesis_reasoner.py:27` imports `_DECISION_EXPLANATIONS`; `app/services/plans/generator.py:88` imports `_DETECTION_PROMPT`; `scripts/dashboard.py:25, 33` import `_STRUCTURAL_PRIORITY_STATES` and `_fetch_candidate_products` |
| Services import from the API layer. | `app/services/db_service.py:7` imports `app.api.models.HairEvent`; `app/agents/orchestrator.py:8` imports `_build_profile` from `app.chat.route` |
| The same list is in two places. | `SIGNAL_NAMES` at `signal_detector.py:6-15` and `signal_state.py:9-18` |
| Three dictionaries describe the same 8 decision states. | `pipeline.py:30-39` (search words), `response_composer.py:154` (notes for the writer), `thesis_reasoner.py:35-42` (the cause of each path) |
| A read path can delete the product index. | `app/pinecone_config.py:30-39` deletes and creates the index again when the size is not 384. |
| A route returns a coroutine, not a result. | `app/chat/search_route.py:20` calls the async `query_products` without `await`. |
| A wrapper ignores its arguments. | `app/agents/llm_call/llm_call.py:4` takes `model` and `max_retries` and ignores both. |
| The word checks are not in the live path. | `pipeline.py:448` calls `compose_response`, which streams one generation. `tone_rules` never runs on live replies. |
| Climate advice cannot use the weather. | `advisor_chat.py:108-118` never sets `humidity_level`. `climate_control_first` can fire only from the profile (`decision_engine.py:355-358`). |
| A conversation summary is never passed. | `run_concierge_pipeline` accepts `conversation_summary` (`pipeline.py:345`). `advisor_chat.py:142-145` never sends it. |
| Tests do not fail loud. | 11 `test_*.py` files have no `assert`. They print PASS or FAIL. There is no single test command (section 9.12). |
| Generated files and caches are in git. | 13 tracked `__pycache__` files, 7 run outputs in `tests/`, and HTML and Markdown reports at the repo root. |

### 3.3 What runs today

**Live entry points.** The main API is `app/main.py:14-45` (deploy:
`render.yaml:1-22`). The Phase 1 plan API is
`app/phase1_main.py:13-22` (deploy: `render.phase1.yaml:1-14`).
`app/main.py:27-34` mounts eight routers.

**The live chat path.** The website calls `POST /api/advisor/chat/stream`. One
message goes through these steps:

1. Load the last 10 messages from the memory cache, or from `chat_messages`
   after a restart (`advisor_chat.py:51-65`).
2. Save the guest message (`advisor_chat.py:124-128`).
3. Build the profile from `user_metadata`, with defaults for the values that the
   app does not have (`advisor_chat.py:79-105`).
4. Build the environment. Only hard water is set (`advisor_chat.py:108-118`).
5. Run `run_concierge_pipeline` (`pipeline.py:339-461`):
   1. Read the earlier decision states of the session (`:352`).
   2. Run the signal detector and the intent detector at the same time
      (`:353-356`). The signal detector also starts a second "fallback" model
      call on every message (`signal_detector.py:128-139`).
   3. An old question gate. It runs only when `THESIS_CLARIFY=0` (`:362-371`).
      The default is `1` (`thesis_reasoner.py:29`), so it never runs.
   4. The decision engine (code): `build_strategy_payload` (`:382`,
      `decision_engine.py:378-416`).
   5. Save the answer to the last thesis question, in the background (`:384-394`).
   6. The thesis step (`o3`): it can ask one question instead of advice
      (`:397-409`, `thesis_reasoner.py:205-236`).
   7. Save the decision state (`:411-415`).
   8. The JTE (code): `resolve_delivery_plan` (`:422`, `jte.py:27-148`).
   9. The product search when products are not hidden (`:428-432`): Pinecone,
      the expert first choices, a rerank, and a live Shopify stock check. It
      keeps a maximum of 5 products (`:261-302`).
   10. The reply writer (`gpt-4.1`, streamed): `compose_response` (`:437-451`,
       `response_composer.py:589-645`).
   11. Product cards for the products that the reply names (`:453-459`).
6. Save the reply (`advisor_chat.py:169-171`).

The stream sends one JSON object on each line. The event types are `status`,
`clarification`, `thesis`, `strategy`, `delivery_plan`, `content`,
`token_usage`, `products`, and `error`. The website reads these events, so the
loop must send the same events.

**Model calls on one advice turn today.**

| Call | Model | Where |
|---|---|---|
| Signal detector | `gpt-4.1-mini` | `signal_detector.py:132`, `provider.py:30` |
| Fallback signal detector | `gpt-4.1-mini` | `signal_detector.py:128-130` |
| Intent detector | `gpt-4.1-mini` | `app/services/session_intent/intent_detector.py:57` |
| Thesis reasoner | `o3`, low effort | `thesis_reasoner.py:220`, `provider.py:78-79` |
| Reply writer | `gpt-4.1` | `response_composer.py:643`, `provider.py:42` |
| Product search embedding | `text-embedding-3-small`, 384 dimensions | `provider.py:43-44` |

**Other chat surfaces that still exist.**

| Route | Code | Status |
|---|---|---|
| `POST /api/chat`, `/chat/stream`, `/chat/warmup` | `app/api/chat.py:59-283`, `app/agents/empath_diagnostic.py` | Mounted. One model call. No decision engine. |
| `POST /api/web/chat`, `/chat/stream` | `app/web_chat_agent/router.py:47-106`, `orchestrator.py` | Mounted. **The only chat path that runs the alerts** (`app/web_chat_agent/orchestrator.py:124-135`). |
| `POST /orchestrator/run-orchestrator` | `app/api/orchestrator.py:7-17`, `app/agents/orchestrator.py:72` | Mounted. A quiz-to-routine generator. It uses the decision engine (`app/agents/orchestrator.py:37-44`). |
| `streamlit run scripts/dashboard.py` | `scripts/dashboard.py` | An internal test bench. |

**What works and stays.** These parts work and have tests. The rebuild moves
them. It does not rewrite them.

- The decision engine (`decision_engine.py`, 416 lines). It holds Rita's expert
  rules. `tests/test_decision_routing.py` has 59 asserts.
- The JTE (`jte.py`, 148 lines). Only the meaning of the product limits changes.
- The product search rules: the expert first choices (`pipeline.py:173-258`),
  the rerank (`pipeline.py:112-170`), and the stock check (`stock_check.py`).
- The single-call reply writer (`response_composer.py:365-416`, `:894-929`). It
  won your test against the two-call writer: 4.36 against 4.03, and only 41% of
  the facts survived the second call (`data/reports/chained_comparison_v2.md:3-5`).
- The question rules (`thesis_reasoner.py:177-195`): a maximum of 2 questions in
  a row, at least 2 tap options, and a lead-in sentence.
- The tone tools: `tone_rules.py` (the word checks) and `tone_judge.py` (a
  `gpt-5` judge for offline tests, `tone_judge.py:48`). The Simasia tone model
  is deleted.
- The tables `chat_messages`, `signal_events`, `decision_state_events`, and
  `thesis_answers`.

---

## 4. The design

### 4.1 One rule

> The model picks the next step. Code holds Rita's rules, enforces the limits,
> and writes the data.

The model never writes to the database. The model never invents a product or a
source. The model cannot ask more than 2 questions in a row. Code makes these
rules true, not the prompt.

### 4.2 The two parts

**The Situation Model** (design §2) is the memory of the situation of one guest.
It is not the chat, and it is not a summary. It has two forms:

- **Records.** A list that only grows. Each record is one fact, guess, or
  decision, with its source. A newer record can replace an older one, but the
  older one stays (section 5).
- **The current state.** One value for each field, for example
  `hair_profile.porosity`. Each value points to the record that supports it.

**The evidence engine** (design §3) investigates the situation. The design gives
it five abilities: situation analysis, hypothesis generation, evidence
retrieval, evidence evaluation, and gap analysis. In this plan, the loop model
does the reasoning work itself, because it is the strongest model in the turn.
The tools only retrieve, check, and return data. Thus the engine adds no extra
model calls (section 6).

### 4.3 One turn

```mermaid
flowchart TD
    A[Guest message] --> B[get_history]
    B --> C[detect_signals]
    C --> D[Harness saves the new facts]
    D --> E{Loop model: o3, low effort}
    E -->|step 1| F[retrieve_evidence + build_strategy]
    F --> G[delivery_plan, run by code]
    G --> E
    E -->|step 2| H[assess_hypotheses + identify_information_gaps + search_products]
    H --> I[Readiness check, run by code]
    I --> E
    E -->|step 3| J[compose_response]
    J -->|advise| K[Reply and product cards]
    J -->|ask| L[One question with tap options]
    J -->|qualified| M[An honest limit, and a case for Rita]
```

**Before the loop (code):**

1. `get_history` loads the chat, the profile, the environment, and the
   Situation Model.
2. `detect_signals` reads the full session and the current state. It returns
   each fact with a quote from the guest.
3. The harness saves each fact as a record and updates the current state.

**The loop (the model picks).** A normal advice turn has 3 model steps:

4. Step 1: `retrieve_evidence` and `build_strategy`, at the same time. Code runs
   `delivery_plan` right after `build_strategy`.
5. Step 2: `assess_hypotheses`, `identify_information_gaps`, and
   `search_products` once for each routine step, all at the same time. Code
   runs the readiness check right after `identify_information_gaps`.
6. Step 3: `compose_response` in one of three modes (section 6.4).

In step 2, the product search runs before the readiness result is known. If the
turn ends with a question, the products are not used. This costs no model call.
If the model needs more evidence, it can take more steps, up to the limit.

**After the reply (code):** the harness saves the reply, the hypotheses, the
evidence links, the gaps, the readiness result, and the decision state. It sends
product cards for the products that the reply names, runs the word checks, and
runs the alerts.

### 4.4 The tools

The first column is the step in your list. Step 3 (the thesis) now holds three
tools from the design.

| Step | Tool | What it does | Comes from | Who calls it | Model or code inside |
|---|---|---|---|---|---|
| 1 | `get_history` | Loads the chat, the profile, the environment, the signals and decision states from earlier in the session, the pending question, the question count, and the products already shown. For the loop, it also reads the Situation Model: the current state, the open hypotheses, and the open gaps. | `advisor_chat.py:42, 51-65, 79-118`, `signal_state.py:44`, `decision_state_history.py:67`, `thesis_answers.py:33`, `thesis_reasoner.py:52`, `weather_service.py:6` | Code, before the loop. The model does not see this tool. | Code (database reads, one weather call) |
| 2 | `detect_signals` | Runs the signal detector and the intent detector at the same time, as today (`pipeline.py:353-356`). It reads the messages that its caller gives it. For the loop, it is the information processor of the design (design §1). It returns each fact with a quote. | `signal_detector.py:103-151`, `intent_detector.py:5-77`, `session_intent_service.py:7-19` | Code, on every turn, after `get_history` (decision D1) | Model (`gpt-4.1-mini`) |
| 3 | `generate_thesis` | The thesis step of today. It writes the likely cause, and it can ask one question. | `thesis_reasoner.py:55-236` | `fixed_plan.py` only. In the loop, the model does this work itself. | Model (`o3`, low effort) |
| 3 | `retrieve_evidence` | Takes one or more hypotheses. Searches the blog posts for each one. Adds the customer facts that relate to it. Returns the hypotheses with ids, and the evidence items, each with its source. | New (design §3.3). Data: `data/simasia/emerson_blog_corpus.txt` | The model | Code (one embedding call for each hypothesis) |
| 3 | `assess_hypotheses` | Takes the links that the model makes between evidence and hypotheses, and one assessment for each hypothesis. Checks that every evidence id came from a tool or from the Situation Model. Returns the checked links and the new assessments. | New (design §3.4) | The model | Code |
| 3 | `identify_information_gaps` | Takes the proposed decision, the open hypotheses, and the gaps that the model sees. Adds the gaps from the readiness requirements. Checks if the Situation Model already holds the answer. Returns each gap with its importance and its method. | New (design §3.5) | The model | Code |
| 4 | `build_strategy` | Takes the signals and the intent. Returns the decision state, the routine rules, and the product filters. Each rule that fires is also returned as evidence. | `decision_engine.py:378-416`, `texture_modifiers.py:25` | The model | Code |
| 5 | `delivery_plan` | The JTE. Takes the strategy. Returns the mode, the depth, the call to action, the product exposure, the tone, and the question strategy. | `jte.py:27-148` | Code, right after `build_strategy`. The model gets both results in one observation. | Code |
| 6 | `search_products` | Takes one routine step (for example "cleanse"), the decision state, and a short need. Searches the index, adds the expert first choices, reranks, and checks live stock in Shopify. Returns up to N products, with a reason for each. | `pipeline.py:29-302`, `stock_check.py:60`, `query_products.py:32-70`, the per-step search in `app/agents/recommendation/lib/create_recommendations.py:3-63` | The model, once for each routine step, all at the same time | Code (one embedding call, one Shopify call) |
| 7 | `compose_response` | **Ends the turn.** `advise` takes the handover (section 6.5) and the chosen product ids, fills the single-call prompt, and streams the reply. `ask` takes one question and its tap options, checks the question rules, and sends the question. `qualified` tells the guest what the concierge cannot yet say, and that a person will follow up. | `response_composer.py:589-645, 894-929`, `knowledge/question_rules.py` (from `thesis_reasoner.py:177-202`) | The model, last | `advise`: model (`gpt-4.1`, streamed). `ask` and `qualified`: code. |

**"Resync" in your list** is the live Shopify stock check (`stock_check.py:60`).
It stays inside `search_products`.

**Why code calls some tools.** Each step of the loop is one `o3` call, about 4.5
seconds. Code calls a tool when the tool must run on every turn, or when the tool
has no choice to make. The model calls a tool only when there is a real choice.

**The weather.** `get_history` calls the weather service when the profile gives
a city. There are two gaps:

- The profile field `location` (`advisor_chat.py:115`) feeds the hard water check,
  which takes a country (`hard_water_service.py:1`). The weather call needs a city
  (`weather_service.py:6`). Check what the onboarding stores in `location` first.
- The map from weather values to the low, medium, and high bands does not exist
  yet (`advisor_chat.py:109-113`). Phase 4b builds it.

### 4.5 The harness: what code always does

The model cannot skip these steps.

| Duty | Today |
|---|---|
| Run `get_history` before the loop | `advisor_chat.py:51-65, 79-118` |
| Run `detect_signals` after `get_history`, save each fact as a record, and update the current state | New (section 5) |
| Save the chat messages | `advisor_chat.py:66-76, 124-128, 169-171` |
| Merge the new signals with the signals from earlier in the session | `session_signal_service.py:28-35` |
| Run `delivery_plan` right after `build_strategy` | `pipeline.py:422` |
| Run the readiness check right after `identify_information_gaps` | New (section 6.4) |
| Save the hypotheses, the evidence, the evidence links, the gaps, and the readiness result | New (section 5) |
| Save the decision state on advice turns only | `pipeline.py:411-415, 461` |
| Give the question count to `compose_response`, which applies the question rules in `ask` mode | `thesis_reasoner.py:30, 177-195, 214-218` |
| Accept evidence ids only from tool results in this turn or from the Situation Model | New |
| Accept product ids only from `search_products` results, never from blog passages | New |
| Prefer products that were not shown before | `pipeline.py:296-299`, `advisor_chat.py:42, 152-153` |
| Send product cards only for products that the reply names | `pipeline.py:305-336, 453-459` |
| Add a case for Rita when `compose_response` runs in `qualified` mode | New (section 6.4) |
| Run the alerts after the signals are known | Moved from `web_chat_agent/orchestrator.py:124-135` |
| Run the word checks on the final reply and log the result | `tone_rules.py:137` (not live today) |
| During the A/B test, also write the old tables, so `fixed_plan.py` can take over a turn | New (section 5.5) |
| Fall back to `fixed_plan.py` on a time-out, a bad tool call, or an error | New |

### 4.6 Limits and speed

The design asks for a loop with limits (design §5). The limits are:

- a maximum of 6 model steps,
- a maximum of 20 seconds before the first word of the reply,
- on a time-out, a bad tool call, or an error: `fixed_plan.py` takes the turn.

**Speed.** The note in `provider.py:73-75` measured about 4.5 seconds for one
`o3` call at low effort. Three steps cost about 13 seconds before the reply
starts. `detect_signals` adds about 1 to 2 seconds before the loop. Each extra
step adds about 4.5 seconds. If the model called every tool one after the other,
the guest would wait more than 30 seconds. These numbers are estimates. Phase 0
measures the real time of today, and the A/B test decides if the cost is
acceptable. The status events ("Checking your profile…", "Finding products for
your wash step…") show progress while the guest waits.

### 4.7 The stream events

The loop sends the same event types as today. The order changes a little.

| Event | Today | In the loop |
|---|---|---|
| `status` | 4 fixed texts (`pipeline.py:349, 431, 435`) | One text for each tool call |
| `strategy`, `delivery_plan` | `pipeline.py:416-426` | After `build_strategy` and `delivery_plan` |
| `thesis` | `pipeline.py:401-402` | A short form of the handover |
| `clarification` | `pipeline.py:403-409` | After `compose_response` in `ask` mode passes the rules |
| `content`, `token_usage` | `pipeline.py:448-451` | From `compose_response` in `advise` or `qualified` mode |
| `products` | `pipeline.py:453-459` | No change |
| `error` | `advisor_chat.py:163-166` | No change |
| `trace` | (new) | One event for each tool call: the name, the time, and the status. The website ignores unknown types. The A/B script reads them. |

### 4.8 How the design fixes the focus-group problems

1. **The jump to buildup.** `detect_signals` reads the full session, not only the
   last 10 messages, and it must quote the guest for each fact. Buildup is now
   one hypothesis among several, not a fact. The readiness requirements for
   `reset_first` make the porosity, the density, and what the guest already
   tried mandatory. If one of them is not known, `identify_information_gaps`
   returns it. The model then looks it up or asks before it advises a reset. The
   engine still applies Rita's rules, so low porosity still blocks a false repair
   path (`decision_engine.py:84-89`).
2. **"I clarified last week."** `detect_signals` reads the whole session and sets
   `clarified_recently` with a quote. The engine then blocks a second reset
   (`decision_engine.py:76-82`). The fact stays in the Situation Model with its
   date, so later sessions also see it. The A/B scenario set includes this exact
   focus-group message.
3. **One product for each step.** The model calls `search_products` once for each
   routine step. `compose_response` takes up to 3 products for each step
   (decision D3). The two limits in the writer change: the cap of 3 products
   (`response_composer.py:571`) and "one per routine step"
   (`response_composer.py:75`). The JTE keeps its four exposure levels, but each
   level now sets a number of products for each step, not a total of one.

---

## 5. The Situation Model

### 5.1 What it keeps apart

Each record has a category (design §8.3):

| Category | Example | Who writes it |
|---|---|---|
| `user_reported_fact` | "I clarified last week", with the quote | `detect_signals`, through the harness |
| `observation` | A fact from the profile or an event | `get_history`, through the harness |
| `hypothesis` | "Buildup from heavy butters" | The loop model, through the harness |
| `evidence` | A blog passage, or a rule that fired | Tools, through the harness |
| `expert_confirmed_assessment` | Rita confirms a cause | Rita, from her review |
| `constraint`, `preference` | A budget, or "a short routine" | `detect_signals`, through the harness |
| `decision` | The decision state that the guest got | The harness, on advice turns |
| `outcome` | "My curls are better now" | `detect_signals`, through the harness |

A model opinion and a confirmation from Rita are never the same record. A
confirmation covers only the claim that Rita reviewed (design §11).

### 5.2 The tables

The design has 18 entities. Nine become tables now. The other nine use a thing
that exists already, or live inside a parent table for now. Each one keeps the
field names of the design. Thus a later split moves data, and the Pydantic
contracts in `app/chat/contracts.py` do not change.

**Build now** (one file, `scripts/sql/create_situation_model.sql`):

| Table | Entity in the design | Note |
|---|---|---|
| `situation_records` | SituationRecord (§8.3) | Rows are only added. Code changes only the `status` of a row. |
| `situation_fields` | SituationField (§8.4) | The current state. One row for each field. |
| `executions` | Execution (§12) | One row for each turn. For now, a JSON column `actions` holds the InvestigationAction list. This table is also the trace. It came early: `scripts/sql/create_executions.sql`, written by the live chat since phase 0. |
| `hypotheses` | Hypothesis (§9.1) | For now, a JSON column `assessments` holds the HypothesisAssessment versions. |
| `evidence` | Evidence (§9.3) | For now, the source fields (`source_type`, `reference`, `published_at`) are on the row. |
| `evidence_links` | EvidenceLink (§9.4) | One evidence item can support one hypothesis and contradict another. |
| `information_gaps` | InformationGap (§10.1) | For the loop, it replaces the pending question in `thesis_answers`. |
| `decision_readiness` | DecisionReadiness (§10.3) | |
| `expert_validations` | ExpertValidation (§11) | A row with an empty `decision` is a case that waits for Rita. |

**Use something else for now:**

| Entity in the design | For now |
|---|---|
| Customer (§8.1) | The Supabase user that exists (`user_id`). |
| Session (§12) | The `session_id` that `chat_messages` already uses. |
| SituationModel (§8.2) | One for each customer. The rows use `customer_id`. The version is the highest `situation_fields.version`. |
| RecordAnnotation (§8.5) | Waits. A correction from the guest is a new record with `supersedes_id`. Rita's labels go into `expert_validations`. |
| Source (§9.2) | Fields on `evidence`. A table comes with the first scientific source, because those sources need authority data. |
| HypothesisAssessment (§9.5) | The JSON column on `hypotheses`. |
| DecisionRequirement (§10.2) | The config file `knowledge/readiness_requirements.py` (section 6.4). |
| InvestigationAction (§12) | The JSON column on `executions`, and the `trace` stream event. |
| Outcome (§12) | A `situation_records` row with the category `outcome`. |

The chat stays in `chat_messages`. The design says that the Situation Model is
not the conversation (design §16).

### 5.3 Record statuses

The design gives five statuses (design §2). For now, code sets three of them:

- `active`: the record is true now.
- `superseded`: a newer record replaces it, for example when the guest corrects
  a fact.
- `conflicting`: two active records disagree. The loop sees both.

`dormant` and `invalidated` wait. Later, Rita or a time rule sets them.

### 5.4 An unknown value stays unknown

Today a hair type that the app does not have becomes "3B", and an unknown
porosity or density becomes "medium" (`advisor_chat.py:88-94`). In the Situation
Model, such a value has the status `unknown`. The decision engine still needs a
value for each field (`models.py:11-14`). So when the readiness result allows the
method `proceed_with_qualification`, code gives the old default to the engine.
The handover then lists the guess as a limitation, and the reply says it. The
engine logic does not change. `fixed_plan.py` keeps the defaults, as today.

### 5.5 During the A/B test

The loop writes the new tables. It also writes the old tables (`signal_events`,
`decision_state_events`, `thesis_answers`). If the loop fails and `fixed_plan.py`
takes the turn, the fixed plan still finds the facts of the session.

---

## 6. The evidence engine

### 6.1 Hypotheses

The loop model forms the hypotheses in its own reasoning (design §3.2). It gives
them to `retrieve_evidence`, and the harness saves them. More than one hypothesis
can stay open. The model does not have to pick one winner (design §3.4). Each
hypothesis has a status:

`proposed` → `under_investigation` → `supported`, `weakened`, `rejected`, or
`unresolved`

The hypotheses carry over from turn to turn through the Situation Model. For
example, if the concierge asks a question to test a hypothesis, the next turn
finds that hypothesis and the answer.

The best-supported hypothesis is not enough reason to act. The readiness check
decides that (section 6.4).

### 6.2 Knowledge sources

| Source (design §3.3) | Now | Later |
|---|---|---|
| Brand knowledge: `emerson_blogs` | 56 Emerson blog posts in `data/simasia/emerson_blog_corpus.txt` (3,342 lines). Each post starts with a `Source:` line that gives its link (line 1). | No change |
| Diagnostic rules | The decision engine, in code. Each rule that fires becomes an evidence item with the source type `diagnostic_rule` and the rule as its reference. | No change. The rules stay code. |
| Customer knowledge | The Situation Model. It is not a document collection (design §3.3). | No change |
| `scientific_knowledge` | Waits. The source type exists. | When someone writes and checks the content |
| `expert_knowledge` | Waits. The source type exists. | When someone writes and checks the content |

**The blog index.** Phase 4b adds `scripts/catalogue/index_blogs.py`. The script
splits each post into passages and loads them into the Pinecone index, in the
namespace `emerson_blogs`, apart from the products. It uses the same embedding
model as the products (`text-embedding-3-small`, 384 dimensions). Each passage
keeps its link and its post date. If you move the blog file, also change
`scripts/catalogue/build_emerson_simasia_corpus.py:23`, which writes it.

> **Caution:** the blog posts name products. For example, line 9 names
> "Kinky-Curly Curling Custard". The model must take products only from
> `search_products`, because only that tool checks the stock. The harness
> enforces this rule (section 4.5).

**Retrieval** is semantic search with a filter on the source type. Keyword
search waits.

### 6.3 The evidence check

For each link between evidence and a hypothesis, the model fills the fields of
`EvidenceLink` (design §9.4):

- the relationship: `supports`, `contradicts`, `contextual`, or `inconclusive`,
- the relevance and the directness,
- the rationale,
- the limitations: what the evidence cannot show.

Code adds the authority (from the source type) and the freshness (from the post
date). Code also checks that every evidence id is real. The design lists eight
checks (design §3.4). "Independence" waits. A separate evaluator also waits. It
comes only if the A/B test shows that the loop model judges badly.

### 6.4 Gaps and readiness

**Readiness requirements.** `knowledge/readiness_requirements.py` lists what each
decision needs before advice. The design calls these configuration, not customer
data (design §10.2). Each requirement has a level: `mandatory`, `conditional`,
or `optional`. Rita approves the file (decision D8). An example:

| Decision | Requirement | Level |
|---|---|---|
| `reset_first` | What the guest already tried | mandatory |
| `reset_first` | The porosity | mandatory |
| `reset_first` | The density | conditional: when the hypothesis is buildup from heavy products |

**Gaps.** `identify_information_gaps` returns each gap with its importance and
one method (design §3.5):

| Method | Now |
|---|---|
| `retrieve_customer_history` | Yes: the tool checks the Situation Model first |
| `retrieve_knowledge` | Yes: another `retrieve_evidence` step |
| `ask_customer` | Yes: `compose_response` in `ask` mode |
| `inspect_image` | Waits. For now the tool returns "not available". |
| `expert_review` | Yes, but not live (see below) |
| `proceed_with_qualification` | Yes: advise, and say what is not known |
| `not_required` | Yes |

A gap does not always lead to a question (design §3.5). The question limit, a
maximum of 2 in a row, still applies.

**The readiness check.** Code runs it right after `identify_information_gaps`.
The mandatory rules are code, not prompt text (design §4). The result and the
next action:

| Readiness result | Next action |
|---|---|
| Ready | `compose_response`, `advise` |
| Needs customer information | `compose_response`, `ask`. If the question limit stops it: `advise` with a qualification. |
| Needs more evidence | Another `retrieve_evidence` step, inside the limits. If no step is left: `qualified`. |
| Needs expert review | `compose_response`, `qualified`, and a case for Rita |
| Conflicting information | `ask` to settle it, or `qualified` |
| No safe pathway | `compose_response`, `qualified` |

**Expert review is not live.** Rita cannot answer during a chat. In `qualified`
mode, the reply tells the guest that a person will follow up. The harness adds a
row with an empty `decision` to `expert_validations`. `review_store.py` cannot
take this job, because it writes files in `data/reviews/` (`review_store.py:35`),
and Render does not keep these files.

### 6.5 The handover

At the end of the loop, the model gives the handover to `compose_response`
(design §6). The handover has fixed fields:

- the current assessment of the situation,
- the relevant customer facts, with the quotes from the guest,
- the hypotheses that the evidence supports, and the hypotheses that stay open,
- the evidence references, with their links,
- the limitations and the guesses, for example a porosity that is not known,
- the readiness result and the approved pathway (the decision state),
- the delivery plan from the JTE (the design has no part for the JTE, so it goes
  here),
- what the reply must tell the guest, and the routine steps.

The writer must not invent a diagnosis or skip the readiness result (design §6).
The single-call prompt (`response_composer.py:365-416`) gets one new slot for the
handover.

---

## 7. What we build now, and what waits

| Part | Build now | Build later |
|---|---|---|
| Knowledge sources | `emerson_blogs`, Rita's rules (code), the Situation Model | `scientific_knowledge`, `expert_knowledge` |
| Retrieval | Semantic search with a source filter | Keyword search next to it |
| Evidence check | Five fields from the model, two from code | Independence; a separate evaluator if the A/B test asks for it |
| Tables | 9 of 18 (section 5.2) | The other 9, with the same field names |
| Record statuses | `active`, `superseded`, `conflicting` | `dormant`, `invalidated` |
| Executions | One for each chat turn | One for each concern |
| Expert review | A case for Rita, and a qualified reply | A live handoff to a person |
| Image inspection | The method exists and returns "not available" | Image analysis |
| Readiness requirements | A config file | A table, if Rita must change it without a deploy |
| Products | `search_products` (this plan keeps it) | Product knowledge as a source of evidence |

---

## 8. Code layout and tool rules

### 8.1 Folder layout

The folders go from broad to narrow (4 December 2026). Each feature holds its
own route (`route.py`). There is no `api/` folder. You approved four changes
to the first layout of this section, so that `app/chat/` stays easy to read:

1. The files that run a turn are in `chat/turn/`, not loose in `chat/`.
2. The Situation Model has one folder, `chat/situation/`. The first layout put
   the reads in `core/` and the writes in `chat/`.
3. Each tool has one `tool.py`, not a `schema.py` and a `run.py` (section 8.2).
4. The A/B script is in `scripts/replay/`, not in a new `scripts/eval/` folder.

```
app/
  main.py                    one FastAPI app (Phase 1 stays a second app)
  chat/
    route.py                 POST /api/advisor/chat/stream; picks the engine
    search_route.py          POST /search/products
    contracts.py             the Pydantic models, including the Situation Model (was models.py)
    turn/
      fixed_plan.py          the order of today, built from the same tools (was pipeline.py)
      loop.py                the ReAct loop (o3, low effort)
      system_prompt.py       the role, the tool rules, and the limits
      harness.py             the work that code always does on each turn
      readiness.py           the readiness check
      turn_record.py, product_cards.py   moved here, no change
    situation/
      read.py                reads records and the current state (tools may import it)
      write.py               writes records and the current state (harness only)
    knowledge/
      decision_states.py     one entry per decision state: notes, cause, search words
      question_rules.py      should_ask and question_text (from thesis_reasoner.py)
      readiness_requirements.py   what each decision needs before advice
    tools/
      registry.py            tool name -> schema, run function, who can call it
      get_history/           chat, profile, environment, weather, Situation Model
      detect_signals/        signal_detector.py + intent_detector.py
      generate_thesis/       thesis_reasoner.py (fixed_plan.py only)
      retrieve_evidence/     hypotheses -> blog passages and customer facts
      assess_hypotheses/     checks the evidence links from the model
      identify_information_gaps/   facts that the app does not have, and how to get them
      build_strategy/        decision_engine.py + texture_modifiers.py
      delivery_plan/         jte.py
      search_products/       index search, first choices, rerank, stock check
      compose_response/      response_composer.py, with the ask and qualified modes
  core/
    config.py                every environment variable in one place
    llm.py                   provider.py + a new call_with_tools()
    database.py              supabase_service.py + db_service.py
    catalogue.py             pinecone_config.py + query_products.py, + a blog passage search
    environment.py           hard water, sweat, weather helpers
    resilience.py            no change
  routine/                   not part of the chat
    quiz/, plans/, recommendations/
  tracking/                  not part of the chat
    hair_events/, alerts/, user/
scripts/
  catalogue/                 + index_blogs.py (new)
  replay/                    replays, the scenario set, the baseline, + compare_engines.py (new)
  review/                    the review scripts, tone_rules, tone_judge, prompt_version, review_store
  phase1/  enrichment/
  sql/                       + create_situation_model.sql (new)
tests/
  tools/ (new)  loop/ (new)  the other tests stay at the top
                (a live test has the `live` mark and runs only with --live)
```

### 8.2 The tool contract

Each tool folder holds a `tool.py`, next to the files that do the work:

- a Pydantic input model and a Pydantic output model. The JSON schema for the
  model comes from the input model.
- one function, `async def run(inp: Input, ctx: TurnContext) -> Output`.
- the tests are in `tests/tools/<name>/`.

Rules:

1. A tool can import `app.core`, `app.chat.contracts`, `app.chat.knowledge`,
   and `app.chat.situation.read`. **A tool must not import another tool.**
2. A tool does not write to the database. It returns data. The harness writes.
   The Situation Model writes are in `app/chat/situation/write.py`, which tools
   cannot import.
3. A tool does not raise an error to the loop. It returns an `error` field. The
   loop shows the error to the model as an observation.
4. A test in `tests/loop/test_boundaries.py` reads the imports of each tool and
   fails if rule 1 or rule 2 is broken.

With these rules, a change to one tool can break only that tool and its own tests.

---

## 9. What happens to each part of today's code

Labels:

- **TOOL**: becomes a tool or part of a tool.
- **HARNESS**: becomes code that runs on every turn.
- **CORE**: becomes a shared helper in `app/core/`.
- **KEEP**: stays as it is, maybe in a new folder.
- **FIX**: stays, with a named change.
- **DELETE**: has no callers, or is replaced. Removed.
- **VERIFY**: removal depends on an answer from you (section 13).

### 9.1 Entry points, config, and deploy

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

### 9.2 API layer (`app/api/`)

| Element | Label | What happens |
|---|---|---|
| `advisor_chat.py:33-173` | FIX | Becomes `app/api/advisor.py`. The route stays thin. It picks the engine (`fixed` or `react`) and streams. |
| `advisor_chat.py:38-76` history and save | TOOL + HARNESS | The read (`:51-65`) moves to `get_history`. The save (`:66-76`) moves to `harness.py`. |
| `advisor_chat.py:79-105` `_build_profile` | TOOL | Moves to `tools/get_history/profile.py` in phase 3. `app/agents/orchestrator.py:8` then imports it from there, not from the API layer. For the loop, a value that the guest did not give stays `unknown` (section 5.4). |
| `advisor_chat.py:108-118` environment | TOOL | Moves to `get_history`, with the profile. It adds the weather (section 4.4). |
| `chat.py:59-283` (Empath chat, stream, warmup) | VERIFY → DELETE | Replaced by the advisor route. Delete after D2. |
| `chat.py:286-408` (`/event`, `/vitals`, `/events`, `/session`) | VERIFY | These feed `hair_events`. Keep them in `app/tracking/hair_events/route.py` if the app still logs hair events. |
| `orchestrator.py:7-35` | KEEP | Becomes `app/routine/quiz/route.py`. |
| `search.py:13-21` | VERIFY → DELETE | It is broken (no `await` at line 20). `search_products` replaces it. Fix it only if a client calls it. |
| `models.py:10-142` | FIX | `HairEvent` (`:47`) moves to the services, so `db_service.py:7` stops its import from the API layer. The chat models (`:68-83`) go with `chat.py`. |
| `errors.py:3-33` | DELETE | Only `chat.py` uses it. |
| `plan.py:1-214` | KEEP | Phase 1. No change. |
| `recommendations.py`, `scenarios.py`, `user.py` | KEEP | Alerts, push, and cron. Not part of the chat. |
| `CHAT_OPTIMIZATION_PROPOSAL.md` | DELETE | An old proposal for `chat.py`. |

### 9.3 The current pipeline (`app/services/decision_state/`)

| Element | Label | What happens |
|---|---|---|
| `pipeline.py:29-104` query layers | TOOL | `search_products`. The search words move to `knowledge/decision_states.py`. |
| `pipeline.py:107-110` "dashboard backwards compatibility" aliases | DELETE | After the dashboard uses the tools. |
| `pipeline.py:112-170` flag aliases, score, rerank | TOOL | `search_products`. |
| `pipeline.py:173-258` expert first choices | TOOL | `search_products`. The product ids at `:191-195` stay in code (they need review when Rita changes them). |
| `pipeline.py:261-302` fetch | TOOL | `search_products.run`. The total limit of 5 (`:302`) becomes a limit for each step. |
| `pipeline.py:305-336` name match and product card | HARNESS | Product cards. |
| `pipeline.py:339-461` `run_concierge_pipeline` | FIX | Becomes `fixed_plan.py`: the same order, built from the tools. It calls the seven tools of your list in today's order. It is the control arm of the A/B test and the fallback of the loop. |
| `decision_engine.py:1-416` | TOOL | `build_strategy`, moved without logic changes. `_STRUCTURAL_PRIORITY_STATES` (`:16`) becomes public for the dashboard. |
| `jte.py:1-148` | TOOL | `delivery_plan`, its own tool. Code runs it right after `build_strategy`. The meaning of `product_exposure` changes per D3. |
| `texture_modifiers.py:1-26` | TOOL | Part of `build_strategy`. |
| `stock_check.py:1-69` | TOOL | Part of `search_products` (the "resync" in your list). The memory cache (`:28`) stays. |
| `response_composer.py:25-206` the instruction tables | TOOL | `compose_response`. `_DECISION_EXPLANATIONS` (`:154`) moves to `knowledge/decision_states.py`. |
| `response_composer.py:63-78` CTA and exposure | FIX | Line 75 allows only one product for each routine step. Rewrite it per D3. |
| `response_composer.py:219-357` voice blocks | TOOL | `compose_response`. No text change in this rebuild. Tone work stays separate. |
| `response_composer.py:365-416` single-call prompt | TOOL + FIX | `compose_response`, `advise` mode. Add one slot for the handover (section 6.5). |
| `response_composer.py:436-498, 830-891` two-call variant | KEEP (offline) | It lost the test (`data/reports/chained_comparison_v2.md:3-5`). Only `scripts/compare_chained.py` uses it. Delete it after D6 if nobody needs it. |
| `response_composer.py:564-582` products section | FIX | Change the total cap of 3 at `:571` to a cap for each step. Group the products by step. |
| `response_composer.py:589-811` ranked and floor modes | KEEP | `scripts/evaluate_tone_ranking.py` uses them. The A/B test can turn on the floor mode as a third arm. |
| `models.py:1-182` | KEEP | Becomes `app/chat/contracts.py`. Check two fields that look unused: `SessionSignal.decision_state` (`:39`) and `EnvironmentalContext.environmental_intent` (`:49`, used only by the dead `router.py`). |
| `decision_state_history.py:1-68` | TOOL + HARNESS | The read (`:67`) moves to `get_history`. The write stays in the harness and runs after advice. |
| `router.py:1-41` | DELETE | No file imports it. |
| `decision_state_resolver.py:1-9` | DELETE | Only `router.py` imports it. |
| `response_handlers.py:1-76` | DELETE | Only `router.py` imports it. |

### 9.4 Signals, intent, questions

| Element | Label | What happens |
|---|---|---|
| `session_signal/signal_detector.py:6-15` `SIGNAL_NAMES` | KEEP | The one source of the list. |
| `signal_detector.py:22-101` prompts | TOOL | `detect_signals`. The signal definitions also go into the loop system prompt, so both readers use the same words. Make `_DETECTION_PROMPT` public, because `plans/generator.py:88` and `scripts/enrichment/detect.py` import it. |
| `signal_detector.py:103-151` detection | TOOL | `detect_signals`. Code calls it on every turn, in both engines (D1). |
| `session_signal/session_signal_service.py:8-36` | HARNESS + DELETE | The window of 10 messages (`:15`) moves to `fixed_plan.py`, which gives it to `detect_signals`. The merge with earlier signals (`:28-35`) moves to the harness. The file is then empty. Delete it. |
| `session_signal/signal_state.py:9-18` | FIX | Delete the second copy of `SIGNAL_NAMES`. Import it. |
| `signal_state.py:21-82` | TOOL + HARNESS | The read (`:44`) moves to `get_history`. The write (`:48`) stays in the harness. For the loop, the harness also writes each fact to `situation_records` (section 5). |
| `signal_state.py:85` `get_session_snapshot` | DELETE | No callers. |
| `session_intent/intent_detector.py:5-77` | TOOL | Part of `detect_signals`. It runs at the same time as the signal detector, as today (`pipeline.py:353-356`). |
| `session_intent/session_intent_service.py:7-19` | TOOL | Part of `detect_signals`. The window of 10 messages (`:9-11`) becomes a choice of the caller. |
| `clarification/clarification_generator.py:1-59` | DELETE | Runs only when `THESIS_CLARIFY=0` (`pipeline.py:364`). Delete it when `fixed_plan.py` drops that gate. |
| `thesis/thesis_reasoner.py:29-53` paths and limits | FIX | `THESIS_PATHS` moves to `knowledge/decision_states.py`. `MAX_QUESTIONS` stays. |
| `thesis_reasoner.py:55-175` prompt | TOOL | `generate_thesis`, which only `fixed_plan.py` calls. The loop model does this reasoning itself. The rules about lead-ins also go into the loop system prompt. |
| `thesis_reasoner.py:177-202` `should_ask`, `question_text` | FIX | Move to `knowledge/question_rules.py`. `compose_response` (`ask` mode) and `generate_thesis` both import them, so neither tool imports the other. |
| `thesis_reasoner.py:205-236` `run_thesis_step` | TOOL | `generate_thesis.run`. |
| `thesis/thesis_answers.py:18-65` | TOOL + HARNESS | The read of the pending question (`:33`) moves to `get_history`. The save to `thesis_answers` stays in the harness. For the loop, `information_gaps` replaces the pending question (section 5). |

### 9.5 Tone and review

| Element | Label | What happens |
|---|---|---|
| `tone_rules.py:1-171` | HARNESS + KEEP | The harness runs `check()` (`:137`) on each final reply and logs the result. |
| `tone_guard.py:1-314` + `app/simasia_emerson_head.joblib` + `simasia.toml` | KEEP | Move to `services/tone/`. Make `_artifact_path`, `_embedding_key`, and `_read_config` public, because two scripts import them. |
| `tone_judge.py:1-216` | KEEP | The A/B judge. |
| `tone_registers.py:1-242` | KEEP | Used by `tone_guard` guidance and `scripts/build_off_brand_corpus.py`. |
| `prompt_version.py:1-142` | FIX | `collect()` (`:44`) must also read the loop system prompt, so a prompt version covers the new text. |
| `review_store.py:1-179` | KEEP | Rita's review loop for reply tone. It writes files in `data/reviews/` (`:35`), so live cases from the chat go to `expert_validations` instead (section 6.4). |

### 9.6 Model, data, and catalogue helpers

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
| `services/environmental_factors/*.py` | CORE + TOOL | `app/core/environment.py`. `get_history` calls `weather_service.py:6` and `hard_water_service.py:1`. |
| `services/librarian_service.py:1-285` | VERIFY | Only `chat.py` uses it. It reads `hair_events`. If hair events still matter, add them to `get_history`. Else DELETE with `chat.py`. |
| `services/add_user_id_migration.sql`, `services/supabase_migration.sql` | KEEP | Move to `scripts/sql/`. |
| `utils/cost_calculator.py` | KEEP | `agents/orchestrator.py:7` uses it. Move to `app/core/`. |
| `utils/error_logger.py` | DELETE | Only `chat.py` uses it. |

### 9.7 The routine generator (`app/agents/`)

| Element | Label | What happens |
|---|---|---|
| `agents/orchestrator.py:1-208` | KEEP + FIX | Stays as the routine generator. Fix the import at `:8` (phase 3). `build_form_strategy` (`:37-44`) then calls the `build_strategy` tool. |
| `agents/input/lib/find_advice.py`, `classifier.py` | KEEP | The routine generator uses them. `tests/test_classifiers_new.py` has 14 asserts. |
| `agents/routine/lib/routine_prompt.py`, `save_response.py` | KEEP | The routine generator uses them. |
| `agents/empath_diagnostic.py:1-186`, `agents/summarizer.py:1-103` | VERIFY → DELETE | Only `chat.py` uses them. |
| `agents/web_chat_orchestrator.py:1-69` | DELETE | No file imports it (`docs/chat-orchestration.md:50-56`). |
| `agents/discovery_agent.py`, `agents/faq_agent.py`, `agents/hair_advisor_agent.py` | DELETE | Only `agents/web_chat_orchestrator.py` imports them. |
| `app/old/hair_profile/*` | DELETE | No file imports them. |

### 9.8 The web chat (`app/web_chat_agent/`)

| Element | Label | What happens |
|---|---|---|
| `router.py:1-106`, `orchestrator.py:1-221`, `discovery_agent.py`, `faq_agent.py`, `hair_advisor_agent.py`, `models.py` | VERIFY → DELETE | Replaced by the advisor route. **Move the alerts call (`orchestrator.py:124-135`) into the harness first**, or the chat alerts stop. |
| `orchestrator.py:22-87` `ProfileObserver` | DELETE | The idea stays: the loop model reads hair facts from the chat itself. |
| `orchestrator_v2.py:1-74`, `decomposer.py:1-91` | DELETE | No route. Only `tests/compare_orchestrators.py` and `tests/test_decomposer.py` use them. |

### 9.9 Services that are not part of the chat

| Element | Label | What happens |
|---|---|---|
| `services/alerts/*` | KEEP + FIX | `process_alerts` (`alert_service.py:9`) gets its chat-time call from the harness. |
| `services/recommendations/*` | KEEP | Push and saved recommendations. |
| `services/plans/*` | KEEP + FIX | Phase 1. `generator.py:13-14` then imports from `app.chat`. `generator.py:88` imports the public detection prompt. |

### 9.10 Tooling outside `app/`

| Element | Label | What happens |
|---|---|---|
| `scripts/dashboard.py:1-1162` | FIX | Becomes a tool bench: run one tool, or a full turn with either engine. It stops its imports of private names (`:25, :33`). |
| `scripts/enrichment/*.py` | KEEP | The Klaviyo pipeline. `detect.py` and `signal_judge.py` depend on `SIGNAL_NAMES` and the detection prompt. Keep those names stable. |
| `debug_500_error.py`, `debug_chat_error.py`, `debug_chat_quick.py`, `list_models.py` | DELETE | One-time debug files at the repo root. |
| `scripts/compare_chained.py`, `replay_whatsapp.py`, `pipeline_replies.py` | KEEP | Move to `scripts/eval/`. They are the models for `compare_engines.py`. |
| `scripts/train_emerson_tone.py`, `retrain_tone_from_feedback.py`, `build_emerson_simasia_corpus.py`, `build_off_brand_corpus.py`, `check_corpus_separation.py`, `calibrate_judge.py`, `evaluate_tone_ranking.py` | KEEP | Move to `scripts/tone/`. |
| `scripts/review/reviews.py`, `build_review_artifact.py`, `build_blind_review.py`, `blind_review_template.py`, `prompt_versions.py`, `audit_prompt_rules.py` | KEEP | Move to `scripts/review/`. |
| `scripts/phase1_*.py` | KEEP | Move to `scripts/phase1/`. |
| `scripts/catalogue/merge_product_matrix.py` | KEEP | Move to `scripts/catalogue/`. |
| `scripts/load_test_report_*.json` | KEEP | Move to `data/load_tests/`. |

### 9.11 Data, SQL, and files at the repo root

| Element | Label | What happens |
|---|---|---|
| `scripts/sql/*.sql` | KEEP | Add `scripts/sql/create_situation_model.sql` (section 5). Its `executions` table also holds the trace (D5). |
| `data/reviews/`, `data/prompt_versions/`, `data/pipeline_runs/`, `data/replays/`, `data/simasia/` | KEEP | `data/simasia/emerson_blog_corpus.txt` also becomes the source for `retrieve_evidence`. Do not move it: `simasia.toml:25` and `scripts/train_emerson_tone.py:87` read it from this path. |
| `data/focus_group_*.md`, `.pdf` (not committed) | KEEP | The A/B scenario source. Commit only if they hold no personal data. They name guests by email now, so do not commit them as they are. |
| `Emerson Product Matrix_*.xlsx` (2 files at the root) | KEEP | Move to `data/catalogue/`. |
| `_chat.txt` | DELETE | A real customer chat. See D4. |
| `blind_review.html`, `breakage_review.html`, `repair_review.html`, `chained_comparison.md`, `chained_comparison_v2.md` | KEEP | Move to `data/reports/`. |
| `README.md`, `README.dev.md`, `ROADMAP.md`, `TONE_HANDOFF.md`, `PUSH_NOTIFICATIONS_SETUP.md`, `PHASE1_*.md` | FIX | Rewrite the README architecture after the switch. Delete `README.dev.md` (`README.md` says it is out of date). Move `PHASE1_*.md` to `docs/phase1/`. |
| `docs/*.md` | FIX | Update `chat-orchestration.md`, `decision-state-and-tone.md`, `signal-detection.md`, `testing.md`, and `known-limitations.md` after phase 6. |

### 9.12 Tests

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

## 10. The A/B test

`scripts/replay/compare_engines.py` follows the pattern of
`scripts/compare_chained.py`, which is deleted but kept in git at commit
`9f7865d`. It sends the same conversations through both
engines, three times each, because the model gives different answers on each run.
It uses the scenario set and the turn runner of phase 0
(`scripts/replay/scenarios.py`, `turn_runner.py`).

**Scenario set:**

- the focus-group conversations (11 guests, 112 messages,
  `data/focus_group_investigation_2026-11-29.md`), with the emails removed.
  `scripts/replay/replay_sessions.py` replays them from Supabase,
- `tests/routing_cases.py` and `tests/qa_scenarios.py`,
- three cases for the focus-group problems: a buildup complaint from a guest
  with low porosity, "I clarified last week", and a request for a full routine
  (`FOCUS_GROUP_CASES` in `scripts/replay/scenarios.py`).

**What it measures, for each arm:**

| Measure | How |
|---|---|
| Reply quality | `tone_judge.judge()` (`tone_judge.py:146`), the same six criteria as `compare_chained.py` |
| Word rule breaks | `tone_rules.check()` (`tone_rules.py:137`) |
| Decision state | Agreement with the expected state in the fixtures |
| Products | The number of products for each routine step, and how many are in stock |
| Questions | Questions asked, and questions in a row |
| Readiness | How often the loop checks the porosity, the density, and the past products before a reset. How often a guest gets advice while a mandatory fact is not known. |
| Latency | The time to the first `content` event, and the total time |
| Cost | Tokens from the `token_usage` events and the trace |

**Proposed switch criteria** (decision D5 confirms the numbers):

1. The loop scores the same as the fixed plan, or higher, on reply quality.
2. The loop gives no wrong decision state on the expert fixtures in
   `test_decision_routing.py` and `routing_cases.py`.
3. The loop fixes the three focus-group problems on their own transcripts.
4. The loop starts the reply no more than 8 seconds later than the fixed plan,
   at the median.
5. Rita prefers the loop in a blind review, or rates it the same
   (`scripts/review/build_blind_review.py`, `review_store.py`).

---

## 11. The order of the work

Each phase ends in a state that works and that you can ship. Do not start a phase
before the previous phase meets its "done when" line.

### Phase 0: a safety net (no change to behaviour)

1. Add `pytest` config and one command: `python -m pytest tests`.
2. Convert the PASS/FAIL files in section 9.12 to asserts. Mark live tests so
   they run only with `--live`.
3. Record the pipeline of today: `scripts/replay/replay_sessions.py` for the
   focus-group day, and `scripts/replay/run_scenarios.py` for the other
   scenarios in section 10, three runs each.

**Progress (4 December 2026):** steps 1 to 3 are done.

- `tests/conftest.py` adds the shared setup and the `--live` switch. There is
  no config file at the project root. `docs/testing.md` explains the command.
- The PASS/FAIL scripts are now `unittest` checks: `test_first_choice_products`,
  `test_stock_check`, `test_product_exposure`, `test_thesis_rules`,
  `test_hard_water`, `test_sweat_logic`. The last two printed PASS or FAIL
  but never failed.
- `test_alerts_e2e.py` and `test_full_weather.py` are live tests with real
  checks. `test_alerts_pipeline.py` was an interactive script with a broken
  import. It is now `test_alert_rules.py`, an offline check of the alert rules.
- `test_session_signals.py` and `test_signal_scenarios.py` had no expected
  results, so they are now demos: `session_signals_demo.py` and
  `signal_scenarios_demo.py`.
- The 2 failing tests in `test_form_strategy.py` checked old rules. Commit
  `79c4f1d` (28 November) made a mineral reset need the guest's own words, and
  commit `d9bdf35` gave protein only to damaged or high-porosity hair. Both
  commits changed other tests but not these two. The tests now check the
  current rules.
- The scenario set is in `scripts/replay/scenarios.py`. It holds the 30 QA
  scenarios, the routing cases, and the three focus-group cases.
  `replay_sessions.py` and `run_scenarios.py` share `turn_runner.py`.
- The first baseline (`data/baselines/scenarios_fixed_20261204-103212.json`,
  35 scenarios x 3 runs): every one of the 105 turns asked a question, so it
  records the routing and the questions, but no advice. The decision state was
  the expected one on 87 of 96 turns (misses: `qa_07`, `qa_13`, `qa_27`), and
  the same on every run for 34 of 35 scenarios. The low-porosity buildup case
  went to `reset_first` on 3 of 3 runs, which is the focus-group problem. The
  routine request went to `reinforce_current_routine` on 3 of 3 runs. The
  median time to the question was 8.0 seconds; the slowest was 37.5 seconds.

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
2. Make the private names public where other modules use them (section 3.2).
3. Fix the import from the API layer in `db_service.py:7`. The import in
   `agents/orchestrator.py:8` changes in phase 3, when the profile code moves
   into `get_history`.
4. Put the three decision-state dictionaries into
   `app/chat/knowledge/decision_states.py`.
5. Replace the index delete in `pinecone_config.py:30-39` with an error.
6. Remove `llm_call.py`. Callers use the provider.
7. Move the SQL files, the reports, the run outputs, and the product matrix files.
8. Remove `_chat.txt` from git (D4).

**Done when:** all tests pass. The baseline replay gives the same decision states
and the same product ids as phase 0. The reply text can differ, because the model
is not deterministic.

### Phase 3: tools behind a registry (no change to behaviour)

1. Create `app/core/` and `app/chat/` as in section 8.1.
2. Move each module into its tool folder, with its schema and its tests.
3. Move `should_ask` and `question_text` into `knowledge/question_rules.py`.
4. Rewrite `run_concierge_pipeline` as `fixed_plan.py`. It calls the tools in the
   order of today: `get_history`, `detect_signals`, `build_strategy`,
   `generate_thesis`, `delivery_plan`, `search_products`, and `compose_response`.
5. Add the import boundary test (section 8.2, rule 4).
6. Point the dashboard and Phase 1 at the public tool functions.

**Done when:** the baseline replay gives the same structured events. Each tool
has its own tests. The boundary test passes.

### Phase 4a: the Situation Model (no change to replies)

This phase follows the first two steps of the build order in the design
(design §15).

1. Create the tables in `scripts/sql/create_situation_model.sql` (section 5.2), except
   `executions`, which exists already.
2. Add the Situation Model reads to `get_history`: the current state, the open
   hypotheses, and the open gaps.
3. Change `detect_signals` for the loop: it reads the full session and the
   current state, and it returns a quote for each fact. The harness saves each
   fact as a record and updates the current state.
4. Write `knowledge/readiness_requirements.py`. Rita approves it (D8).

**Done when:** a replay script sends the scenario set through `get_history` and
`detect_signals`, and the tables fill. Every record has a quote and a source. A
porosity that the guest did not give shows as `unknown`. The live site does not
change.

### Phase 4b: the loop, next to the fixed plan

This phase follows the other steps of the build order in the design (design §15).

1. Add `call_with_tools()` to `app/core/llm.py` for `o3` at low effort.
2. Write `system_prompt.py`, `loop.py`, and `harness.py`.
3. Connect `app/tracking/alerts/chat_alerts.py` to the harness, for both
   engines.
4. Change the product limits: `search_products` for each step, and the writer
   groups up to N products for each step (D3).
5. Write `scripts/catalogue/index_blogs.py` and run it. Then add
   `retrieve_evidence`, `assess_hypotheses`, `identify_information_gaps`, and
   the readiness check.
6. Add the `qualified` mode to `compose_response`, and the cases for Rita in
   `expert_validations`.
7. Check what the onboarding stores in the profile field `location`. If it is a
   city, add the weather to `get_history`, with the map to the humidity and heat
   bands.
8. Add `CONCIERGE_ENGINE` (`fixed` by default). Add an `engine` field on the
   request for internal testers and the dashboard.
9. Write loop tests with a fake model that returns a fixed list of tool calls.
   They test the step limit, the time limit, the fallback, a bad tool call, the
   question limit, product ids that did not come from a search, evidence ids
   that did not come from a tool, a readiness result that blocks advice, and the
   event types.

**Done when:** the loop tests pass. A live run of 3 scenarios ends with a reply.
The live site still uses the fixed plan.

### Phase 5: measure and switch

1. Run `compare_engines.py` on the full scenario set.
2. Send the results to Rita for a blind review.
3. If the loop meets the switch criteria, set `CONCIERGE_ENGINE=react` on Render.
   Keep `fixed_plan.py` as the fallback.

**Done when:** the switch criteria pass, and you approve the switch.

### Phase 6: remove the old surfaces and update the docs

1. The `/api/chat` and `/api/web` routes are already deleted (commit
   `b9598a5`). After D2, delete `/search` and the files that only it uses.
2. Delete `clarification_generator.py` and the gate at `pipeline.py:362-371`.
3. Rewrite the README architecture and the docs in section 9.11.

**Done when:** the route list holds only the routes that stay. The docs describe
the code as it is.

---

## 12. Risks

| Risk | What reduces it |
|---|---|
| The loop is too slow for a chat. | The time limit and the fallback. A third A/B arm with `gpt-4.1` as the loop model, if `o3` fails criterion 4. |
| The same message takes a different path on each run. | Rita's rules stay in code. The A/B test runs each scenario three times. |
| The reply tone gets worse. | The loop fills the same single-call prompt that won the tone tests. The judge and Rita check it. |
| The model invents a product or a source. | The harness accepts only product ids from `search_products` and only evidence ids from tools or the Situation Model. |
| Text in the catalogue or the blog posts tells the model what to do. | Tool results go to the model as data, with a label. The writer already labels catalogue copy (`response_composer.py:572-578`). |
| The blog posts name products, and some posts are old. | The harness accepts product ids only from `search_products`. Each passage keeps its link and its date, so a reviewer can check it. |
| A blog passage disagrees with Rita's rules. | The decision state from `build_strategy` is a fact for the model. The system prompt says that the rules win over the blog posts. |
| `detect_signals` writes a wrong fact into the Situation Model, and the error stays. | Each record keeps the quote from the guest. A correction from the guest makes a new record that supersedes the old one. Rita can reject a record in `expert_validations`. No record is deleted, so each error can be traced. |
| The readiness requirements make the loop ask too many questions. | The question limit (2 in a row) still applies. A gap can use the method `proceed_with_qualification`. The A/B test counts the questions. |
| The new tables grow with every message. | Index the tables on `customer_id` and `status`. `get_history` reads the current state and only the records that relate to the open hypotheses. |
| Memory that lives in one process is lost on a restart: the question count (`thesis_reasoner.py:52`), the stock cache (`stock_check.py:28`), the history cache (`advisor_chat.py:38`). | The history already reloads from `chat_messages`. The open gaps now live in `information_gaps`. Record the question count there too if restarts cause repeat questions. |
| The web chat is deleted, so no chat runs the alerts now. | The website never called the web chat, so guests lose nothing today. Phase 4b connects `chat_alerts.py` to the harness. |
| A file is deleted that the website still calls. | Phase 6 waits for D2. |

---

## 13. Open decisions

| ID | Question | Recommendation |
|---|---|---|
| D1 | Does `detect_signals` run on every turn, as the information processor of the design? | Yes. The design needs one place that writes facts, with quotes, into the Situation Model. It reads the full session and the current state, which fixes the buildup problem. It is a small model call before the loop, not an `o3` step. The loop model can change a signal only with a quote. |
| D2 | Which routes do the website and the app call today? | Partly answered on 3 December 2026: for chat, they call only the advisor chat, so the old chats are deleted. Still open: do they call `/search/products`, `/api/event`, `/api/vitals`, `/api/events`, or `/api/session`? |
| D3 | How many products for each routine step? | Up to 3 for each step, for a maximum of 3 steps. `hidden` stays at 0. |
| D4 | `_chat.txt` holds a real customer chat. Untrack it only, or also rewrite the git history? | It is untracked since 3 December 2026, and `.gitignore` keeps it out. Still open: a history rewrite. It changes every commit hash, so do it only if the repo is shared outside the team. |
| D5 | Do you confirm the switch criteria in section 10? | Confirm them. The `executions` table holds the trace, so no separate trace table is necessary. |
| D6 | Can the two-call writer (`response_composer.py:436-498, 830-891`) go? | Done. It was deleted on 3 December 2026. The result of its test stays in `data/reports/chained_comparison_v2.md`. |
| D7 | Do you rebuild in TypeScript, in a new codebase? | The design assumes Python and Pydantic (design §14), and this plan follows it. A new codebase suits the A/B test, because the old app stays as the control. If you choose TypeScript, record the answers of the Python engine and JTE for many sample inputs. The TypeScript tools must give the same answers before the switch. The tools stay the same. The folder layout and phases 1 to 3 change. |
| D8 | Who writes the readiness requirements for each decision state? | I draft them from the engine rules and the focus-group problems. Rita approves them before phase 4b. |

---

## Appendix A. Where the files moved (3 December 2026)

The refactor followed `CLAUDE.md`. It changed where code lives, not what the
chat does: the route list, the test results, and a replay of focus-group
sessions were the same before and after.

| Old path (the citations above) | New path |
|---|---|
| `app/config.py` | `app/core/config.py` |
| `app/agents/llm_call/provider.py` | `app/core/llm.py` |
| `app/agents/llm_call/llm_call.py` | deleted; callers use `app/core/llm.py` |
| `app/pinecone_config.py` + `app/agents/recommendation/lib/knowledge_base/query_products.py` | `app/core/catalogue.py` |
| `app/services/supabase_service.py` | `app/core/supabase.py` |
| `app/services/db_service.py` | `app/core/database.py` |
| `app/services/resilience.py` | `app/core/resilience.py` |
| `app/services/environmental_factors/*_service.py` | `app/core/environment.py` |
| `app/utils/error_logger.py` | `app/core/error_logger.py` |
| `app/services/decision_state/pipeline.py` | `app/chat/pipeline.py`; the product search moved to `app/chat/tools/search_products/search.py` and `cards.py` |
| `app/services/decision_state/models.py` | `app/chat/models.py` |
| `app/services/decision_state/turn_record.py` | `app/chat/turn_record.py` |
| `advisor_chat.py` `_build_profile`, `_build_environmental_context` | `app/chat/tools/get_history/profile.py` (`build_profile`, `build_environment_context`) |
| `app/services/session_signal/signal_state.py` | `app/chat/tools/get_history/session_memory.py` |
| `app/services/decision_state/decision_state_history.py` | `app/chat/tools/get_history/session_memory.py` |
| `app/services/thesis/thesis_answers.py` | `app/chat/tools/get_history/session_memory.py` |
| `app/services/session_signal/*`, `app/services/session_intent/*` | `app/chat/tools/detect_signals/` |
| `app/services/thesis/thesis_reasoner.py`, `app/services/clarification/clarification_generator.py` | `app/chat/tools/generate_thesis/` |
| `decision_engine.py`, `texture_modifiers.py` | `app/chat/tools/build_strategy/` |
| `jte.py` | `app/chat/tools/delivery_plan/jte.py` |
| `stock_check.py` | `app/chat/tools/search_products/stock_check.py` |
| `response_composer.py` | `app/chat/tools/compose_response/response_composer.py` |
| `app/agents/orchestrator.py` | `app/routine/quiz/generator.py` |
| `app/agents/input/lib/*`, `app/agents/routine/lib/routine_prompt.py`, `app/agents/recommendation/lib/create_recommendations.py`, `app/utils/cost_calculator.py` | `app/routine/quiz/` |
| `app/api/orchestrator.py` | `app/routine/quiz/route.py` (same web address) |
| `OrchestratorInput` in `app/api/models.py` | `app/routine/quiz/models.py` |
| `HairEvent`, `VitalsPayload` in `app/api/models.py` | `app/tracking/hair_events/models.py` |
| `app/services/librarian_service.py` | `app/tracking/hair_events/librarian.py` |
| `app/services/alerts/` | `app/tracking/alerts/` |
| `app/services/plans/`, `app/services/recommendations/` | `app/routine/plans/`, `app/routine/recommendations/` |
| `app/services/tone_rules.py`, `tone_judge.py` | `scripts/review/` |
| `app/services/review_store.py`, `prompt_version.py` | `scripts/review/` |
| `…/knowledge_base/index_product_matrix.py` | `scripts/catalogue/index_product_matrix.py` |
| `app/services/*.sql` | `scripts/sql/` |

The folders in `app/chat/tools/` carry the tool names of section 4.4:
`get_history`, `detect_signals`, `generate_thesis`, `build_strategy`,
`delivery_plan`, `search_products`, and `compose_response`. The product cards
are harness work (section 4.5), so they are in `app/chat/product_cards.py`.
The registry and the tool contracts of section 8.2 come with the loop. For
now, `get_history` also holds the writes for its tables; the plan moves those
writes to the harness.

**The second move (4 December 2026).** The folders now go from broad to
narrow, and the table above shows the paths after this move. The chat,
the routine and the tracking features each became one group in `app/`. Each
route file moved from `app/api/` into its feature as `route.py`, and
`app/api/` is gone. Three sets of small files became one file each:

- `session_signal_service.py` went into `signal_detector.py`, and
  `session_intent_service.py` went into `intent_detector.py`.
- The signal, decision-state and thesis-answer files of `get_history` became
  `session_memory.py`. It no longer imports the signal names: the signal
  detector removes the other keys before it saves the signals.
- `weather.py`, `hard_water.py` and `sweat.py` became `app/core/environment.py`.

`enrichment/`, `sql/` and `dashboard.py` moved into `scripts/`. The scripts
went into folders by job. The web addresses, the route list and the test
results were the same before and after.

**Also done in the first move:**

- Business code no longer imports from `app/api/`.
- One list of signal names (`signals/signal_detector.py`).
- Names that other files use are public: `DETECTION_PROMPT`,
  `FALLBACK_PROMPT`, `STRUCTURAL_PRIORITY_STATES`, `collect_reply`,
  `retry_prompt`, `fetch_candidate_products`, `rerank_products`,
  `build_product_query`, `first_choice_products`, `mentions_scalp`.
- A wrong index size now stops with an error. It no longer deletes the
  product index (`app/core/catalogue.py`).
- Dead code deleted: `llm_call.py`, `save_response.py`, `processRoutine`,
  `finalizeOutput`, `clean_llm_response`, and the November 2025 product index
  files.

**Left for later:**

- `app/core/database.py` (503 lines) holds one class for 8 tables. Split it
  by feature. It still imports `HairEvent` from `app/tracking/hair_events/`.
- `app/chat/tools/compose_response/response_composer.py` (about 520 lines) holds the
  prompt text and the code. The prompt-version tool reads its private names,
  so `thesis_reasoner.py` still imports the private `_DECISION_EXPLANATIONS`.
  The three decision-state dictionaries can move to one file (phase 2, step 4).
- `app/routine/recommendations/recommendation_agent.py` awaits a stream, so every
  adaptive-nudge request fails, and the error is caught. Fixing it changes
  behaviour.
- The 2 failing tests in `tests/test_form_strategy.py`.