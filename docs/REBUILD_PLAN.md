# Concierge rebuild plan, version 3

Written 3 December 2026 on branch `ship-decision-fix`. You approved version 2 on
3 December 2026. It replaced the first plan, which git keeps at commit
`9f7865d`. Git keeps version 2 at commit `ef40687`.

**Version 3 (4 December 2026)** changes the design around one goal: the model
does more of the thinking, with fewer rules around it. Sections 1, 2, 3.4, 4 to
7, and 8.1 changed, and so did parts of sections 9 to 13. Section 4.2 lists what
changed from version 2. You approved version 3 on 4 December 2026.

The plan joins three inputs:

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
- The alerts code of the old web chat is in
  `app/tracking/alerts/chat_alerts.py`, wired into `app/chat/turn/harness.py` (`stream_turn`).
- The routes `/api/event`, `/api/vitals`, `/api/events`, and `/api/session`
  moved to `app/tracking/hair_events/route.py`, with the same web addresses.
- The files at the top level moved into `docs/` and `data/` (the moves in
  section 9.11 and phase 2, step 7, except the SQL files). `README.dev.md` is
  deleted. `_chat.txt` is no longer in git, but older commits still hold it
  (D4).
- `CLAUDE.md` is deleted, so its rules no longer limit this work. (It came back
  on 3 December 2026, in commit `86e18fb`, with new engineering rules that
  apply to this work.) The
  `Dockerfile`, `.dockerignore`, and `.devcontainer/` are deleted too: Render
  builds with pip (`render.yaml:4-6`), and nothing used the other two.
  (Wrong: Render builds `concierge-api` from the `Dockerfile`. The deploy of
  8 December 2026 failed without it. The `Dockerfile` and `.dockerignore` came
  back that day, on Python 3.13, and the image also holds the blog corpus.)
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
  (`app/chat/turn/turn_record.py`, `scripts/sql/create_executions.sql`),
  before phase 4a. The record holds the signals, the earlier states, the
  decision, the delivery plan, the question, every product that the search
  returned, the products shown, the token use, and the timing. It holds no
  message text.
- The code moved into feature folders (`README.md`, "Where things live"). The
  citations in this plan still use the paths at commit `9f7865d`. Appendix A
  maps each old path to its new path, and lists what the move left for later.
- Section 9 still lists the files as they were at commit `9f7865d`.
- Phase 0 is done (4 December 2026). See its progress note in section 11.
- Phase 2 is done (4 December 2026). See its progress note in section 11.
- Version 3 of the design is written and approved (4 December 2026).
- Phase 3 is done (4 December 2026). See its progress note in section 11.

---

## 1. Summary

**The problem.** The focus group of 29 November 2026 found three faults:

1. The concierge jumps to buildup. It does not look at the porosity, the density,
   or what the guest already tried.
2. It ignores "I clarified last week."
3. It shows only one product for each routine step.

Each fault has a cause in the code (section 3.1). The first two faults have the
same root: the concierge treats a guess as a fact, and it forgets what the guest
told it. Also, the rules make the guess about the cause, and the model only
checks it (section 3.4).

**What we build.** A concierge in which the model does the thinking:

- **The Situation Model** remembers the situation of each guest, across chats.
  It keeps apart what the guest said, what the code detected, what the model
  guesses, and what the concierge advised. It never deletes an old record.
- **The model** (`o3` at low effort) reads the situation, guesses the cause,
  decides to ask or to advise, and picks the products. It works in a loop with
  a few tools.
- **Mrs Eve's rules** check the model's guess, and they give the routine for the
  path. Code enforces the limits and writes all data.

A change to one tool can break only that tool.

**How we roll out.** The new loop runs next to the pipeline of today. We compare
both on the focus-group conversations. We switch only when the loop is as good
or better (section 10).

**What waits.** Outcomes, Mrs Eve's confirmations for one guest, expert review
during a chat, image checks, the science and expert knowledge, and the other
tables of the design. Each part that waits keeps its name in the design. Thus a
later build adds to the design and does not change it (section 7,
`docs/ROADMAP.md`).

---

## 2. Decisions

### 2.1 Decisions already made

| Date | Question | Answer |
|---|---|---|
| 1 Dec | Which model runs the loop? | `o3` at low effort. This is the same model and effort as the thesis step today (`app/agents/llm_call/provider.py:78-79`). |
| 1 Dec | What stays as code? | The decision engine and the JTE. The model calls them as tools and treats their results as facts. Changed on 4 December: the engine checks the model's guess (see below). |
| 1 Dec | How do we roll out? | Side by side. We compare the loop and the pipeline of today before we switch. |
| 2 Dec | How are the tools arranged? | Your 7 steps: get history, signal detector, thesis, build strategy, delivery plan (the JTE), product search, and compose response (section 4.4). |
| 3 Dec | What design do the memory and the reasoning follow? | The design, version 0.1. Reduce some parts for now, but not so much that the plan changes. |
| 4 Dec | What is the goal of the rebuild? | The model does more of the thinking. Code keeps the hard limits and Mrs Eve's knowledge, with fewer rules around the model (version 3). |
| 4 Dec | Who guesses the cause? | The model, from the situation model. Mrs Eve's rules check the guess (section 6.3). |
| 4 Dec | What feeds the situation model? | The current signal detector, with four fixes. Its labels are observations, not the final answer. It reads the last 10 messages and the current situation (section 5.6). |
| 4 Dec | How is the memory kept? | One table of records for each guest, with the categories of the design. A guess keeps a list of the records that it rests on (section 5.2). This replaces the 9 tables of version 2. The quiz answers stay as the curl profile. |
| 4 Dec | What waits? | Outcomes and expert-confirmed assessments (`docs/ROADMAP.md`). |

### 2.2 Conflicts to settle before the work starts

- **A real customer chat is in git.** `_chat.txt` (5,653 bytes, added in commit
  `2cf16a1`) is a WhatsApp export with customer names in it. Phase 2 removes it.
  You must decide if the git history must also change (decision D4).
- **The design leaves products out of its first build** (design §3.3, §15). This
  plan keeps the product search, because the focus group asked for more products
  and the shop needs sales. The design says that products can come later without
  a change to its shape (design §15). Thus this plan does not break the design.
- **The design puts the diagnostic rules in a search collection** (design §3.3).
  This plan keeps Mrs Eve's rules as code. You decided this on 1 December, and a
  search can miss a rule or find only part of one. In version 3, the rules check
  the model's guess (section 6.3).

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

- The decision engine (`decision_engine.py`, 416 lines). It holds Mrs Eve's expert
  rules. `tests/test_decision_routing.py` has 59 asserts.
- The JTE (`jte.py`, 148 lines). Only the meaning of the product limits changes.
- The product search rules: the expert first choices (`pipeline.py:173-258`),
  the rerank (`pipeline.py:112-170`), and the stock check (`stock_check.py`).
- The single-call reply writer (`response_composer.py:365-416`, `:894-929`). It
  won your test against the two-call writer: 4.36 against 4.03, and only 41% of
  the facts survived the second call (`data/reports/chained_comparison_v2.md:3-5`).
- The question rules (`thesis_reasoner.py:177-195`): a maximum of 2 questions in
  a row, at least 2 tap options, and a lead-in sentence. The fixed plan keeps
  them. The loop keeps only the limit (section 6.4).
- The tone tools: `tone_rules.py` (the word checks) and `tone_judge.py` (a
  `gpt-5` judge for offline tests, `tone_judge.py:48`). The Simasia tone model
  is deleted.
- The tables `chat_messages`, `signal_events`, `decision_state_events`, and
  `thesis_answers`.

### 3.4 The order is the wrong way round (4 December 2026)

Your order of the steps puts the thesis after the situation: chat → situation
→ thesis → strategy. The code runs it the other way round
(`app/chat/turn/fixed_plan.py`):

1. The signal detector turns the chat into 9 yes/no labels.
2. Mrs Eve's rules turn the labels into a decision state. This decision state is
   the guess about the cause.
3. The thesis step can only test that guess against a fixed list of 4 other
   causes (`RIVAL_PATHS`).

Nothing builds a picture of the guest between these steps, so the thesis step
needs the fixed list. The rules make the guess, and the model only checks it.
Version 3 turns this round: the model makes the guess from the situation, and
the rules check it.

---

## 4. The design

The sections that version 3 rewrote (4 to 7) name the files at their paths of
4 December 2026, mostly without line numbers.

### 4.1 One rule

> The model does the thinking. Code holds the hard limits, checks the model's
> guess against Mrs Eve's rules, and writes the data.

The model reads the situation of the guest, guesses the cause, decides to ask
or to advise, and picks the products. Mrs Eve's rules check the guess. They no
longer make it.

Code makes these limits true, not the prompt:

- The model never writes to the database. The harness writes.
- The model takes products only from `search_products`, and sources only from
  tool results or the situation model.
- A fact about the guest needs a quote that is in the chat, word for word.
- The concierge asks a maximum of 2 questions in a row.
- Code uses a decision state only after Mrs Eve's guards pass it (section 6.3).

### 4.2 What changed from version 2

Version 2 put a model in a loop, but code still decided most things. Version 3
removes the rules that tell the model how to think.

| Version 2 | Version 3 |
|---|---|
| The engine picks the decision state, and the model treats it as a fact. | The model picks the decision state. The guards check it (section 6.3). |
| 9 new tables. | One new table of records, `situation_records` (section 5.2). |
| Readiness requirements and a readiness check in code decide when the model can advise. | The model decides. Mrs Eve's notes say what to know before each path (section 6.2). Code keeps only the question limit. |
| `assess_hypotheses` and `identify_information_gaps`, with a form for each link and each gap. | Deleted. Each guess keeps a list of the records that it rests on. |
| `detect_signals` reads the full session. | It reads the last 10 messages and the current situation (section 5.6). |
| A `qualified` mode that promises a follow-up by a person. | Waits, with expert review (`docs/ROADMAP.md`). The `advise` mode says what is not known. |

These parts stay as in version 2: the loop, the loop model (`o3` at low
effort), the JTE as code, the product search, the reply writer, the fallback to
`fixed_plan.py`, and the A/B test.

### 4.3 One turn

```mermaid
flowchart TD
    A[Guest message] --> B[get_history: chat, curl profile, situation]
    B --> C[detect_signals: labels with quotes, intent]
    C --> D[Harness saves the new observations]
    D --> E{Loop model: o3, low effort}
    E -->|ask| Q[compose_response, ask: one question with tap options]
    E -->|advise, step 1| F[build_strategy with the model's guess, and retrieve_evidence]
    F --> G[Guards, then delivery_plan, run by code]
    G --> E
    E -->|step 2| H[search_products for each routine step]
    H --> E
    E -->|step 3| J[compose_response, advise: reply and product cards]
```

**Before the loop (code):**

1. `get_history` loads the last 10 messages, the curl profile, and the
   situation of the guest (section 5.7).
