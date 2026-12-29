"""Which model does which job, and how hard it thinks.

Each setting keeps the name of its environment variable, so a value on Render
still works. Without the variable, the value here is used. The provider, the
keys and the embedding model are in app/core/config.py and app/core/llm.py.
"""
import os

# The detectors: the intent detector, and the clarification question of the
# fixed plan (environment variables OPENAI_CHAT_MODEL and DETECTOR_EFFORT).
# Phase 1's plans (app/routine/plans/generator.py) also use this model. A model
# that thinks needs an effort. An empty effort gives temperature 0, for a model
# that does not think, such as gpt-4.1-mini. OpenAI shuts down gpt-4.1-mini in
# the API on 14 January 2027.
DETECTOR_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4.1-mini")
DETECTOR_EFFORT = os.getenv("DETECTOR_EFFORT", "")

# The signal detector of the chat: the main check and the backup check
# (SIGNAL_MODEL, SIGNAL_EFFORT). The loop waits for its labels before Mrs Eve's
# rules choose the advice, so its speed is part of the guest's wait.
#
# 14 December 2026: gpt-4.1-mini until then. Measured on 34 logged prompts of 3
# earlier test chats (22 signal, 12 intent), each prompt once on each model:
#   signal   gpt-4.1-mini  median 2.5s, slowest 3.9s
#            gpt-6-luna    median 1.5s, slowest 2.7s (effort "none", fast tier)
#            The same labels as gpt-4.1-mini on 17/22. gpt-4.1-mini gave the same
#            labels as its own logged answer on 20/22. In 3 of the 5 differences
#            (one guest message, 3 times), gpt-6-luna follows Mrs Eve's definitions:
#            "my products just sit on top of my hair and it always feels coated
#            and heavy" is buildup_present, not absorption_blocked. One is
#            open for Mrs Eve: "I live in Dubai and I wash with the tap water" is
#            mineral_buildup for gpt-4.1-mini, and not for gpt-6-luna.
#   intent   gpt-4.1-mini  median 1.6s (3.2s with the "reasoning" paragraph)
#            gpt-6-luna    median 1.3s, but it read the guest as calmer in 6/12:
#            "frustrated" became "neutral" 4 times, and friction "moderate" became
#            "low" 3 times. Mrs Eve's first rules gave the same result in all 12,
#            but the delivery plan (app/chat/tools/delivery_plan/jte.py) reads
#            these labels. So the intent detector stays on DETECTOR_MODEL until
#            Mrs Eve checks the calmer labels.
SIGNAL_MODEL = os.getenv("SIGNAL_MODEL", "gpt-6-luna")
SIGNAL_EFFORT = os.getenv("SIGNAL_EFFORT", "none")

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
#
# 9 December 2026: o3 shuts down in the API on 11 December 2026, so both steps
# moved to gpt-6-luna with no reasoning ("none"). Measured on 4 real loop steps
# of a test chat (the first question, the routine choice, a routine after
# "Routine steps only", a follow-up), and on 2 thesis prompts of the same chat:
#   o3 low            loop: the expected step 12/12 runs, 1.5-5.9s a step; thesis 4.4-6.4s
#   gpt-6-luna none   loop: the expected step 10/12 runs, 1.1-2.6s a step; thesis 2.3-2.7s
#                     (once the blog first, once a question in the lead-in that did not fit)
#   gpt-6-luna low    thesis 3.8-4.4s; in the loop it called the blog first 3/4 times
#   gpt-6.2-sol low   4.7s a step, and the expected step 2/4 times
#   gpt-5.4-mini none 1.2s a step, but it skipped the routine choice every time
# gpt-6-luna picked the same decision state as o3 every time. These models refuse
# tools with a reasoning effort other than "none" in chat completions.
THESIS_MODEL = os.getenv("THESIS_MODEL", "gpt-6-luna")
THESIS_EFFORT = os.getenv("THESIS_EFFORT", "none")

# The loop model (LOOP_MODEL, LOOP_EFFORT): the same model and effort as the
# thesis step (see above). The A/B test can try another model here.
LOOP_MODEL = os.getenv("LOOP_MODEL", "gpt-6-luna")
LOOP_EFFORT = os.getenv("LOOP_EFFORT", "none")

# OpenAI's fast tier (SERVICE_TIER). Each call with a reasoning effort uses it:
# the loop, the blog reader, the thesis step and the map builder of the blog.
# The calls without an effort (the writer, the detectors on gpt-4.1-mini) use
# the standard tier. An empty value turns the fast tier off.
#
# 12 December 2026: one step each on 2 real loop prompts (about 6,300 tokens in).
# The first call of each run is left out, because a new process waits about
# 5 seconds for its first call.
#   gpt-6-luna standard              2.1s
#   gpt-6-luna "priority"            1.1-1.6s; 3.7s for a reply plan of 434 tokens
#   gpt-6.1-terra standard/priority  1.6-3.0s / 1.4-2.2s, at about 10 times the price
#   gpt-6.2-sol "ultrafast"          2.7s; 4.5s for a reply plan of 454 tokens.
#                                    It needs an effort of at least "low", only the
#                                    Responses API takes the tier, and it costs about
#                                    60 times more than gpt-6-luna.
# The fast tier costs gpt-6-luna twice the standard price.
SERVICE_TIER = os.getenv("SERVICE_TIER", "priority")

# The blog reader (EVIDENCE_MODEL, EVIDENCE_EFFORT). It reads a lot of text, so
# it uses a fast model with no reasoning.
#
# 10 December 2026: gpt-4.1-mini with no effort until then. In 2 direct readings,
# a step in which it wrote almost nothing took 4.5 to 8.4 seconds, its report
# took 9.1 seconds, and one reading ran out of time with no findings. OpenAI
# also shuts down gpt-4.1-mini in the API on 14 January 2027. The reader then
# moved to the loop's model and effort.
EVIDENCE_MODEL = os.getenv("EVIDENCE_MODEL", "gpt-6-luna")
EVIDENCE_EFFORT = os.getenv("EVIDENCE_EFFORT", "none")

# The map builder of the blog (scripts/catalogue/build_blog_map.py). It runs
# once for each post, before any chat, and every blog search reads its map, so
# it thinks a little (low effort). It returns JSON with no tools, so the effort
# can be more than "none".
BLOG_MAP_MODEL = os.getenv("BLOG_MAP_MODEL", "gpt-6-luna")
BLOG_MAP_EFFORT = os.getenv("BLOG_MAP_EFFORT", "low")

# The summary of the curl profile after the profile builder
# (app/chat/tools/summarize_profile/tool.py). The guest waits for it, and its
# input is short and fixed, so it uses a fast model (owner, 9 December 2026).
PROFILE_SUMMARY_MODEL = os.getenv("PROFILE_SUMMARY_MODEL", "gpt-4.1-mini")

# The background telemetry tagger (app/tracking/telemetry/tagger.py). It runs
# after the reply has already finished streaming, so it uses a fast, non-reasoning
# call by default and never adds to the guest's wait.
TELEMETRY_MODEL = os.getenv("TELEMETRY_MODEL", "gpt-6-luna")
TELEMETRY_EFFORT = os.getenv("TELEMETRY_EFFORT", "none")

# The check-in email (app/routine/email/check_in.py). It is short text for the
# guest, so it uses the writer's model (29 December 2026).
CHECK_IN_MODEL = os.getenv("CHECK_IN_MODEL", WRITER_MODEL)
