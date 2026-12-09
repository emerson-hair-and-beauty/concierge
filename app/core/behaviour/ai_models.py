"""Which model does which job, and how hard it thinks.

Each setting keeps the name of its environment variable, so a value on Render
still works. Without the variable, the value here is used. The provider, the
keys and the embedding model are in app/core/config.py and app/core/llm.py.
"""
import os

# The detectors: the signal detector, the intent detector, and the clarification
# question of the fixed plan (environment variable OPENAI_CHAT_MODEL).
DETECTOR_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4.1-mini")

# The reply writer of the chat, and the routine writer of the quiz
# (environment variable OPENAI_COMPOSER_MODEL).
#
# gpt-4.1, not gpt-4o, and deliberately not gpt-5. Measured on the composer prompt
# across three scenarios, two replies each, scored by scripts/review/tone_judge.py:
#
#   gpt-4o    3.8s   quality 3.58   met the length limit 0 times out of 6
#   gpt-4.1   3.5s   quality 4.45   met the length limit 6 times out of 6
#   gpt-5    39.7s   quality 4.40   met it, but spends ~1,600 tokens reasoning first
#
# gpt-4o cannot hold a sentence limit: told 1-3 sentences it writes 4 to 6, every
# time, even after the contradictions in the prompt were removed. gpt-5 writes well
# but is a reasoning model, and 40 seconds is not a chat reply. gpt-4.1 is the same
# speed as what this replaced, with fewer output tokens.
WRITER_MODEL = os.getenv("OPENAI_COMPOSER_MODEL", "gpt-4.1")

# The writer's temperature, for the chat reply and the quiz routine: low, so the
# replies stay consistent.
WRITER_TEMPERATURE = 0.1

# The thesis step of the fixed plan (THESIS_MODEL, THESIS_EFFORT). The effort
# controls how long the model thinks: more effort costs more tokens, and the
# guest waits longer.
#
# o3 at low effort. Measured on 10 cases (6 from a real Emerson WhatsApp chat):
#   gpt-5.4-mini low  9/10 agree  2.8s  ~470 output tokens, but its questions were unclear
#   o3 low            8/10 agree  4.5s  ~560 output tokens, the clearest questions
#   gpt-5.4 / 5.5     8/10 agree  8-11s, no gain for the wait
#   gpt-5.4-mini medium 8/10 agree 6.9s, ~1,550 output tokens: more thinking did not help
THESIS_MODEL = os.getenv("THESIS_MODEL", "o3")
THESIS_EFFORT = os.getenv("THESIS_EFFORT", "low")

# The loop model (LOOP_MODEL, LOOP_EFFORT): the same model and effort as the
# thesis step, because they gave the clearest questions. The A/B test can try
# another model here.
LOOP_MODEL = os.getenv("LOOP_MODEL", "o3")
LOOP_EFFORT = os.getenv("LOOP_EFFORT", "low")

# The blog reader (EVIDENCE_MODEL). It reads a lot of text, so it uses a fast,
# low-cost model. It is not a reasoning model, so it has no effort.
EVIDENCE_MODEL = os.getenv("EVIDENCE_MODEL", "gpt-4.1-mini")

# The summary of the curl profile after the profile builder
# (app/chat/tools/summarize_profile/tool.py). The guest waits for it, and its
# input is short and fixed, so it uses a fast model (owner, 9 December 2026).
PROFILE_SUMMARY_MODEL = os.getenv("PROFILE_SUMMARY_MODEL", "gpt-4.1-mini")