2. `detect_signals` reads the last 10 messages and the current situation. It
   returns each label with a quote, and the intent of this turn.
3. The harness saves each new observation as a record.

Since 8 December 2026, steps 2 and 3 run while the model reads. The model
reads the situation from before this turn's labels, and no intent. The loop
waits for the detector only before `build_strategy`, so Mrs Eve's guards still
read the labels, and after the reply, so the labels are saved.

**The loop (the model picks).** The model reads the situation and makes its
guesses. Then it asks or advises:

- **To ask,** it calls `compose_response` in `ask` mode. The turn ends after one
  model step.
- **To advise,** it takes 3 model steps on a normal turn:
  1. `build_strategy` with the decision state of its guess, and
     `retrieve_evidence` if it wants the blog posts, at the same time. Code runs
     the guards, then `delivery_plan`.
  2. `search_products` once for each routine step, all at the same time.
  3. `compose_response` in `advise` mode.

If a guard blocks the guess, the model picks again, and the turn takes one more
step.

**After the reply (code):** the harness saves the reply, the guesses, the facts
that the model quoted, and an advice record. It sends product cards for the
products that the reply names, runs the word checks, and runs the alerts.

### 4.4 The tools

The first column is the step in your list.

| Step | Tool | What it does | Comes from | Who calls it | Model or code inside |
|---|---|---|---|---|---|
| 1 | `get_history` | Loads the situation of the guest: the active records, the open guesses, and the past advice. The harness loads the last 10 messages and the curl profile before the turn starts, because it also saves the messages. | `app/chat/situation/read.py`, `get_history/profile.py`, `app/core/environment.py` | Code, before the loop. The model does not see this tool. | Code (database reads) |
| 2 | `detect_signals` | Runs the signal detector and the intent detector at the same time. The signal detector also gets the current situation. It returns each label with a quote, and each label that the guest corrected. | `signal_detector.py`, `intent_detector.py` | Code, on every turn (D1) | Model (`gpt-4.1-mini`) |
| 3 | `generate_thesis` | The thesis step of today. | `thesis_reasoner.py` | `fixed_plan.py` only. In the loop, the model makes the guess itself. | Model (`o3`, low effort) |
| 3 | `retrieve_evidence` | Takes the question to settle and up to 3 guesses. A reader model opens and reads the Emerson blog posts that bear on them, until no other post can add evidence. Returns findings, each with the post's exact words, its id, its link and its date. | New. Data: `data/simasia/emerson_blog_corpus.txt` (`app/chat/knowledge/blog.py`) | The model, when it wants them | Model (`gpt-4.1-mini`, a small loop of its own; no embedding) |
| 4 | `build_strategy` | Takes the decision state of the model's guess. Runs the guards (section 6.3). If they pass, returns the routine rules and the product filters for that state. If not, returns the guard that blocked it. | `decision_engine.py`, `texture_modifiers.py`, `guards.py` (new) | The model | Code |
| 5 | `delivery_plan` | The JTE. Takes the strategy. Returns the mode, the depth, the call to action, the product exposure, the tone, and the question strategy. | `jte.py` | Code, right after `build_strategy` passes. The model gets both results in one observation. | Code |
| 6 | `search_products` | Takes one routine step (for example "cleanse"), the decision state, and a short need. Searches the index, adds the expert first choices, reranks, and checks live stock in Shopify. Returns up to N products, with a reason for each. | `search_products/search.py`, `stock_check.py`, `app/core/catalogue.py`, the per-step search in `app/routine/quiz/create_recommendations.py` | The model, once for each routine step, all at the same time | Code (one embedding call, one Shopify call) |
| 7 | `compose_response` | **Ends the turn.** `advise` takes the handover (section 6.5) and the chosen product ids, fills the single-call prompt, and streams the reply. `ask` takes one question, with 2 to 4 tap options when the answer is one of a few choices, or none for an open question. Both modes also carry the model's guesses and the facts that it quoted. The harness checks and saves them. | `response_composer.py` | The model, last | `advise`: model (`gpt-4.1`, streamed). `ask`: code. |

**"Resync" in your list** is the live Shopify stock check (`stock_check.py`).
It stays inside `search_products`.

**Why code calls some tools.** Each step of the loop is one `o3` call, about 4.5
seconds. Code calls a tool when the tool must run on every turn, or when the tool
has no choice to make. The model calls a tool only when there is a real choice.

**The weather.** The chat does not look up the weather. `user_metadata.location`
holds either a country (`"United Arab Emirates"`) or a city with region/country
(`"Dubai, UAE"`, `"Dubai, Dubai"`, `"Ibadan, Oyo State"`). The hard water check
reads both forms. The weather service (`app/core/environment.py`) looks up a
city only: `city_from_location()` returns no city for a country alone. Phase 1
and the daily alerts still use the weather service. A weather lookup in
`get_history` was built and removed on 6 December 2026 (phase 4b, step 8).
Mrs Eve decides if it comes back, and with which rule.

### 4.5 The harness: what code always does

The model cannot skip these steps.

| Duty | Today |
|---|---|
| Run `get_history` before the loop | `app/chat/route.py` |
| Run `detect_signals` after `get_history`, and save each new observation as a record. A label with the same field and the same quote is saved only once. A correction supersedes the old record. | New (section 5.6) |
| Save the chat messages | `app/chat/route.py` |
| Run the guards, then `delivery_plan`, right after `build_strategy` | `pipeline.py` (`delivery_plan` only) |
| Check the model's decision states in its order, and use the first that the guards pass. When they block all of them, use the engine's own pick for the turn (two model steps with a block each until 9 December 2026) | New (section 6.3) |
| Save the guesses and the facts from `compose_response`. A fact needs a quote that is in the chat, word for word. Each id in the list of a guess must be a record of this guest or a blog post that gave a finding on this turn. | New (section 5) |
| Save an advice record on advice turns: the decision state and the products shown | `app/chat/situation/write.py`, `log_decision_state` (per chat today) |
| Count the questions in a row from `executions`, and refuse a third question | `thesis_reasoner.py` (in memory today) |
| Accept product ids only from `search_products` results, never from blog posts | New |
| Prefer products that were not shown before, from the advice records | `pipeline.py`, `route.py` (in memory today) |
| Send product cards only for products that the reply names | `product_cards.py` |
| Record the engine's own pick in the trace, for the A/B test. The model does not see it. | New (section 6.3) |
| Run the alerts after the signals are known | `app/tracking/alerts/chat_alerts.py` (via `harness.stream_turn`) |
| Run the word checks on the final reply and log the result | `app/core/voice_check.py` (via `harness.stream_turn`; re-exported by `scripts/review/tone_rules.py`) |
| During the A/B test, also write the old tables, so `fixed_plan.py` can take over a turn | New (section 5.5) |
| Fall back to `fixed_plan.py` on a time-out, a model error, or too many steps. A bad tool call goes back to the model as an error, and the step limit stops a model that repeats it. | New |

### 4.6 Limits and speed

The limits are:

- a maximum of 6 model steps,
- a maximum of 45 seconds before the first word of the reply (20 until 5
  December 2026; you raised it so that a turn can read the blog),
- when the guards block every decision state that the model gave: the engine's
  own pick (after two blocks until 9 December 2026),
- on a time-out, a model error, or too many steps: `fixed_plan.py` takes the turn,
- a bad tool call: the model reads the error and tries again, inside the step limit.

**Speed.** One `o3` call at low effort takes about 4.5 seconds. A question turn
takes one step, so it starts after about 6 seconds, with `detect_signals`.
Today the median is 8.0 seconds (the phase 0 baseline). An advice turn takes
three steps, about 13 seconds before the reply starts, plus 1 to 2 seconds for
`detect_signals`. Each extra step adds about 4.5 seconds. A turn that reads the
blog adds the reading, up to 15 seconds, and one more step: about 25 to 35
seconds in all. These numbers are estimates. The A/B test decides if the cost is acceptable. The status events
("Checking your profile…", "Finding products for your wash step…") show
progress while the guest waits.

### 4.7 The stream events

The loop sends the same event types as today. The order changes a little.

| Event | Today | In the loop |
|---|---|---|
| `status` | 4 fixed texts | One text for each tool call |
| `strategy`, `delivery_plan` | After the engine and the JTE | After `build_strategy` passes and `delivery_plan` runs |
| `thesis` | The reasoning of the thesis step | A short form of the model's guesses |
| `clarification` | The thesis question | After `compose_response` in `ask` mode passes the limits |
| `content`, `token_usage` | From the writer | From `compose_response` in `advise` mode |
| `products` | Product cards | No change |
| `error` | `app/chat/route.py` | No change |
| `trace` | (new) | One event for each tool call: the name, the time, and the status. The website ignores unknown types. The A/B script reads them. |

### 4.8 How the design fixes the focus-group problems

1. **The jump to buildup.** The model sees the whole situation: the curl
   profile with each unknown value shown as unknown, the labels with their
   quotes, and what the guest already tried. Buildup is one guess among others.
   Mrs Eve's notes for `reset_first` say what to know before a reset: the
   porosity, the density, and what the guest already tried. So the model asks
   when these are not known. The guard "a reset needs residue" blocks a reset
   that rests on dryness alone. The A/B case `fg_low_porosity_buildup` tests it.
2. **"I clarified last week."** The detector sets `clarified_recently` with
   the quote, and it gets the situation as context. The record is saved for the
   guest with its date, so later chats see it too. The guard "no second
   clarify" blocks a second clarifying reset. The A/B case
   `fg_clarified_last_week` tests it.
3. **One product for each step.** The model calls `search_products` once for
   each routine step. `compose_response` takes up to 3 products for each step
   (decision D3). The two limits in the writer change: the cap of 3 products
   and "one per routine step". The JTE keeps its four exposure levels, but each
   level now sets a number of products for each step, not a total of one.

---

## 5. The Situation Model

### 5.1 What it keeps apart

Each record has one category. The first five come from the design (your table
of 4 December 2026). The sixth holds the past advice, which an outcome needs.

| Category | Meaning | Emerson example | Who writes it | Built now? |
|---|---|---|---|---|
| `user_reported_fact` | Something that the guest says or asserts | "I use shea butter every wash"; "my hair is actually low porosity" | The loop model, with the quote, through the harness (D10) | Yes |
| `observation` | Something that the code detects, extracts, or records | The label `coated_feel`, with the quote "my hair feels waxy"; hard water in the guest's country | `detect_signals` and `get_history`, through the harness | Yes |
| `hypothesis` | An explanation that is not yet established | "Buildup from heavy butters" | The loop model, through the harness | Yes |
| `advice` | What the concierge advised | `reset_first`, with the product ids | The harness, on advice turns | Yes. This category is not in the design. |
| `expert_confirmed_assessment` | An assessment that Mrs Eve reviewed and confirmed | Mrs Eve confirms a cause for one guest | Mrs Eve | Later (`docs/ROADMAP.md`) |
| `outcome` | What happened after the guest followed the advice | "My curls are better since I started the gel" | — | Later (`docs/ROADMAP.md`) |

