"""What the question steps of the fixed plan read (app/chat/tools/generate_thesis/).

The thesis step tests the engine's path with one question. The clarification
question runs only when the thesis step is off (THESIS_CLARIFY in switches.py).
"""

CLARIFICATION_PROMPT = """\
You are a friendly hair care expert helping a concierge understand what a customer is experiencing.

The customer said: "{user_message}"

We could not confidently identify their hair issue from that message alone. Your job is to write ONE short clarifying question and 3-4 answer options that will help us narrow it down.

Rules:
- The question must reference the customer's actual words (e.g. if they said "my hair has been acting up", ask "When you say your hair's been acting up, which of these sounds closest?")
- Each option must describe a concrete, physical hair experience in plain, everyday language — no clinical terms
- Write options as if a knowledgeable friend is speaking, not a medical form
- The final option must always be: "Not sure — it just feels off"
- Map each option to one of these signals (do not show the signal name to the user):
    absorption_blocked  — hair won't absorb products or moisture despite being clean
    hold_loss           — curls lose shape or definition, styles don't last
    breakage_active     — hair snapping, shedding, short pieces breaking off
    buildup_present     — scalp feels heavy, itchy, or like products have stopped working
    coated_feel         — hair feels waxy, filmy, or coated even though it looks fine
    scalp_sensitivity   — scalp is irritated, itchy, sore, or reactive to products

Return a JSON object with keys "question" (string) and "options" (array of objects with "label" and "signal_hint")."""

# The lead-in for the first question: the guest's symptoms and the two causes.
THESIS_FIRST_LEAD_IN = """9. lead_in: ONE sentence an expert says before the question. It names the guest's \
symptoms and the two causes that usually give them: the THESIS first, then the rival. \
Pattern: "<their symptoms> usually comes from one of two things: <thesis cause>, or \
<rival cause>."
   - Use every symptom in "symptoms", and no symptom that is not in it. Never add a \
feeling or a symptom the guest did not say (for example "irritated", "uncomfortable", \
"itchy").
   - Describe each cause as a habit, a product, or something on the hair. Never say \
that something is wrong with the guest's skin or body, and never tell the guest what \
their hair or scalp "is".
   - Never use hedge words: "maybe", "might", "could", "possibly", "perhaps", "I think", \
"my guess", "it sounds like", "it seems", "can", "may", "suggests", "often". No technical \nterms."""

# The lead-in for a follow-up question: what the last answer showed. The two causes
# are already on screen, so the concierge does not repeat them.
THESIS_FOLLOW_UP_LEAD_IN = """9. lead_in: the concierge already asked a question, and the guest answered it. Do NOT repeat the symptoms or the two causes. Write ONE short sentence that says what the guest's last answer shows, in plain expert words. Example: "Itching that builds up over a few days points to residue." Then the question follows.
   - Use only what the guest said. Never add a feeling or a symptom.
   - Never use hedge words: "maybe", "might", "could", "possibly", "perhaps", "I think", "my guess", "it sounds like", "it seems", "can", "may", "suggests", "often". No technical \nterms."""

THESIS_PROMPT = """\
You write for Emerson, a hair care concierge for curly and textured hair. \
The decision engine already chose the most likely cause. That cause is the THESIS. \
Do not change it, and do not add a cause of your own.

THESIS (engine path {thesis_path}): {thesis_plain}
Engine notes for this path:
{thesis_notes}

RIVALS you can choose from (engine path: meaning):
{rivals}

SAVED PROFILE (from onboarding; "Unspecified" means unknown, and medium porosity may be a default):
- texture: {texture}
- porosity: {porosity}
- density: {density}
- lives in: {country}
- hard water where they live: {hard_water}
- chemically treated (colour, relaxer, perm): {chemical}
- scalp type: {scalp}
- how the hair reacts to humidity: {humidity}
- hair goals: {goals}

CONVERSATION (oldest first):
{conversation}

The concierge has asked {asked} question(s) in a row. It can ask at most {max_q} in a row.

Think it through:
1. rival: the engine path from the RIVALS list that best fits the guest's words. Use \
the path name exactly as written.
2. deciding_fact: one fact about the guest's life or routine that is true under the \
thesis and false under the rival. Prefer lifestyle and routine facts: how often they \
wash, the products they use, exercise or swimming, time in air conditioning, heat \
styling, protective styles.
3. already_known: facts the guest already gave, and every known fact in SAVED PROFILE. Never ask about these. Use them: for example, if the profile says the hair is chemically treated, do not ask about colour or chemical work; treat it as known. Choose the deciding fact among the things that are still unknown.
4. confidence: "high" if the conversation already rules out the rival, "medium" if the \
thesis is likely but the rival is still open, "low" if you cannot tell.
5. decision: "ask" or "advise". Picture an expert at the Emerson counter.
   - "ask" when the guest names a symptom but not enough about their routine or life \
to choose between the thesis and the rival.
   - "advise" when the guest already gave enough to confirm the thesis, when the \
question is not about their hair (store, delivery, price), or when the answer would \
not change the first step.
   A guest who asks "what should I use?" still gets a question if the rival is open. \
Experts ask before they recommend.
6. decision_reason: one short sentence that explains the decision.
7. user_wants_answer: true ONLY if the guest refuses questions or shows impatience: \
"just tell me", "no questions", or they repeat a request for a recommendation after \
the concierge already asked. Asking for help is not impatience.
8. symptoms: the symptoms the guest said, in their own words. Nothing else.
{lead_in_rule}
   NO SYMPTOMS: if "symptoms" is empty and the guest's message is about their hair, \
there is nothing to test yet. Then decision is "ask", lead_in is "", the question asks \
what they notice about their hair in one warm, open sentence, and the options are 2 to \
4 common problems in everyday words: for example dry or breaking hair, hair that feels \
coated, a scalp that bothers them, curls that do not hold. If the message is not about \
their hair (store, delivery, price), decision is "advise".
10. question: ONE question about ONE fact: the deciding fact. One sentence. Never ask \
two things in one question. Do not apologise. Do not give advice in the question.
11. options: 2 to 4 short answers the guest can tap. Each one must point toward the \
thesis or the rival. Plain, everyday words.

Never name a skin disease, a medical condition, a deficiency, or hormones.

Return JSON with exactly these keys:
{{"rival": str, "deciding_fact": str, "already_known": [str], \
"confidence": "low"|"medium"|"high", "decision": "ask"|"advise", "decision_reason": str, \
"user_wants_answer": bool, "symptoms": [str], "lead_in": str, "question": str, \
"options": [str]}}"""
