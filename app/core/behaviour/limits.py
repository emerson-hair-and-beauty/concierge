"""The numbers that bound a model step, a turn, or a reply, in the chat and the quiz."""

# The loop (app/chat/turn/loop.py): the model steps in a turn, and the seconds
# before the reply must start. On either limit, the fixed plan takes the turn.
# 45 seconds, not the 20 of the first plan: a turn that reads the blog takes 25
# to 35 seconds, and the owner chose a thorough answer over a fast one
# (5 December 2026).
LOOP_MAX_STEPS = 6
LOOP_FIRST_WORD_SECONDS = 45

# After this many blocks by a guard, the loop uses the engine's own pick
# (docs/REBUILD_PLAN.md, section 6.3).
LOOP_MAX_GUARD_BLOCKS = 2

# The concierge asks at most this many questions in a row, in both engines
# (section 6.4). The owner kept it at 2 (5 December 2026).
MAX_QUESTIONS = 2

# A chat that starts with the profile builder (app/chat/turn/intake.py) already
# asked the guest many questions, so the loop asks at most this many in a row
# (8 December 2026).
INTAKE_MAX_QUESTIONS = 1

# The summary of the curl profile waits this many seconds for its model. After
# that, the guest gets the summary from the template
# (app/chat/tools/summarize_profile/tool.py, 9 December 2026).
PROFILE_SUMMARY_SECONDS = 4

# The chat keeps this many earlier messages for each turn
# (app/chat/turn/harness.py).
CHAT_HISTORY = 10

# The detectors and the thesis step read this many of the newest messages
# (section 5.6).
SIGNAL_WINDOW = 10

# The writer reads the guest's own words in this many of the newest messages.
WRITER_RECENT_MESSAGES = 6

# The products that one reply of the fixed plan may name when the delivery plan
# is "selective".
WRITER_SELECTIVE_PRODUCTS = 3

# The loop searches one routine step at a time. A search returns up to
# CHAT_PRODUCTS_PER_STEP products, and a reply groups the products of up to
# CHAT_MAX_PRODUCT_STEPS steps (decision D3). The focus group wanted a choice
# for each step, not one product.
CHAT_PRODUCTS_PER_STEP = 3
CHAT_MAX_PRODUCT_STEPS = 3

# A wash, or advice to reset, counts as recent for this many days across chats.
# Mrs Eve decides the number (decision D9). Until she answers, it is 14.
RECENT_DAYS = 14

# The blog reader (app/chat/tools/retrieve_evidence/reader.py): the model steps,
# the seconds of reading, and the seconds of the last step, in which it reports
# what it found. A long post comes in parts of READER_PART_CHARS characters, so
# one post cannot fill the reader's reading.
READER_MAX_STEPS = 6
READER_READ_SECONDS = 15
READER_REPORT_SECONDS = 10
READER_PART_CHARS = 8000

# The quiz: the steps of a routine when the decision engine gives no plan, and
# the products that it shows for each step.
ROUTINE_DEFAULT_STEPS = 5
QUIZ_PRODUCTS_PER_STEP = 5