Code sets the category from who wrote the record, not from a judgement. A guess
from the model and a confirmation from Mrs Eve are never the same record.

**The curl profile** (the quiz answers) is not a record. It stays where it is
today, one for each guest. A correction in the chat is a user-reported fact for
that field. It wins over the quiz value when `get_history` reads the profile.
The code does not change the saved quiz answers.

### 5.2 The table

One new table, `situation_records`, in
`scripts/sql/create_situation_records.sql`. Rows are only added. Code changes
only the `status` of a row.

| Column | Meaning |
|---|---|
| `id` | The id of the record |
| `customer_id` | The Supabase user |
| `session_id` | The chat that the record came from. Empty for the weather or the hard water. |
| `execution_id` | The turn in `executions`. Empty when the record did not come from a turn. |
| `category` | Section 5.1 |
| `field` | The field that the record sets, for example `porosity` or `clarified_recently`. Empty for a guess. |
| `value` | The value of the field, as JSON, for example `true` or `"low"` |
| `content` | The record in words |
| `quote` | The guest's exact words. A user-reported fact and a label from the chat must have one. |
| `source` | `detect_signals`, `get_history`, `loop_model`, or `harness` |
| `based_on` | For a guess: the ids of the records and the blog posts that it rests on |
| `status` | `active` or `superseded` |
| `supersedes_id` | The record that this record replaces |
| `created_at` | The date and time |

The current value of a field is the newest active record for that field. Index
the table on `customer_id` and `status`.

**How the records relate:**

- One guest has many records. Each record belongs to one guest.
- One chat has many records.
- A record replaces a maximum of one older record.
- A guess and the facts behind it are many-to-many. One fact can support two
  guesses, and one guess can rest on many facts. The list in `based_on` holds
  this link, and code checks each id in it. A link table waits until we must
  search the links from both sides.

The Pydantic contracts in `app/chat/models.py` keep the field names of the
design. Thus a later table can take a category out of this table, and the
contracts do not change.

The `executions` table stays as it is: one row for each turn. It is also the
trace, and it gives the count of questions in a row.

### 5.3 How a record changes

- `active`: the record is true now.
- `superseded`: a newer record replaces it. For example, the guest corrects a
  fact. The guesses of each turn also supersede the guesses of the turn before.
  The model states again each guess that stays open.

No record is deleted, so each error can be traced. Two active records can
disagree. The model sees both and judges. `conflicting`, `dormant`, and
`invalidated` wait.

### 5.4 An unknown value stays unknown

Today a hair type that the app does not have becomes "3B", and an unknown
porosity or density becomes "medium" (`get_history/profile.py`). In the
situation that the loop model sees, such a value is `unknown`. Mrs Eve's
routine rules still need a value for each field. So when the model advises with
a value that is not known, code gives the old default to `build_strategy`. The
handover then lists the guess as a limit, and the reply says it. The engine
logic does not change. `fixed_plan.py` keeps the defaults, as today.

### 5.5 During the A/B test

The loop writes the new table. It also writes the old tables (`signal_events`
and `decision_state_events`). If the loop fails and `fixed_plan.py` takes the
turn, the fixed plan still finds the facts of the session.

### 5.6 The signal detector

The current detector (`signal_detector.py`) stays. Its definitions are
carefully tuned, with many "do not flag" lines from the focus group, and they do
not change. Its labels become observations: evidence for the model, not the
final answer. It gets four fixes:

1. **One quote for each label.** Today one quote covers all the labels.
2. **A correction turns a label off.** The detector gets the current labels.
   When the guest corrects one, it returns the label as off, with the quote. A
   new record then supersedes the old one. A label that the messages no longer
   mention stays on. A label that nobody mentions is not a correction.
3. **The detector gets the current situation** with the last 10 messages. So it
   sees the context of earlier chats, the corrections, and the curl profile.
   The plan names the missing profile as one cause of the jump to buildup
   (section 3.1).
4. **The labels are saved for the guest, not for the chat,** with their date.
   The detector reads each message on about 5 turns, so the harness saves a
   label only once. If a record with the same field and the same quote exists,
   the harness skips it.

**The window stays at 10 messages.** The situation model holds the memory, and
the window shows only what is new. A label from message 3 is saved on turn 3,
so it still counts after the message leaves the window. Each message stays in
the window for about 5 turns, so the detector gets 4 more chances if it misses
a fact once.

Both engines use the same prompt. For `fixed_plan.py`, the situation part is
empty, and the fixed plan reads only on or off. `mineral_buildup` is saved for
the loop like the other labels, because a label is now one piece of evidence. In
`fixed_plan.py` it stays in the window, as today.

The detector catches only its 9 labels. The loop model reads the other facts
(products, routine, goals) in the chat itself, and it can save them as
user-reported facts (D10).

### 5.7 What the model sees

`get_history` turns the situation into a short text, grouped by category, with
the date of each record:

- the curl profile, with `unknown` for each value that the guest did not give,
  and the fields that the chat corrected,
- the observations, each with its quote,
- the facts that the guest told us, each with its quote,
- the open guesses, each with the records that it rests on,
- the past advice: the date, the decision state, and the products,
- this turn: the intent and the environment.

Thus the model sees what the guest said, what the code detected, and what is
only a guess.

---

## 6. How the model reasons

### 6.1 Guesses

The model forms its guesses in its own words. Each guess names the cause, tags
one decision state, and lists the ids that it rests on (`based_on`). More than
one guess can stay open. The model does not have to pick one guess until it
advises. Then it acts on one guess, and `build_strategy` checks the decision
state of that guess.

The guesses carry over from turn to turn through the situation model. If the
concierge asks a question to test a guess, the next turn finds the guess, and
the window holds the question and the answer. So the loop needs no pending
question in memory.

A guess becomes a fact only through a new record: the guest's answer, an
observation, and later an outcome or a confirmation from Mrs Eve.

### 6.2 Knowledge

| Source | Where | How the model gets it |
|---|---|---|
| Mrs Eve's notes for each decision state: the writer's notes, the cause, and what to know before the path (`check_before`, new) | `app/chat/knowledge/decision_states.py` | In the system prompt |
| The definitions of the labels | `signal_detector.py` | In the system prompt, so the detector and the model use the same words |
| Mrs Eve's guards | `build_strategy/guards.py` (new) | From `build_strategy`, when a guard blocks a guess |
| Mrs Eve's routine rules for each path | `decision_engine.py` | From `build_strategy`, after the guards pass |
| The Emerson blog posts | `data/simasia/emerson_blog_corpus.txt`, read through `app/chat/knowledge/blog.py` | From `retrieve_evidence` |
| Customer knowledge | The situation model | From `get_history` |
| Scientific and expert knowledge | — | Waits |

**`check_before`.** Each entry in `decision_states.py` gets a new field: what an
expert wants to know before the path. For example, before `reset_first`: what
the guest already tried, the porosity, and the density when the guess is
buildup from heavy products. The field is reference for the model. It is not a
gate in code. Mrs Eve approves the text (D8).

**The blog reader** (changed on 5 December 2026: no index, no embedding).
Semantic matching finds passages with similar words, not passages that answer
the question, so `retrieve_evidence` reads instead.

**The map of the blog** (10 December 2026). Before any chat,
`scripts/catalogue/build_blog_map.py` gives each post to a model once. The
model lists the points that the post teaches, each in one short sentence, with
the numbers of the lines that show it and 1 to 4 topics. The script writes
`data/simasia/emerson_blog_map.json`. The topics are the guest's signals, Mrs
Eve's routine steps, and the traits and conditions of the hair
(`app/chat/knowledge/blog_map.py`). They are the first nodes of a later
knowledge graph: the graph can link the topics, with the points as its
evidence. The trait topics are a draft for Mrs Eve.

During a chat, a reader model (`gpt-6-luna`) gets the question, the guesses,
and the map: each post, with its points. It picks the points that bear on the
question by their ids, and code copies the words of each point's lines from the
post. Most readings take this one step. When the map is not enough, the reader
opens posts. Each line of an open post starts with its number, the reader names
the lines that show a finding, and code copies their words. So the reader
cannot misquote a post. Code keeps a finding only when it names a point of the
map, or lines that the reader read. (Until 10 December 2026, the reader opened
post after post, and before that day it copied each quote itself.) Two limits
stop a reading that does not end: 6 steps and 15 seconds. At a limit, the
reader reports what it found so far. 5 seconds later, the reading ends, with or
without a report.

The map keeps a fingerprint of each post's text. When a post changes, its
points are left out, and a test fails until the map is built again. After you
refresh the blog with `scripts/catalogue/build_emerson_simasia_corpus.py`, run
`build_blog_map.py`: it builds only the new and changed posts, at one model
call for each post. If you move the blog file, also change both scripts.

> **Caution:** the blog posts name products, for example "Kinky-Curly Curling
> Custard". The model must take products only from `search_products`, because
> only that tool checks the stock. The harness enforces this rule (section 4.5).

The system prompt says that Mrs Eve's notes and guards win over the blog posts.

### 6.3 The guards

The guards are Mrs Eve's rules that block a decision state. They check the
model's guess. They do not make a guess. Each guard comes from a rule that the
engine already has (`_resolve_hard_override` in `decision_engine.py`). I draft
the list, and Mrs Eve approves it (D8).

| Guard | What it blocks | The rule in the engine today |
|---|---|---|
| Structure first | A styling or climate path when the situation shows breakage or a sensitive scalp | Breakage and scalp sensitivity come first |
| A reset needs residue | `reset_first` without an observation of buildup, a coated feel, or mineral deposits | Poor moisture retention alone is not proof of buildup |
| No second clarify | A clarifying reset after a recent clarifying or chelating wash. A reset for mineral deposits stays allowed after a clarifying wash, because a clarifying wash does not remove minerals. | `clarified_recently`, `chelated_recently` |
| No second chelate | A chelating reset after the guest chelated recently | `chelated_recently` |
| No repeat reset | `reset_first` when the concierge advised it recently | The delivered states of the session |
| Low porosity is not damage | `repair_first` when its only support is blocked absorption with low porosity, and the guest tried no wash | The low-porosity rule for blocked absorption |

"Recently" lasts a number of days that Mrs Eve sets (D9). Today it lasts for
one chat.

When a guard blocks a guess, `build_strategy` returns the guard in plain words.
The model picks again. If a guard also blocks the second pick, the harness uses
the engine's own pick for the turn.

The guards are named functions in `build_strategy/guards.py`. The engine's own
pick (`build_strategy_payload`) uses the same functions, so each rule exists in
one place. The routing tests (`tests/test_decision_routing.py`) prove that the
engine's picks do not change.

On each loop turn, the harness also records the engine's own pick in the trace.
The A/B test compares it with the model's pick. The model does not see it, so
it cannot copy it.

### 6.4 Asking or advising

The model decides. In `ask` mode, `compose_response` checks only two limits:

