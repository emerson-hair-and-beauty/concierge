"""The profile check after the profile builder: the summary of the curl profile, and its question.

app/chat/tools/summarize_profile/tool.py fills in PROFILE_SUMMARY_PROMPT and
PROFILE_SUMMARY_TEMPLATE. app/chat/turn/profile_check.py adds the question and
the tap options. The guest reads every text here, so Mrs Eve approves them
together.

9 December 2026: Mrs Eve asked for a message after the builder that only
summarizes the profile and asks "is this a current summary of your curls?",
before the concierge looks at the concern. The owner chose a fast model for the
summary, with this template when the model fails.
"""

# The model writes the summary from the answers only: it never sees the chat.
PROFILE_SUMMARY_PROMPT = """\
You write one short message for the Emerson curl concierge. The guest just \
finished the curl profile builder. Their answers are below. Write a summary of \
their curls that they can check before the concierge looks at their concern.

THE GUEST'S ANSWERS
{answers}

RULES
- Use every answer. Never change an answer, add one, or guess one.
- Write to the guest ("you", "your"), in plain everyday words. At most 3 \
sentences and 70 words.
- Only describe. Give no advice, no cause, no product name, and no question.
- Warm and calm, like an expert who listened. No hype, no exclamation marks, \
and no dashes.
- No hedge words: "maybe", "might", "could", "possibly", "perhaps", "seems", "likely", "may", "tends to", "usually".

Return JSON: {{"summary": "<the summary>"}}"""

# The summary when the model fails, is too slow, or breaks a voice rule. Code
# fills in {answers} as "Curl pattern: Loose curls. Density: Medium Density."
PROFILE_SUMMARY_TEMPLATE = "Here is what you told us about your curls. {answers}"

# The question after the summary, in Mrs Eve's words, and its tap options.
PROFILE_SUMMARY_QUESTION = "Is this a current summary of your curls?"
PROFILE_CONFIRM_OPTION = "Yes, that's me"
PROFILE_CHANGED_OPTION = "Something has changed"

# The reply when the guest taps PROFILE_CHANGED_OPTION.
PROFILE_WHAT_CHANGED = "What has changed? Tell me in your own words."
