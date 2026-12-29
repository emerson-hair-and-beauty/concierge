"""The numbers that bound a model step, a turn, or a reply, in the chat and the quiz."""

# The loop (app/chat/turn/loop.py): the model steps in a turn, and the seconds
# before the reply must start. On either limit, the fixed plan takes the turn.
# 45 seconds, not the 20 of the first plan: a turn that reads the blog takes 25
# to 35 seconds, and the owner chose a thorough answer over a fast one
# (5 December 2026).
LOOP_MAX_STEPS = 6
LOOP_FIRST_WORD_SECONDS = 45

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

# A break in a chat: the guest's message comes this many hours or more after
# the message before it (app/chat/situation/read.py). The chat that the models
# read shows the break, and the questions in a row from before it do not count.
# 29 December 2026: the owner came back to a chat after 14 days, and the reply
# treated an itchy scalp from before the break as today's fact. Mrs Eve can
# change the number.
CHAT_BREAK_HOURS = 24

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
# the seconds of reading, and the seconds of the report. After
# READER_READ_SECONDS, the reader must report what it found. READER_REPORT_SECONDS
# later, the reading ends, with or without a report. A long post comes in parts
# of up to READER_PART_CHARS characters, which end at the end of a line, so one
# post cannot fill the reader's reading.
# 10 December 2026: in a live test, a reading ran out of its 15 seconds and lost
# all its findings, and the first question waited 24 seconds. The read steps took
# 1.3 to 2.3 seconds each, and the report 6 to 10, because the reader copied each
# quote. The reader now gives line numbers, so the report gets 5 seconds, not 10.
READER_MAX_STEPS = 6
READER_READ_SECONDS = 15
READER_REPORT_SECONDS = 5
READER_PART_CHARS = 8000

# The topics of a post in the list that the blog reader reads first: the topics
# of most of the post's points in the map (app/chat/knowledge/blog_map.py). A
# post has about 28 points, so the list shows its main topics, not all of them.
READER_TOPICS_PER_POST = 6

# The quiz: the steps of a routine when the decision engine gives no plan, and
# the products that it shows for each step.
ROUTINE_DEFAULT_STEPS = 5
QUIZ_PRODUCTS_PER_STEP = 5

# Telemetry & ecosystem tracking (app/tracking/telemetry/): the message window
# read by the background theme tagger, the cap on emergent theme slugs per turn,
# and the maximum events accepted in a single POST /api/telemetry/events batch.
TELEMETRY_WINDOW = 6
TELEMETRY_MAX_EMERGENT_THEMES = 3
TELEMETRY_EVENT_BATCH_LIMIT = 50

# Maximum entries kept in the in-process deduplication cache for team usage emails,
# preventing duplicate alerts per session, product click, or paid order.
TEAM_ALERT_DEDUPE_CACHE_SIZE = 2000

# Routine emails (app/routine/email/send_limit.py): one address, or one user,
# gets at most this many emails in this many hours (29 December 2026).
ROUTINE_EMAIL_MAX_SENDS = 5
ROUTINE_EMAIL_WINDOW_HOURS = 24

# The check-in email (app/routine/email/check_in.py): the newest messages of the
# latest chat that the model reads, the seconds it gets, and the most words it
# can write. No guest waits for it, so it gets more time than a chat step.
CHECK_IN_CHAT_MESSAGES = 20
CHECK_IN_SECONDS = 20
CHECK_IN_MAX_WORDS = 100