- A maximum of 2 questions in a row. Code counts them from `executions`, so a
  restart does not reset the count. After 2 questions, the model must advise,
  and the advice says what is still not known.
- No tap options, or 2 to 4. The model gives tap options when the answer is one
  of a few choices, and none for an open question (5 December 2026).

The brand rules for a question go into the system prompt: use only the
symptoms that the guest said, and use no hedge words and no medical words. They
come from the lead-in rules in `thesis_reasoner.py`. The other checks in
`should_ask` (the rival, the confidence, the lead-in) stay only in the fixed
plan.

### 6.5 The handover

At the end of the loop, the model gives the handover to `compose_response`.
The handover has fixed fields:

- the current view of the situation, in a few sentences,
- the facts about the guest that matter, with their quotes,
- the guess that the advice acts on, and the guesses that stay open,
- the blog references, with their links,
- the limits: the unknown values, and the defaults that code used,
- the decision state after the guards, and the routine rules,
- the delivery plan from the JTE (the design has no part for the JTE, so it goes
  here),
- what the reply must tell the guest, and the routine steps.

The writer must not invent a diagnosis. The single-call prompt
(`response_composer.py`) gets one new slot for the handover.

---

## 7. What we build now, and what waits

| Part | Build now | Build later |
|---|---|---|
| Memory | One table, `situation_records`, and the existing `executions` | More tables of the design, with the same names, when a need shows |
| Record categories | User-reported fact, observation, hypothesis, advice | Outcome, expert-confirmed assessment (`docs/ROADMAP.md`) |
| Record statuses | `active`, `superseded` | `conflicting`, `dormant`, `invalidated` |
| Links from a guess to its facts | A list of ids on the guess | A link table, if we must search the links from both sides |
| Knowledge | Mrs Eve's notes, guards, and routine rules; the Emerson blog posts; the situation model | Scientific and expert knowledge |
| Retrieval | A reader model opens and reads the blog posts | — |
| Ask or advise | The model decides. Code keeps the question limit. | — |
| Expert review | — | A case for Mrs Eve, and a reply that says a person will follow up |
| Image inspection | — | Image analysis |
| Executions | One for each chat turn | One for each concern |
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

Version 3 removes `turn/readiness.py`, `knowledge/question_rules.py`,
`knowledge/readiness_requirements.py`, `tools/assess_hypotheses/`, and
`tools/identify_information_gaps/`. It adds `build_strategy/guards.py`.

```
app/
  main.py                    one FastAPI app (Phase 1 stays a second app)
  chat/
    route.py                 POST /api/advisor/chat/stream; picks the engine
    search_route.py          POST /search/products
    models.py                the Pydantic models and the TurnContext; the situation record comes in phase 4a
    turn/
      fixed_plan.py          the order of today, built from the same tools (was pipeline.py)
      loop.py                the ReAct loop (o3, low effort)
      loop_calls.py          the tools that the loop model can call, and what code does for each
      system_prompt.py       the role, Mrs Eve's knowledge, the tool rules, and the limits
      harness.py             the work that code always does on each turn
      turn_record.py, product_cards.py   moved here, no change
    situation/
      read.py                reads the records and builds the text for the model (tools may import it)
      write.py               writes records (harness only)
    knowledge/
      decision_states.py     one entry per decision state: notes, cause, check_before, search words
    tools/
      registry.py            tool name -> schema, run function, who can call it
      get_history/           chat, curl profile, environment, situation
      detect_signals/        signal_detector.py + intent_detector.py
      generate_thesis/       thesis_reasoner.py (fixed_plan.py only)
      retrieve_evidence/     question + guesses -> a reader reads the blog -> findings
      build_strategy/        decision_engine.py + texture_modifiers.py + guards.py
      delivery_plan/         jte.py
      search_products/       index search, first choices, rerank, stock check
      compose_response/      response_composer.py, with the ask and advise modes
  core/
    config.py                every environment variable in one place
    llm.py                   provider.py + a new call_with_tools()
    database.py              supabase_service.py + db_service.py
    catalogue.py             pinecone_config.py + query_products.py
    environment.py           hard water, sweat, weather helpers
    resilience.py            no change
  routine/                   not part of the chat
    quiz/, plans/, recommendations/
  tracking/                  not part of the chat
    hair_events/, alerts/, user/
scripts/
  replay/                    replays, the scenario set, the baseline, + compare_engines.py (new)
  review/                    the review scripts, tone_rules, tone_judge, prompt_version, review_store
  phase1/  enrichment/
  sql/                       + create_situation_records.sql (new)
tests/
  tools/<tool>/  turn/  loop/ (phase 4b)  the other tests stay at the top
                (a live test has the `live` mark and runs only with --live)
```

**The behaviour manifest (6 December 2026).** Everything that shapes how the
AI behaves, for the chat and the quiz, is in one folder: `app/core/behaviour/`,
with one file for each part: the models and their effort (`ai_models.py`), the
limits, the switches, the voice rules, and every prompt that a model reads
(`prompts/`, one file for each reader). The modules import its names and
fill in its templates. The move changed no text: a record of every prompt and
of sample prompts, filled in before and after the move, is the same, and the
version stamp of the writer's prompt (`scripts/review/prompt_version.py`) did
not change. `tests/test_behaviour.py` keeps the manifest the one source. Mrs
Eve's knowledge, the blog, and the quiz answer tables stay with their own code.
The manifest is in `app/core/` because every part of the app may import from
there, and it imports nothing from the app.

### 8.2 The tool contract

Each tool folder holds a `tool.py`, next to the files that do the work:

- a Pydantic input model and a Pydantic output model. The JSON schema for the
  model comes from the input model.
- one function, `async def run(inp: Input, ctx: TurnContext) -> Output`.
- the tests are in `tests/tools/<name>/`.

Rules:

1. A tool can import `app.core`, `app.chat.models`, `app.chat.knowledge`,
   and `app.chat.situation.read`. **A tool must not import another tool.**
2. A tool does not write to the database. It returns data. The harness writes.
   The Situation Model writes are in `app/chat/situation/write.py`, which tools
   cannot import.
3. A tool does not raise an error to the loop. It returns an `error` field. The
   loop shows the error to the model as an observation.
4. A test in `tests/tools/test_tool_boundaries.py` reads the imports of each tool and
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
| `render.yaml:7-22` | FIX | Add `CONCIERGE_ENGINE`, `LOOP_MODEL`, `LOOP_EFFORT`. The code defaults are `fixed`, `o3` and `low`. |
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
| `advisor_chat.py:33-173` | FIX | Becomes `app/api/advisor.py`. The route stays thin. It picks the engine (`fixed` or `loop`) and streams. |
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
| `pipeline.py:173-258` expert first choices | TOOL | `search_products`. The product ids at `:191-195` stay in code (they need review when Mrs Eve changes them). |
| `pipeline.py:261-302` fetch | TOOL | `search_products.run`. The total limit of 5 (`:302`) becomes a limit for each step. |
| `pipeline.py:305-336` name match and product card | HARNESS | Product cards. |
| `pipeline.py:339-461` `run_concierge_pipeline` | FIX | Becomes `fixed_plan.py`: the same order, built from the tools. It calls the seven tools of your list in today's order. It is the control arm of the A/B test and the fallback of the loop. |
| `decision_engine.py:1-416` | TOOL + FIX | `build_strategy`. `_STRUCTURAL_PRIORITY_STATES` (`:16`) becomes public for the dashboard. The blocking rules become named guards in `guards.py`, which the engine's own pick also uses. The routing tests prove that the picks do not change. In the loop, the tool takes the model's guess (section 6.3). |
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
| `models.py:1-182` | KEEP | Keeps its name, `app/chat/models.py`, like the models of every other feature. Check two fields that look unused: `SessionSignal.decision_state` (`:39`) and `EnvironmentalContext.environmental_intent` (`:49`, used only by the dead `router.py`). |
| `decision_state_history.py:1-68` | TOOL + HARNESS | The read (`:67`) moves to `get_history`. The write stays in the harness and runs after advice. For the loop, the past advice is an `advice` record for the guest (section 5.1). |
| `router.py:1-41` | DELETE | No file imports it. |
| `decision_state_resolver.py:1-9` | DELETE | Only `router.py` imports it. |
| `response_handlers.py:1-76` | DELETE | Only `router.py` imports it. |

### 9.4 Signals, intent, questions

| Element | Label | What happens |
|---|---|---|
| `session_signal/signal_detector.py:6-15` `SIGNAL_NAMES` | KEEP | The one source of the list. |
| `signal_detector.py:22-101` prompts | TOOL | `detect_signals`. The signal definitions also go into the loop system prompt, so both readers use the same words. Make `_DETECTION_PROMPT` public, because `plans/generator.py:88` and `scripts/enrichment/detect.py` import it. |
| `signal_detector.py:103-151` detection | TOOL | `detect_signals`. Code calls it on every turn, in both engines (D1). |
| `session_signal/session_signal_service.py:8-36` | HARNESS + DELETE | The window of 10 messages (`:15`) stays for both engines. The loop also gives the current situation to `detect_signals` (section 5.6). The merge with earlier signals (`:28-35`) moves to the harness. The file is then empty. Delete it. |
| `session_signal/signal_state.py:9-18` | FIX | Delete the second copy of `SIGNAL_NAMES`. Import it. |
| `signal_state.py:21-82` | TOOL + HARNESS | The read (`:44`) moves to `get_history`. The write (`:48`) stays in the harness. For the loop, the harness also writes each fact to `situation_records` (section 5). |
| `signal_state.py:85` `get_session_snapshot` | DELETE | No callers. |
| `session_intent/intent_detector.py:5-77` | TOOL | Part of `detect_signals`. It runs at the same time as the signal detector, as today (`pipeline.py:353-356`). |
| `session_intent/session_intent_service.py:7-19` | TOOL | Part of `detect_signals`. The window of 10 messages (`:9-11`) becomes a choice of the caller. |
| `clarification/clarification_generator.py:1-59` | DELETE | Runs only when `THESIS_CLARIFY=0` (`pipeline.py:364`). Delete it when `fixed_plan.py` drops that gate. |
| `thesis/thesis_reasoner.py:29-53` paths and limits | FIX | `THESIS_PATHS` moves to `knowledge/decision_states.py`. `MAX_QUESTIONS` stays. |
| `thesis_reasoner.py:55-175` prompt | TOOL | `generate_thesis`, which only `fixed_plan.py` calls. The loop model does this reasoning itself. The rules about lead-ins also go into the loop system prompt. |
| `thesis_reasoner.py:177-202` `should_ask`, `question_text` | KEEP | They stay in `thesis_reasoner.py` for the fixed plan. In the loop, code checks only the question limit and the number of tap options (section 6.4). |
| `thesis_reasoner.py:205-236` `run_thesis_step` | TOOL | `generate_thesis.run`. |
| `thesis/thesis_answers.py:18-65` | TOOL + HARNESS | The read of the pending question (`:33`) moves to `get_history`. The save to `thesis_answers` stays in the harness. The loop needs no pending question: the model finds its open guess in the situation, and the question in the window (section 6.1). |

