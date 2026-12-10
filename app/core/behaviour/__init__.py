"""The behaviour manifest: everything that shapes how the AI behaves, for the chat and the quiz.

One file for each part:

- ai_models.py: which model does which job, and how hard it thinks.
- limits.py: every number that bounds a model step, a turn, or a reply.
- switches.py: every setting that changes what the concierge does.
- voice_rules.py: the words and marks that an Emerson reply never uses.
- prompts/: every instruction text that a model reads, one file for each reader.

To change how the AI behaves, change it here. Import each name from its own
file, for example `from app.core.behaviour.limits import MAX_QUESTIONS`. This
package does not repeat the names, so each name has one place. The modules fill
in the templates, and no module keeps its own copy of a prompt.
tests/test_behaviour.py checks this. It also fails when a long prompt text
appears outside this folder, or when a file here imports from the app.

What is not here, and where it is:
- Mrs Eve's knowledge: the decision states, their notes and their search words
  (app/chat/knowledge/decision_states.py), and the guards
  (app/chat/tools/build_strategy/guards.py). The label definitions are part of
  SIGNAL_DETECTION_PROMPT in prompts/detectors.py.
- The Emerson blog (app/chat/knowledge/blog.py), the map of the blog and its
  topics (app/chat/knowledge/blog_map.py), and the quiz answer tables
  (app/routine/quiz/classifier.py): data that the prompts use.
- Data that code puts into a prompt, for example the guest's situation, the
  chat, the handover, or a tool result: the code that builds it.
- The API keys and the provider (app/core/config.py), and the embedding model,
  which must match the product index (app/core/llm.py).
"""
