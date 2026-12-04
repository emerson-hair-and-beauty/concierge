# Known limitations

Recorded 28 November 2026, after the buildup over-diagnosis fixes and before the
focus group. Keep this list for future development. Each item names the gap and
where it lives.

## Profile data the engine cannot use yet

- `elasticity` has no source. Onboarding does not collect it, and `user_metadata`
  has no column for it. The low-elasticity repair baseline in the hard override
  can never fire from onboarding data. See `_resolve_hard_override` in
  `app/chat/tools/build_strategy/decision_engine.py`.
- `strand_thickness` is never set. The repair rule that bans heavy butters for
  fine hair reads it, but only `density` works today. See `_build_profile` in
  `app/chat/route.py`.
- `scalp_state` and `hair_goals` are passed in but not read by the engine.
  A sensitive scalp in the profile could feed `scalp_calm_first`, but that
  change was not in the fix plan, so it was left out.
- A wrong quiz answer still gives a wrong path. The diagnosis is only as good as
  the porosity and density from onboarding.

## Detector limits

- The signal detector is a model. The same words can give a different result on
  two runs. The offline prompt tests check the rules, but live classification
  still needs the QA runner by hand before a release.
- `mineral_buildup` is window-lived on purpose. It lives in the last ten
  messages. It does not persist for the session. A guest who mentions hard water
  once, then never again, loses the mineral cause after ten messages.

## Product catalogue limits

- The index does not carry `variant_id` yet. The first-choice matching falls
  back to SKU plus a name hint. A re-index is needed to make the variant id
  authoritative. See `_is_expert_product` in
  `app/chat/tools/search_products/search.py`.
- The indexer never builds a `chelating` flag. The old flag check was dead code.
  The chelating product list is a short list of one: Kinky-Curly Come Clean.
  Mrs Eve plans a "Chelating" column in the product matrix. Until then, a second
  chelating product needs a new entry in `_CHELATING_PRODUCTS`.
- The repair first-choice list is two products. The repair query filter covers
  only `Deep Conditioner` and `Treatment` categories. Other repair products
  surface only through semantic search.
- The mineral path keeps only the chelating short list after ranking. If Come
  Clean is out of stock, the mineral path can show no products. The stock check
  removes it with no replacement.
- Scenario 5 (thick 4C, breakage) gets a protein flag from the fragility
  texture modifier, not from damage. The fix plan allows a moisture-protein
  balance here, but this is worth a check with Mrs Eve.

## Session memory limits

- The delivered states loop remembers per session only. `decision_state_events`
  reads the session, not the user. A new session forgets that the guest was
  told to clarify.
- `clarified_recently` and `chelated_recently` persist for the session. They
  stay true once the guest says the wash happened. The session cannot unset
  them.

## Persistence limits

- The product cards shown to the guest are not saved. Only the reply text saves
  to `chat_messages`. The structured `products` event exists only in the
  stream. Analysis of which products surfaced per turn needs that event saved.
- Chat message saves run in a thread with no retry. A Supabase outage during
  the event loses the message quietly. The reply still ships.
- Render runs on a tier that spins the app down after idle time. The first
  message after a spin-down can take 30 to 60 seconds. The transcripts survive
  it now, but the delay stays.

## Timing notes

- The reset and repair fixes merged on 28 November 2026. The focus group runs
  the next day. The fixes had offline tests only. Live detector checks and the
  QA scenarios still need a run before the next release.