### 9.5 Tone and review

| Element | Label | What happens |
|---|---|---|
| `tone_rules.py:1-171` | HARNESS + KEEP | The harness runs `check()` (`:137`) on each final reply and logs the result. |
| `tone_guard.py:1-314` + `app/simasia_emerson_head.joblib` + `simasia.toml` | KEEP | Move to `services/tone/`. Make `_artifact_path`, `_embedding_key`, and `_read_config` public, because two scripts import them. |
| `tone_judge.py:1-216` | KEEP | The A/B judge. |
| `tone_registers.py:1-242` | KEEP | Used by `tone_guard` guidance and `scripts/build_off_brand_corpus.py`. |
| `prompt_version.py:1-142` | FIX | `collect()` (`:44`) must also read the loop system prompt, so a prompt version covers the new text. |
| `review_store.py:1-179` | KEEP | Mrs Eve's review loop for reply tone. It writes files in `data/reviews/` (`:35`), and Render does not keep these files. Expert review from the chat waits (`docs/ROADMAP.md`). |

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
| `scripts/dashboard.py:1-1162` | DELETE | Deleted on 7 December 2026. It ran only the parts of the fixed plan, by hand, and it could not run the loop. `compare_engines.py` and `live_loop.py` test both engines. |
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
| `scripts/sql/*.sql` | KEEP | Add `scripts/sql/create_situation_records.sql` (section 5.2). The `executions` table (`create_executions.sql`) also holds the trace (D5). |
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
| Decision state | Agreement with the expected state in the fixtures. For the loop, also agreement with the engine's own pick, from the trace. |
| Consistency | How often a scenario gets the same decision state on all 3 runs. The model now picks the state, so this can drop. |
| Guards | How often a guard blocks the model's guess, and which guard |
| Products | The number of products for each routine step, and how many are in stock |
| Questions | Questions asked, and questions in a row |
| Before a reset | How often the loop knows or asks the porosity and what the guest already tried before it advises a reset |
| Latency | The time to the first `content` event, and the total time |
| Cost | Tokens from the `token_usage` events and the trace |

**Proposed switch criteria** (decision D5 confirms the numbers):

1. The loop scores the same as the fixed plan, or higher, on reply quality.
2. The loop gives no wrong decision state on the expert fixtures in
   `test_decision_routing.py` and `routing_cases.py`.
3. The loop fixes the three focus-group problems on their own transcripts.
4. The loop starts the reply no more than 8 seconds later than the fixed plan,
   at the median.
5. Mrs Eve prefers the loop in a blind review, or rates it the same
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

**Progress (4 December 2026):** phase 2 is done. Steps 1, 2, 3, 5, 6, 7 and 8
were done on 3 December 2026 (Appendix A).

- Step 4: `app/chat/knowledge/decision_states.py` holds one entry for each
  decision state: the writer's notes, the cause for the thesis question, and
  the search words. The reply writer, the thesis step and the product search
  read it. `thesis_reasoner.py` no longer imports a private name of the
  composer.
- `/search/products` stays (D2). It called the catalogue without `await`, so
  every call failed with error 500. It now works, and
  `tests/test_search_route.py` checks it.
- The check without model calls: before and after the move, the writer's
  prompt for each decision state, the thesis prompt, the search words, the
  question rules and the prompt version id (`48c6dfc2a097`) are the same, letter
  for letter. The engine did not change, so the decision states and the product
  ids cannot change. The replay of the "done when" line costs model calls, so
  it runs only if you ask for it.

### Phase 3: tools behind a registry (no change to behaviour)

1. Create `app/core/` and `app/chat/` as in section 8.1.
2. Move each module into its tool folder, with its schema and its tests.
3. Rewrite `run_concierge_pipeline` as `fixed_plan.py`. It calls the tools in the
   order of today: `get_history`, `detect_signals`, `build_strategy`,
   `generate_thesis`, `delivery_plan`, `search_products`, and `compose_response`.
4. Add the import boundary test (section 8.2, rule 4).
5. Point the dashboard and Phase 1 at the public tool functions.

**Done when:** the baseline replay gives the same structured events. Each tool
has its own tests. The boundary test passes.

**Progress (4 December 2026):** phase 3 is done, with no model calls.

- Each tool folder has a `tool.py` with the tool's own `Input` and `Output`
  models and `async def run(inp, ctx)`. `compose_response` streams, so its
  `run` yields one `Output` for each piece of the reply.
  `app/chat/tools/registry.py` lists the seven tools. `TurnContext` (in
  `app/chat/models.py`) holds the facts of the turn that every tool reads.
- Data that passes from one tool to the next uses the shared models in
  `app/chat/models.py`, because a tool never imports another tool:
  `SessionSignal`, `SessionIntent`, `StrategyPayload`, `JTEDeliveryPlan`, and
  the new `Product`. No tool passes a loose dict. The thesis model's answer has
  its own model, `ThesisReasoning`. An answer with the wrong shape now counts
  as a failed call, so the concierge gives advice without a question. Before,
  a wrong shape could give a broken question.
- `app/chat/pipeline.py` became `app/chat/turn/fixed_plan.py`. The new
  `app/chat/turn/harness.py` does every save: the chat messages, the signals,
  the decision states, the thesis questions and answers. The route is now
  thin. `turn_record.py` and `product_cards.py` moved into `app/chat/turn/`.
- The session memory moved out of `get_history`: `app/chat/situation/read.py`
  holds the reads and `write.py` the writes. Phase 4a adds the situation
  records to the same two files.
- Two imports between tools are gone. `SIGNAL_NAMES` moved to
  `app/chat/models.py`, so the product search no longer imports the signal
  detector. The signal detector no longer reads or saves the memory. The
  harness does, in `remember_signals()`, and `process_session_signals()` is
  now in the harness for the dashboard and the demo scripts.
- `app/tracking/alerts/chat_alerts.py` now takes the signal snapshot from its
  caller. Before, it detected the signals a second time. Nothing calls it yet.
- `models.py` keeps its name. Section 8.1 called it `contracts.py`, but every
  other feature has a `models.py`.
- The check without model calls: before the move,
  `tests/turn/test_fixed_plan.py` recorded six chats through the old pipeline,
  with fake models, a fake database and a fake search. The recording
  (`tests/turn/fixed_plan_golden.json`) holds every event, the turn record,
  every database write, every search, and a fingerprint of every prompt. The
  fixed plan matches it exactly. The test also failed, as it must, when a step
  was broken on purpose. The route list is the same (32 routes).
- The tests of each tool are in `tests/tools/<tool>/`, and
  `tests/tools/test_tool_boundaries.py` checks the rules of section 8.2,
  including that each tool defines its own `Input` and `Output`. 193 offline
  tests pass.
- Found during the move, and fixed in its own commit: the first message of
  every new chat, and the first message after a restart, reached the models
  twice. The replays of phase 0 build their messages another way, so the
  baseline does not show this. `tests/turn/test_harness.py` checks it.
- Left for later: the dashboard still reads the composer's private
  instruction tables. Their names stay private, because the prompt version
  reads the private names, and a new name would change the version id. (The
  dashboard was deleted on 7 December 2026. Only the prompt version reads the
  names now.)

### Phase 4a: the Situation Model (no change to replies)

1. Write `scripts/sql/create_situation_records.sql` (section 5.2). You run it
   on Supabase, or you tell me to run it.
2. Write `app/chat/situation/read.py` and `write.py`. `get_history` reads the
   situation and builds the text for the model (section 5.7). For the loop, an
   unknown value stays `unknown`.
3. Make the four fixes to the signal detector (section 5.6). `fixed_plan.py`
   reads only on or off.
4. The harness of the fixed plan writes the observations and the advice records
   in the background, so the loop starts with real history.
5. Write the guards in `build_strategy/guards.py`, and let the engine's own pick
   use them (section 6.3). Draft the `check_before` notes (section 6.2). Mrs
   Eve approves both (D8).

**Done when:** all offline tests pass, and the routing tests did not change. A
replay script sends the scenario set through `get_history` and
`detect_signals`, and the table fills. Every label has its own quote and a
source. A porosity that the guest did not give shows as `unknown`. The detector
check on `tests/qa_scenarios.py` gives the same labels as before. This check
costs model calls, so it runs only when you say so. The replies on the live
site do not change.

**Progress (4 December 2026):** phase 4a is built, and the table exists. One
step waits for you.

- `scripts/sql/create_situation_records.sql` holds the table of section 5.2.
  It was applied to Supabase on 4 December 2026. Row level security is on, and
  a check showed that the publishable key cannot read or add rows. The database
  refuses a label without the guest's words. Only the secret key
  (`SUPABASE_SECRET_KEY`, through `get_secret_supabase()` in
  `app/core/supabase.py`) can read or write the table (D11).
- `app/chat/situation/read.py` reads the active records of a guest, and
  `describe_situation()` builds the text of section 5.7: the curl profile, with
  "unknown" for each value that the guest never gave, then the records in their
  groups. `write.py` adds records, and supersedes old records without a delete.
- The signal detector asks for the guest's words behind each label, one quote
  for each label. A quote is not a condition for a label, so the labels of the
  fixed plan can stay the same. `DETECTION_PROMPT` itself did not change, so
  Phase 1 and the enrichment scripts are not affected. When the caller gives it
  the situation text, the detector also reports corrections. The fixed plan
  does not give it the text.
- The harness saves each label as an observation, but only when its quote is
  in the guest's own messages, word for word. The same words are saved once. A
  correction supersedes the earlier record. On each advice turn, the harness
  saves an advice record with the products that the reply named. Each record
  points to its turn, because the turn record now sets its own id.
- The guards are in `build_strategy/guards.py`, and the engine's own pick uses
  them. The old and the new engine gave the same pick in all 12,288
  combinations of signals, porosity, elasticity, humidity and earlier advice.
- Each decision state has a draft `check_before` note. Mrs Eve approves the
  notes and the guards (D8).
- The safety-net test was recorded again, on purpose. Against the old
  recording, the events, the turn records, the old saves and the searches are
  the same in all six chats. Only the detector prompts changed, and the new
  saves are the situation records. 221 offline tests pass.
- Waits for you: run `scripts/replay/check_situation.py`, which costs about 70 to 105
  `gpt-4.1-mini` calls. It checks that the labels match the phase 0 baseline,
  and it fills the records in memory.

### Phase 4b: the loop, next to the fixed plan

1. Add `call_with_tools()` to `app/core/llm.py` for `o3` at low effort.
2. Write `system_prompt.py`, `loop.py`, and `harness.py`.
3. Give `build_strategy` its loop mode: the model's decision state, then the
   guards, then the routine rules (section 6.3).
4. Give `compose_response` its `ask` mode, and the handover slot in the
   `advise` mode. Both modes carry the guesses and the quoted facts for the
   harness (D10).
