# Recommendations

Two genuinely separate features share the name "recommendations" in this
codebase. Don't conflate them.

## 1. Product search (live, widely used)

`app/core/catalogue.py`'s
`query_products()` embeds a text query and searches a Pinecone index for
matching products. This is live and used by several different callers:

- The advisor chat's product search (`app/chat/tools/search_products/search.py`)
- `POST /search/products` (`app/chat/search_route.py`)
- `app/routine/quiz/create_recommendations.py`'s
  `createRecommendations()`, which turns each step of a generated routine
  into a product query — used by the quiz-based routine generator
  (`app/routine/quiz/generator.py`, see `chat-orchestration.md`)

**Ingestion:**
`scripts/catalogue/index_product_matrix.py`
reads the "Summary" sheet of
`data/catalogue/Emerson Product Matrix_Merged_2026-11-27.xlsx` and
re-indexes the entire Pinecone index from it (full replace, not an
incremental update). It is the only indexer. The older MiniLM build
(`create_json_knowledge_base.py` and its JSON files, last changed in November
2025) was deleted on 3 December 2026.

## 2. Adaptive nudges (live, unrelated to product search)

`app/routine/recommendations/recommendation_agent.py`'s
`generate_recommendations()` is a single LLM call that reads a user's
current routine, their last 3 unread alerts, and a vitals summary, and
returns 2-3 short nudges (`{title, message, reasoning, routine_step_ref,
recommendation_type}`). This is what powers `GET /api/recommendations/{user_id}`
(`app/routine/recommendations/route.py`). It does not search Pinecone and does not
share code with `query_products()` — it is a distinct feature that happens
to use the same word.

## Push notifications

`app/routine/recommendations/push_service.py` stores Web Push
subscriptions (endpoint + encryption keys) in Supabase and sends
notifications via `pywebpush`. Wired to `POST /api/push/subscribe` and
`DELETE /api/push/subscribe` in `app/routine/recommendations/route.py`. Setup details
are in `PUSH_NOTIFICATIONS_SETUP.md`.
