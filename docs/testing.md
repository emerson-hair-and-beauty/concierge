# Testing

## The one command

Run all the offline tests from the project root:

```bash
python -m pytest tests
```

The command exits with code 1 when a test fails. The offline tests call no
model, no database and no web service, so they are free and fast.

`tests/conftest.py` holds the shared setup. It puts the project root on the
path, and it adds the `--live` switch.

## Live tests

A live test calls a real service: a model, Supabase, or the weather API. It
costs money, and some live tests write test rows to Supabase. A live test has
the `live` mark, and it runs only when you ask:

```bash
python -m pytest tests --live
```

| File | What it calls |
|---|---|
| `test_alerts_e2e.py` | Supabase and the weather API. It writes rows for a random test user to `alert_log` and `user_metadata`, and deletes them at the end. |
| `test_full_weather.py` | The weather API |

## The offline tests

Most tests are `unittest.TestCase` classes. pytest runs them. A test with
many cases checks each case in its own `subTest`, so one bad case does not hide
the others.

The tests of the chat follow the folders of `app/chat/`:

- `tests/tools/<tool>/`: the tests of one tool. Each folder has a
  `test_<tool>_tool.py` that runs the tool's `run` with fakes, and the tests of
  the rules inside the tool:
  - `build_strategy/`: `test_decision_routing.py` (Mrs Eve's rules),
    `test_guards.py` (the rules that block a decision state)
  - `detect_signals/`: `test_signal_detector_rules.py`, `test_quotes.py` (the
    guest's words behind each label)
  - `generate_thesis/`: `test_thesis_rules.py`
  - `search_products/`: `test_first_choice_products.py`, `test_stock_check.py`,
    `test_step_search.py` (the search of one routine step), `test_routine_steps.py`
    (every step of the rules is in the step map)
  - `compose_response/`: `test_product_exposure.py`
  - `get_history/`: `test_profile_facts.py` (a profile value from the chat
    wins over the quiz answer)
  - `retrieve_evidence/`: `test_reader.py` (the reader reads posts until no
    other post can add evidence, and keeps only findings that quote the post),
    `test_blog_library.py` (the posts, with their links and dates)
- `tests/tools/test_tool_boundaries.py`: every tool keeps the rules of
  `docs/REBUILD_PLAN.md`, section 8.2. A tool never imports another tool, and
  it never writes to the database.
- `tests/turn/test_fixed_plan.py`: the fixed plan runs six recorded chats with
  fake models, a fake database and a fake search. Everything that each turn
  produces must match `tests/turn/fixed_plan_golden.json`, which was recorded
  from the pipeline before phase 3. After a change that is meant to alter the
  turn, record the file again:
  `FIXED_PLAN_GOLDEN=update python -m pytest tests/turn/test_fixed_plan.py`.
- `tests/turn/test_turn_record.py`: the turn records.
- `tests/turn/test_harness.py`: the harness adds the guest's message to the
  chat once. It saves a label as a situation record only with the guest's own
  words, and it saves the advice of each turn, the loop model's guesses, and
  the facts that it quoted.
- `tests/turn/test_engine_choice.py`: the route picks the fixed plan or the loop.
- `tests/loop/test_loop.py`: the loop runs whole turns with a fake loop model
  that returns a fixed list of tool calls. The tests cover the event types, the
  step limit, the time limit, the fallback to the fixed plan, a bad tool call,
  the question limit, a product id that no search returned, a label in a guess
  that is not a record of the guest, a fact without the guest's words, and a
  guard that blocks twice.
- `tests/loop/test_loop_evidence.py`: the evidence that the guards read across
  chats ("recently", decision D9).
- `tests/situation/test_situation.py`: the reads and writes of the situation
  records, the labels and the text that the model reads, and the question count.
- `tests/fakes.py`: the fake database that the tests of a whole turn share.
- `test_search_route.py`: `POST /search/products`.
- `test_behaviour.py`: the behaviour manifest (`app/core/behaviour/`) stays
  the one place for the prompts and the settings. The test fails when a module
  keeps its own copy, when a long prompt text appears in the chat or quiz code
  outside the manifest, or when the manifest imports from the app.

The other tests:

- Routine quiz: `test_form_strategy.py`, `test_classifiers_new.py`
- Environment and alerts: `test_hard_water.py`, `test_sweat_logic.py`,
  `test_alert_rules.py`
- Tone and review: `test_tone.py`
- Phase 1: `test_phase1.py`
- WhatsApp enrichment: `test_enrichment.py`

## Fixtures and demos in `tests/`

These files are not tests, so pytest does not collect them.

- `routing_cases.py`: profiles, climates and routing cases (data only). The
  expected signals in each case are beliefs about what the detectors say, not
  measured output. A green routing suite shows that the engine routes correctly
  for that reading. It does not show that the detectors give that reading.
- `qa_scenarios.py`: 30 scenarios with an expected decision state. Run it by
  hand (`python tests/qa_scenarios.py`); it calls the models. The baseline
  also uses it (see below).
- `chat_demo.py`, `demo_pipeline.py`, `session_signals_demo.py`,
  `signal_scenarios_demo.py`: demos for a person to read. The signal demos
  save their test sessions to Supabase.
- `phase1_openapi.json`, `phase1_demo_plans.json`,
  `phase1_live_diagnostics_responses.txt`: Phase 1 data.
- `sql/phase1.mjs`: a check of the Phase 1 SQL in a local PostgreSQL. Run it
  with `npm test --prefix tests/sql`.

## The baseline of today's chat

Phase 0 of `docs/REBUILD_PLAN.md` records what today's pipeline does, so that
the rebuild has something to compare with. Both scripts write nothing to
Supabase. They save their output in `data/baselines/`, which git ignores.

- `scripts/replay/replay_sessions.py` replays the real chats of one day from
  Supabase.
- `scripts/replay/run_scenarios.py` runs the scenario set
  (`scripts/replay/scenarios.py`) three times. It records the decision state,
  the reply, the products, and the time of each turn.
- `scripts/replay/compare_engines.py` (phase 5) runs the scenario set through
  both engines, the fixed plan and the loop, and writes a report against the
  switch criteria to `data/comparisons/`, which git ignores. It calls the real
  models and costs money. Run it with `--dry-run` first.
- `scripts/replay/check_situation.py` (phase 4a) runs the scenario set through
  `get_history` and `detect_signals`. It compares the labels with the baseline,
  and it fills the situation records in memory. It calls the signal detector and
  the intent detector once for each scenario.