5. Connect `app/tracking/alerts/chat_alerts.py` to the harness, for both
   engines.
6. Change the product limits: `search_products` for each step, and the writer
   groups up to N products for each step (D3).
7. Add `retrieve_evidence`: a reader model reads the blog posts (section 6.2).
8. Check what the onboarding stores in the profile field `location`. If it is a
   city, add the weather to `get_history`, with the map to the humidity and heat
   bands.
9. Add `CONCIERGE_ENGINE` (`fixed` by default). Add an `engine` field on the
   request for internal testers.
10. Write loop tests with a fake model that returns a fixed list of tool calls.
    They test the step limit, the time limit, the fallback, a bad tool call,
    the question limit, a product id that did not come from a search, an id in
    a guess that is not a record of the guest or a post of this turn, a fact
    whose quote is not in the chat, a guard that blocks twice, and the event
    types.

**Done when:** the loop tests pass. A live run of 3 scenarios ends with a reply.
This run costs model calls, so it runs only when you say so. The live site
still uses the fixed plan.

**Progress (5 December 2026):** the first part of phase 4b is built: steps 1,
2, 3, 4, 7, 9 and 10. Steps 5, 6 and 8 come next. No model calls were made.

- `app/core/llm.py` has `call_with_tools()`: `o3` at low effort, set by
  `LOOP_MODEL` and `LOOP_EFFORT`. Every step must call a tool.
- `app/chat/turn/loop.py` runs the turn. Before the loop, code runs
  `get_history`, then `detect_signals` with the situation text. It waits for
  the saves of the new labels, so the model sees them as records, and a guess
  can rest on them. It writes the old tables too (section 5.5), and records the
  engine's own pick in the turn record. The model never sees that pick.
  (Changed on 8 December 2026: the detector now runs while the model reads.
  See the progress note of that day in phase 5.)
- `app/chat/turn/loop_calls.py` holds the four tools that the model can call:
  `retrieve_evidence`, `build_strategy`, `search_products` and
  `compose_response`. The model gives
  only its choice, for example the decision state. Code fills the rest from the
  turn. A call that does not fit goes back to the model as an error.
- `app/chat/turn/system_prompt.py` holds what the model reads: its job, Mrs
  Eve's notes for each decision state (with `check_before`), the label
  definitions of the detector (the same text), and the limits. Each record in
  the situation has a label, for example `[R3]`. The model names labels in its
  guesses, and the harness turns them into ids.
- Every guess carries the closest of Mrs Eve's 8 decision states. Code refuses
  any other name. The model investigates until one path is clearly the
  closest: it asks the guest, or it checks the blog. You confirmed this on 5
  December 2026. The question limit stays at 2 in a row: you decided this on
  5 December 2026.
- Step 7, without embeddings (you decided this on 5 December 2026):
  `retrieve_evidence` runs a reader loop (`retrieve_evidence/reader.py`) over
  the blog library (`app/chat/knowledge/blog.py`). It reads the posts that
  bear on the question until no other post can add evidence, and returns
  findings that quote the posts word for word. A guess can rest on a post that
  gave a finding on the same turn. The handover lists the blog references for
  the writer. The quote check is shared with the harness (`app/core/text.py`).
  Since 10 December 2026, the reader gives line numbers and code copies the
  quotes, so the reader needs no quote check. The blog copy was refreshed on 5 December 2026: 63 posts, 8 of them new
  since July. To refresh it again, run
  `scripts/catalogue/build_emerson_simasia_corpus.py` (no model calls).
- `build_strategy` has its loop mode: the model's decision state, then the
  guards, then the routine rules (`strategy_for_state()` in
  `decision_engine.py`, which the engine's own pick also uses). After two
  blocks, the turn uses the engine's own pick.
- `compose_response` has its `ask` mode (code, one question, with 2 to 4 tap
  options or none for an open question) and the handover slot in the writer's
  prompt. The fixed plan's
  prompt did not change: the safety-net recording is the same.
- The harness saves the guesses (they replace the guesses of the turn before),
  the facts that the model quoted (only with the guest's words), and the
  advice. A profile value from the chat (texture, porosity, density) wins over
  the quiz answer from the next turn on.
- "Recently" across chats: a clarifying or chelating wash, and advice to
  reset, count for 14 days (D9, `RECENT_DAYS` in `guards.py`). A symptom from
  an earlier chat does not trigger a guard.
- The question count comes from the turn records, read with the secret key
  (D11), so a restart does not reset it.
- `CONCIERGE_ENGINE` picks the engine, `fixed` by default. A request can ask
  for `"engine": "loop"`. Anyone who calls the route can use this field, and a
  loop turn costs more, so remove the field or protect it before the loop is
  public.
- A tool call that does not fit goes back to the model as an error, not to the
  fixed plan (section 4.6). The step limit stops a model that repeats it.
- Step 6, built on 6 December 2026: the loop searches one routine step at a
  time. `app/chat/knowledge/routine_steps.py` maps each step of Mrs Eve's
  rules to its catalogue categories. A step search looks only in those
  categories, puts Mrs Eve's first choices for the step first, keeps the
  hard-water rule for the wash step (only the chelating product), shows one
  size of each product, prefers products the guest has not seen, and checks
  the stock. It returns up to 3 products (D3, `CHAT_PRODUCTS_PER_STEP`). The
  model searches each step that needs a product, and the searches of one model
  step run at the same time. Code refuses a step that the routine rules leave
  out. The writer gets the chosen products grouped by step: up to 3 for each
  step, for up to 3 steps, in the order of the routine. With grouped products,
  the writer's "selective" text allows a choice for each step. The fixed plan
  keeps its one search and its total of 3 products, and its safety-net
  recording did not change. The version stamp of the writer's prompt changed,
  because it now covers the new text. Phase 1 (`app/routine/plans/generator.py`)
  was switched to the same shared step map, closing its gaps for "Detox",
  "Scalp Treatment", and "chelate". In a follow-up after the second live run,
  `search_products` was batched so the model passes up to 3 steps in one call
  (run concurrently in code), the prompts were updated to keep 2 to 3 choices
  per step, and `product_cards.py` normalises Unicode accents and trademark
  marks.
- Step 5, built on 6 December 2026: `harness.stream_turn` connects
  `app/tracking/alerts/chat_alerts.py` for both engines (`fixed` and `loop`),
  streaming any new `alert` events after the reply and recording them on the
  turn record without ever blocking or failing the reply. The chat alerts do
  not look up the weather, so no weather alert comes from a chat turn. The turn
  record saves even when the guest leaves while the alerts run.
- Step 8, built and removed on 6 December 2026: `user_metadata.location` in
  Supabase holds either a country (`"United Arab Emirates"`) or a city with
  region/country (`"Dubai, UAE"`, `"Dubai, Dubai"`, `"Ibadan, Oyo State"`).
  Two parts stay: `get_water_hardness()` reads `"City, Country"` strings (so
  `"Dubai, UAE"` is hard water, not unknown), and the weather service looks up
  a city only (`city_from_location()`). The weather lookup in `get_history`
  was removed the same day, for three reasons:
  - The rule called humidity "high" at a 24-hour peak of 70% or more. That is
    true on most days in Dubai, so most guests got climate advice first.
  - It changed the advice of the fixed plan (the live site) before phase 5.
  - The quiz answer about humidity (`humidity_response`) already gives the
    engine the guest's own experience.
  Mrs Eve decides if the weather comes back, and with which rule.
- Product cards, 6 December 2026: a reply that leaves out the size of a
  product, for example "(4 oz)", still gets the card of that product.
- Word checks on the final reply (section 4.5), built on 6 December 2026:
  moved the deterministic word-list check logic into `app/core/voice_check.py`
  (re-exported by `scripts/review/tone_rules.py` so `app/` never imports from
  `scripts/`), and wired `harness.stream_turn` to run `voice_check.check()` on
  every reply and clarification question for both engines, logging `clean` and
  matched violations onto the `executions` turn record.
- The new loop tests use a fake model. A test broke the loop on purpose in six
  places, and the tests caught each break. 288 offline tests pass.

**The live run (5 December 2026).** `scripts/replay/live_loop.py` ran the loop
on the three focus-group cases, two turns each, with the real models and no
Supabase writes. `LLM_LOG_FILE` logged every model call, and the script wrote a
transcript to `data/loop_runs/` (not in git). It cost about 15 US cents.

- All 6 turns ended with a reply. OpenAI accepted the tool format. The fixed
  plan never took a turn.
- A question turn took 5.5 to 8 seconds. An advice turn took 12 to 31 seconds.
  One `o3` step took 0.9 to 4.8 seconds. The slowest turn waited 17 seconds for
  its first product search: the first search of a process connects to Pinecone.
- The low-porosity case: the model asked about clarifying, then about hard
  water, before it advised anything. It kept only the buildup guess open, and
  not the low porosity in the profile.
- The clarified-last-week case: the model asked which wash it was, then advised
  a chelating wash for Dubai tap water (Come Clean), not a second clarifying
  wash.
- The routine case: the model advised a balanced routine, where the engine's
  own pick was `reinforce_current_routine`, which does not fit a guest who has
  no routine. It still named one product for each step (step 6 fixes this).
- The model saved facts with words from the profile, not from the guest. The
  harness dropped them, as it should.
- The model never used `retrieve_evidence`. The questions and the replies used
  dashes, which Emerson's voice does not use.

Still to come in phase 4b:

1. Mrs Eve's review of the guards and the `check_before` notes (D8).

### Phase 5: measure and switch

1. Run `compare_engines.py` on the full scenario set.
2. Send the results to Mrs Eve for a blind review.
3. If the loop meets the switch criteria, set `CONCIERGE_ENGINE=loop` on Render.
   Keep `fixed_plan.py` as the fallback.

**Done when:** the switch criteria pass, and you approve the switch.

Progress:

- `scripts/replay/compare_engines.py`, built on 6 December 2026 (offline, with
  fake engines in `tests/replay/test_compare_engines.py`; no live run yet).
  It runs each scenario through both engines, 3 times by default, with the
  engines taking turns. Each run is a new chat with its own memory. A
  focus-group case is a chat of two turns (its `follow_up` message is the
  second turn). It writes `data/comparisons/<time>/report.md`: the five switch
  criteria, the measures of the table above, the guard blocks, the model calls,
  and the focus-group replies to read. `--judge` adds the tone judge (paid).
  `--dry-run` lists the chats and calls no model.
- To support it, the loop's turn record now gives the decision state (as the
  fixed plan's does), a guard block gives the guard's reason, and
  `turn_runner.run_turn` takes the engine.
- Not in it yet: the real focus-group chats from Supabase
  (`replay_sessions.py` replays them through the fixed plan only), and the blind
  review page. `build_blind_review.py` shows one "What we decided" line for each
  question, but the two engines can decide differently, so the page needs a
  change first.
- The case `fg_clarified_last_week` counts `reset_first` as wrong. If Mrs Eve
  says that a chelating wash is right for Dubai tap water, that case must change.
- 8 December 2026: you took the loop live before steps 1 to 3, for the January
  pop-up (D13). `CONCIERGE_ENGINE` is `loop` by default, and `fixed` on Render
  goes back. With it came the website's profile builder, which replaced four
  intake chips the same day:
  - The builder saves the curl profile in `user_metadata`. Eight columns came
    for it (`scripts/sql/add_profile_builder_to_user_metadata.sql`).
  - `build_profile` reads the builder's labels. The curl patterns give 2B,
    3A, 3C and 4B (`CURL_PATTERN_CODES`). "Mixed Porosity" stays "mixed",
    and the rules treat it as medium. You chose these without Mrs Eve. A
    water filter (`has_filtration`) means no hard water.
  - The request takes an optional `intake` (`app/chat/turn/intake.py`): the
    main concern and the products in use. The harness saves them as facts
    (source `harness`) before the engine runs. They never change the curl
    profile, so an "Edit profile" in `user_metadata` always wins.
  - The first reply after the builder must ask one question (code refuses an
    advice). The chat then asks at most `INTAKE_MAX_QUESTIONS` (1) in a row.
  - The app connects to Pinecone at startup (`catalogue.warm_up`), so the first
    guest does not wait 17 seconds.
  - A guest wrote that they want hair like a footballer's, and the reply asked
    about an old symptom. The loop prompt now lists what a guest can come
    with: a problem, a goal, a product request, a first routine, a habit that
    cannot change, feedback on past advice, a question about one product, and
    a greeting. A medical worry waits for Mrs Eve's rule.
  - Guests waited 8 to 15 seconds for a question. The new time marks
    (`prepare_step` in `executions`) showed the detector at about 6 seconds,
    before the model could start. The detector now runs while the model
    reads. The cost: the model does not see this turn's labels or intent, so
    a guess of this turn cannot rest on this turn's labels. The next turn
    sees them.
  - 9 December 2026: the first reply after the builder was only a question,
    and it felt abrupt. Each question now has its own `lead_in` field, the
    same name as in the fixed plan. On the first reply, the lead-in says back
    two or three profile answers ("Your profile says..."). On later turns, it
    names what the guest said. Code refuses a question without a lead-in.
  - 9 December 2026: no intake fact was ever saved. The database refuses a
    guest fact without a quote, and the intake facts had none. So the rule
    "ask first after the builder" never ran live. Each intake fact now keeps
    the guest's answer as its quote.
  - 9 December 2026: guests told Mrs Eve that the replies are too long. A
    live reset reply had 453 words. The writer's "long" length now has a hard
    limit of 180 words, and the products of each step go in one sentence.
  - 9 December 2026: Mrs Eve asked for a check of the curl profile before
    the concierge looks at the concern. After the builder, the harness sends
    a summary of the profile (the `summarize_profile` tool, a fast model with
    a template when it fails) and asks "Is this a current summary of your
    curls?". The check turn has the status `profile_summary`, so it is not a
    question in a row. The loop then asks its one question on its first turn
    of the chat.
  - 9 December 2026: a tap on "How do I apply & layer these?" gave a new
    set of products. Two loop tools came in. `follow_up_routine` loads Mrs
    Eve's rules for advice already given, and keeps its products.
    `update_curl_profile` checks a change to the curl profile against the
    builder's options and the guest's words. The harness saves the change in
    `user_metadata` and as a guest fact. Mrs Eve's routine rules moved to
    `app/chat/knowledge/strategy_rules.py`, so both tools use one copy.
  - 9 December 2026: the website showed each inner step ("Finding relevant
    products..."). Mrs Eve wants only "Thinking about your curls". The loop
    and the fixed plan now send one status at the start of the turn.
  - 9 December 2026: Mrs Eve asked that products come only when the guest
    wants them. Products that nobody asked for make the concierge look like a
    sales tool. Before the first routine of a chat, the loop model now offers
    the routine choice (compose_response, mode `offer_choice`): "Routine with
    products" or "Routine steps only". The code adds her question and the two
    taps. A product search needs the guest's own words that ask for products,
    and the code checks that they are in the guest's messages of this chat. A
    reply without products tells the writer to name none. The count of
    questions in a row skips the routine choice and the profile check. The
    choice is asked again in each new chat, because a new problem can need
    products. The fixed plan, which takes a turn only when the loop fails,
    still shows products.
  - 9 December 2026: OpenAI shuts down `o3` in the API on 11 December 2026.
    The loop and the thesis step moved to `gpt-6-luna` with no reasoning
    (`none`). In a test of 4 real loop steps and 2 thesis prompts, it picked
    the same decision state as `o3` every time, at 1.1 to 2.6 seconds a step
    (`o3`: 1.5 to 5.9). The numbers are in `app/core/behaviour/ai_models.py`.
  - 9 December 2026: in 25 live advice turns, 29 of the 105 model steps were
    blocked or refused. In 12 turns a guard blocked the model's pick (17 steps,
    about 2.5 seconds each). build_strategy now takes the decision
    states of the guesses, best first, and uses the first one that the guards
    pass, so a block costs no model step. In 12 turns the first step tried to
    advise before build_strategy and was refused (about 4 seconds each). The
    turn rule now says to call build_strategy first. The blog search ran only
    after the routine was chosen, to fill the handover references: 8 to 15
    seconds, and 6 of its 9 calls failed. You said that the blog search is
    only to check the guesses or to find extra knowledge, so the model no
    longer sees it once the turn has a routine (`tools_for` in
    `app/chat/turn/loop_calls.py`).
  - 9 December 2026, live test of 87550d5: an advice turn started in 8 seconds
    with two model steps (13 to 21 seconds before). It showed three faults:
    the guest had advice from an earlier chat, and the model gave a routine
    without the routine choice; the reply without products gave no steps,
    because the writer got the steps only with the products; and the model
    saved replies such as "Routine steps only" as facts. The turn message now
    says when the choice is due (`LOOP_CHOICE_DUE`), the writer gets Mrs Eve's
    steps for a reply without products (`WRITER_ROUTINE_STEPS_SECTION`), and
    step 9 of the loop prompt says what a fact is.
  - 10 December 2026, live test of acfe58f: the first question waited 24
    seconds. The blog reader ran out of its 15 seconds during a model step,
    and the timeout lost all its findings, so the loop got only an error. In
    the logs, a read step took 1.3 to 2.3 seconds and the report 6 to 10
    seconds (500 to 630 tokens), because the reader copied each quote word
    for word. Now each line of a post has its number, the reader gives the
    numbers, and code copies the words. A step that runs out of time ends the
    reading with the posts that it read, and the reading ends 5 seconds after
    its 15 seconds of reading.
  - 10 December 2026: in 2 direct readings, `gpt-4.1-mini` still took 13.6
    and 20 seconds, and one reading ended with no findings. `gpt-6-luna` took
    11.5 and 16.4 seconds in 3 steps, and read 7 or 8 posts. The reader moved
    to `gpt-6-luna`. You then chose the map of the blog (Level 2), with a view
    to a knowledge graph. The map has 1,118 points from 63 posts (5 posts
    about culture teach no curl care). All the points at once would be about
    180,000 characters, so the reader first reads the list of posts with
    their main topics, then opens the points of the posts that it picks. The
    points have short numbers (P1, P2, ...), and the report groups them by
    guess. In 2 direct readings: 5.7 seconds in 2 steps, and 14.2 seconds in 3
    steps, of which about 8 seconds were the first call of the test script.
    Each reading sends about half the text of a reading without the map. The
    reader picked 39 and 60 points, so a quote leaves out the lines that an
    earlier finding already quotes.
  - 14 December 2026: the turn records of 10 December showed that the
    detectors took 2.3 to 7.2 seconds (about 3.3 in a normal turn), and the
    loop waits for their labels before Mrs Eve's rules choose the advice. In
    14 of 21 logged turns, the intent detector finished last, because it wrote
    a paragraph that the code threw away. The paragraph was removed (1.6
    seconds instead of 3.2). The signal detector moved to `gpt-6-luna` (1.5
    seconds instead of 2.5, the same labels on 17 of 22 prompts). The intent
    detector stays on `gpt-4.1-mini`, because `gpt-6-luna` read the guests as
    calmer, and Mrs Eve must check that first. Every call with a reasoning
    effort now uses OpenAI's fast tier (`SERVICE_TIER`). `gpt-6.2-sol` with
    the "ultrafast" tier was slower than `gpt-6-luna` with the fast tier, and
    about 60 times the price.
  - Not done yet: the short, routine-first reply, and no blog reading on the
    first advice after the builder. Steps 1 to 3 still apply.

### Phase 5b: the model picks the delivery (proposed 7 December 2026)

You proposed this phase on 7 December 2026. It is not approved yet (D12).

**The goal.** Today the JTE (`delivery_plan`) decides how the reply is said:
the kind of reply, the length, the tone, the purchase push, and the product
exposure. The JTE is a table of rules. It reads only the decision state and five
labels from the intent detector. The loop model reads the whole chat and the
situation, so it can judge the delivery better. In this phase, the model picks
the delivery, and code checks the pick.

**When.** This phase starts after the first full run of `compare_engines.py` in
phase 5. That run is the baseline of the loop as it is now. If this phase comes
first, the comparison measures a loop that changes during the test.

**The steps:**

1. **The model gives its delivery with `build_strategy`.** `PickArgs`
   (`app/chat/turn/loop_calls.py`) gets five fields. Each field is a choice from
   the values that the writer prompt already has texts for, so the writer texts
   that Mrs Eve reviewed do not change.

   | Field | Values |
   |---|---|
   | `response_mode` | educate, reassure, compare, convert, troubleshoot |
   | `response_depth` | short, medium, long |
   | `tone_profile` | expert_calm, warm_reassuring, direct_confident, simplified_supportive |
   | `cta_pressure` | none, soft, moderate, strong |
   | `product_exposure` | hidden, selective, routine_led, direct |

   The first idea was one tool for each part of the JTE. Fields on one call
   give the model the same choice with no extra model step. A turn that reads
   the blog already uses 25 to 35 of its 45 seconds (section 4.6). The fields go
   with `build_strategy`, not with `compose_response`, because the product
   exposure decides if `search_products` runs.

2. **Delivery guards (code).** A new file,
   `app/chat/tools/delivery_plan/guards.py`, follows the pattern of
   `app/chat/tools/build_strategy/guards.py`. A delivery guard does not block
   the pick. Each rule names the one value that is allowed, so code sets that
   value and tells the model why in the observation. This costs no model step.
   The draft rules come from the JTE rules that look like expert rules. Mrs Eve
   approves the list, as in D8:
   - No purchase push on `reset_first` or `repair_first`: `cta_pressure` is
     `none`.
   - No products on `simplify_and_reduce_friction`: `product_exposure` is
     `hidden`.
   - A `strong` push only when the guest wants to buy (the journey is
     `conversion_ready`).

3. **The JTE stays as the reference.** Code still runs `resolve_delivery_plan`
   on every turn:
   - The turn record keeps the JTE's pick next to the model's pick, so the
     comparison shows where they differ.
   - When the model gives no delivery, the turn uses the JTE's pick.
   - The fixed plan does not change.

4. **The tone signals in the situation map.**
   - Mood changes from turn to turn: the journey, the feeling, the friction,
     the clarity, and the confidence. Mood stays in the "THIS TURN" section of
     the situation text (`app/chat/situation/read.py`), and code does not save
     it across chats. A guest who was frustrated last week can be calm today.
     The intent detector reads the last 10 messages, so the mood of the turn
     already covers the chat.
   - The "THIS TURN" section shows three of the five labels today. Add
     `intent_clarity` and `confidence_level`.
   - The intent detector also returns the guest's words for each mood label, as
     the signal detector does. The situation text shows the words next to the
     label when they are in the guest's messages.
   - Preferences last across chats, for example "keep it short", "I want a
     simple routine", or "no more products". The model saves each one as a fact
     with the guest's words (D10), so no new table is necessary. The loop prompt
     names the preference fields. The situation text already shows facts under
     "WHAT THE GUEST TOLD US".

5. **Remove `ask_strategy`.** No code in either engine reads it. Remove it from
   `JTEDeliveryPlan` (`app/chat/models.py`) and `jte.py`, and from the code that
   prints or builds it: `scripts/replay/replay_whatsapp.py:121`,
   `tests/demo_pipeline.py:154`,
   `tests/loop/test_loop.py:450`, and
   `tests/tools/compose_response/test_product_exposure.py:34`. The fixed plan's
   `delivery_plan` event loses the field, so record
   `tests/turn/fixed_plan_golden.json` again. Update
   `docs/decision-state-and-tone.md:65`.

6. **Measure.** Run `compare_engines.py --judge` again on the same scenario
   set, and compare the result with the baseline. Add two measures to the
   report: the model's delivery next to the JTE's for each turn, and how often a
   delivery guard changed a pick.

**Questions for Mrs Eve:**

1. Which delivery rules are hard rules? See the draft list in step 2.
2. When a guest says "keep it short", does that win over a path that needs a
   long reply, for example a reset?
3. Can a guest who is frustrated or tired ever get a purchase push?

**The client side.** The stream keeps the same event types and the same order
(section 4.7). The `delivery_plan` event keeps its fields, except
`ask_strategy`, and it holds the final delivery after the guards. The website
code is not in this repo. Before you remove `ask_strategy`, make sure that the
website does not read it. The guests see the change only in the replies: the
tone, the length, and the number of products can be different.

**Done when:**

- Mrs Eve approves the delivery guards.
- The judge average of the loop is equal to or higher than the baseline run.
- The switch criteria of section 10 still pass.

### Phase 6: remove the old surfaces and update the docs

1. The `/api/chat` and `/api/web` routes are already deleted (commit
   `b9598a5`). `/search/products` stays (D2).
2. Delete `clarification_generator.py` and the gate at `pipeline.py:362-371`.
3. Rewrite the README architecture and the docs in section 9.11.

**Done when:** the route list holds only the routes that stay. The docs describe
the code as it is.

---

## 12. Risks

| Risk | What reduces it |
|---|---|
| The loop is too slow for a chat. | The time limit and the fallback. A third A/B arm with `gpt-4.1` as the loop model, if `o3` fails criterion 4. |
| The same message takes a different path on each run. The model now picks the decision state, so this can happen more often than today. | The guards stay in code. The A/B test runs each scenario three times and measures the consistency (section 10). |
| The model guesses a wrong cause and sounds sure. | The guards block the known mistakes. The handover lists the limits, and the reply says them. Mrs Eve reviews the A/B replies blind. |
| The reply tone gets worse. | The loop fills the same single-call prompt that won the tone tests. The judge and Mrs Eve check it. |
| The model picks a tone or a purchase push that does not fit the guest (phase 5b). | The delivery guards set the value on the paths where it matters. The JTE's pick stays in the turn record. The tone judge and Mrs Eve compare the replies with the baseline run. |
| The model invents a product, a source, or a fact. | The harness accepts only product ids from `search_products`, only ids in a guess that are records of the guest or posts that gave a finding on this turn, and only facts whose quote is in the chat. |
| Text in the catalogue or the blog posts tells the model what to do. | Tool results go to the model as data, with a label. The writer already labels catalogue copy (`response_composer.py:572-578`). |
| The blog posts name products, and some posts are old. | The harness accepts product ids only from `search_products`. Each finding keeps the post's words, its link and its date, so a reviewer can check it. |
| A blog post disagrees with Mrs Eve's rules. | The system prompt says that Mrs Eve's notes win over the blog posts. The guards check every decision state. |
| `detect_signals` writes a wrong fact into the Situation Model, and the error stays. | Each record keeps the quote from the guest. A correction from the guest makes a new record that supersedes the old one. No record is deleted, so each error can be traced. Later, Mrs Eve can reject a record (`docs/ROADMAP.md`). |
| The model asks too few questions, or too many. | The question limit (2 in a row). The `check_before` notes say what to know before each path. The A/B test counts the questions, and how often a reset comes before the porosity is known. |
| The new table grows with every message. | Index `situation_records` on `customer_id` and `status`. `get_history` reads only the active records. The harness saves a label only once. |
| Memory that lives in one process is lost on a restart: the question count (`thesis_reasoner.py:52`), the stock cache (`stock_check.py:28`), the history cache (`advisor_chat.py:38`). | The history already reloads from `chat_messages`. The loop counts the questions in a row from `executions`, and reads the products shown from the advice records. The stock cache can stay in memory. |
| The web chat is deleted, so alerts moved out of it. | `harness.stream_turn` now runs `chat_alerts.py` on every advisor chat turn. |
| A file is deleted that the website still calls. | Phase 6 waits for D2. |

---

## 13. Open decisions

| ID | Question | Recommendation |
|---|---|---|
| D1 | Does `detect_signals` run on every turn, as the information processor of the design? | Yes. It is the one place that writes labels, with quotes, into the Situation Model. It reads the last 10 messages and the current situation (section 5.6). It is a small model call before the loop, not an `o3` step. |
| D2 | Which routes do the website and the app call today? | Partly answered on 3 December 2026: for chat, they call only the advisor chat, so the old chats are deleted. On 4 December 2026 you decided that `/search/products` stays. Still open: do they call `/api/event`, `/api/vitals`, `/api/events`, or `/api/session`? |
| D3 | How many products for each routine step? | Up to 3 for each step, for a maximum of 3 steps. `hidden` stays at 0. Built this way in the loop on 6 December 2026 (`CHAT_PRODUCTS_PER_STEP`, `CHAT_MAX_PRODUCT_STEPS` in `app/core/behaviour/limits.py`). |
| D4 | `_chat.txt` holds a real customer chat. Untrack it only, or also rewrite the git history? | It is untracked since 3 December 2026, and `.gitignore` keeps it out. Still open: a history rewrite. It changes every commit hash, so do it only if the repo is shared outside the team. |
| D5 | Do you confirm the switch criteria in section 10? | Confirm them. The `executions` table holds the trace, so no separate trace table is necessary. |
| D6 | Can the two-call writer (`response_composer.py:436-498, 830-891`) go? | Done. It was deleted on 3 December 2026. The result of its test stays in `data/reports/chained_comparison_v2.md`. |
| D7 | Do you rebuild in TypeScript, in a new codebase? | The design assumes Python and Pydantic (design §14), and this plan follows it. A new codebase suits the A/B test, because the old app stays as the control. If you choose TypeScript, record the answers of the Python engine and JTE for many sample inputs. The TypeScript tools must give the same answers before the switch. The tools stay the same. The folder layout and phases 1 to 3 change. |
| D8 | Who writes the guards and the `check_before` notes? (Version 2 asked this about the readiness requirements, which version 3 removes.) | I draft them from the engine rules and the focus-group problems (sections 6.2 and 6.3). Mrs Eve approves them before phase 4b. |
| D9 | How long does "recently" last, for a clarifying wash, a chelating wash, and advice to reset? | Mrs Eve decides. Until she answers, use 14 days. Today it lasts for one chat. |
| D10 | Can the loop model save facts that the labels miss, for example a corrected porosity or the products that the guest uses? | Yes. This gives memory between chats at no extra model call. Code keeps a fact only if its quote is in the chat, word for word, and code sets the category. So a guess cannot become a fact. |
| D11 | Which key may read and write `situation_records`? | Decided on 4 December 2026: the secret key, as `SUPABASE_SECRET_KEY` on Render. Only the situation records use it, and the reads of the turn records (`executions`), which give the question count of the loop (phase 4b). The publishable key is visible to anyone who opens the website, so it must not read the guests' words. The session tables have the same gap today (the access fix that waits for you). |
| D12 | Does the loop model pick the delivery (the kind of reply, the length, the tone, the purchase push, and the product exposure) in place of the JTE? | Proposed on 7 December 2026 (phase 5b). Yes, after the baseline run of phase 5. Code checks the pick with delivery guards that Mrs Eve approves, and the JTE's pick stays in the turn record. This changes the decision of 1 December that the JTE stays as code. |
| D13 | Does the loop go live before the phase 5 test? | Decided on 8 December 2026: yes, for the January pop-up. There is no time to wait. The fixed plan stays as the fallback, and `CONCIERGE_ENGINE=fixed` on Render goes back. Phase 5 still runs, to check the switch after the fact. |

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
| `app/services/decision_state/pipeline.py` | `app/chat/turn/fixed_plan.py` (phase 3); the product search moved to `app/chat/tools/search_products/search.py` and `cards.py` |
| `app/services/decision_state/models.py` | `app/chat/models.py` |
| `app/services/decision_state/turn_record.py` | `app/chat/turn/turn_record.py` (phase 3) |
| `advisor_chat.py` `_build_profile`, `_build_environmental_context` | `app/chat/tools/get_history/profile.py` (`build_profile`, `build_environment_context`) |
| `app/services/session_signal/signal_state.py` | `app/chat/situation/read.py` and `write.py` (phase 3) |
| `app/services/decision_state/decision_state_history.py` | `app/chat/situation/read.py` and `write.py` (phase 3) |
| `app/services/thesis/thesis_answers.py` | `app/chat/situation/write.py` (phase 3) |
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
are harness work (section 4.5), so they are in `app/chat/turn/product_cards.py`.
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
  prompt text and the code. The prompt-version tool reads its private names.
  (Done on 4 December 2026: the three decision-state dictionaries are in
  `app/chat/knowledge/decision_states.py`.)
- `app/routine/recommendations/recommendation_agent.py` awaits a stream, so every
  adaptive-nudge request fails, and the error is caught. Fixing it changes
  behaviour.
- The 2 failing tests in `tests/test_form_strategy.py`.