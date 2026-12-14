"""What the two detectors read (app/chat/tools/detect_signals/).

The signal detector reads the label definitions, which the loop model reads
too, so the detector and the model use the same words.
"""

# --- The signal detector (app/chat/tools/detect_signals/signal_detector.py) ---

SIGNAL_DETECTION_PROMPT = """\
Role: You are an expert Hair Health Analyst. Your goal is to map user complaints to specific hair health "Signals" with high precision.

Detection Instructions:
Analyze the conversation and identify ALL Signals that apply. Multiple signals can be active at the same time. If the user's description is vague or doesn't fit any signal, set all to false.
Use high precision. Everyday symptoms often have several causes; do not infer a diagnosis from a symptom that is not specific to it.

Signal Definitions:

absorption_blocked: Persistent moisture loss despite conditioning, after the user has already cleansed. Flag only when the user clearly says moisture will not stay in or products physically bead/repel despite clean hair. "Products don't work", dryness, slow drying, roughness, or "products sit on top" alone are not enough; low porosity can explain slow absorption without buildup or damage.
  Example phrases: "my hair repels water even after washing", "moisture will not stay in after I clarify and deep condition", "water beads up on my clean hair"
  DO NOT flag for: general dryness, products not performing, loss of definition, slow drying, or low porosity symptoms without explicit persistent moisture loss or repelling.

hold_loss: Curls falling limp, styles not lasting, or hair losing shape and definition over time. Focuses on structure, elasticity, and style longevity.
  Example phrases: "curls drop by noon", "no definition", "styles don't last", "hair goes flat", "loses shape fast", "no hold", "mushy", "limp", "my curls lose definition quickly", "my curls frizz a few hours after wash day", "curls frizz quickly", "curls lose definition quickly especially at the ends", "curls don't clump properly", "styling gel doesn't define my curls for long", "I don't feel or see much of a cast after styling", "after day 2 or day 3 my curls look messy", "curls look frizzy in the morning", "curls frizz after diffusing", "wash day results only last a few days"
  DO NOT flag for: anything degrading over time other than the curl itself. What must get worse is the SHAPE, DEFINITION, VOLUME, or HOLD of the curl. A day count alone is not enough: "by day 3 it is dry" is absorption_blocked, "by day 3 my scalp hurts" is scalp_sensitivity, and neither is hold_loss. Also do not flag frizz in one area while the style holds: "my wash and go lasts a week but I get frizz at the back top" is not hold_loss, because the style lasted. Ask one question before you flag: did the curl lose its shape? If the user says the style lasted, or names a problem that is not the curl shape, do not flag.

breakage_active: Evidence of snapping, excessive shedding, thinning, or weak strands. Focuses on physical integrity and structural damage to the hair shaft.
  Example phrases: "hair keeps snapping", "lots of short pieces", "breaking off", "split ends everywhere", "hair feels weak", "snaps when I detangle", "shedding a lot", "hairfall", "hair loss", "my hair isn't growing", "curls are thinning", "major hair fall when I brush my curls", "hair loss when detangling", "curls are weak or limp"
  DO NOT flag for: "brittle" used alone without corroborating evidence of snapping, shedding, or visible short hairs. Brittle from dryness belongs to absorption_blocked, not breakage_active.

buildup_present: Clear evidence of product or sebum residue: hair/scalp feels heavy, greasy, dull, gunky, or has residue that remains after an ordinary wash. Do not infer buildup from dryness, rough ends, slow absorption, products not working, or loss of moisture alone.
  Example phrases: "hair feels heavy and greasy", "product won't wash out", "dull and weighed down", "residue on scalp", "hair looks dirty fast", "gunky", "hair feels oily", "scalp feels coated with product"

coated_feel: A specific waxy, plastic-like, sticky, or filmy layer on the strand, often from product residue. Do not infer a coating from dryness, roughness, poor moisture retention, or failed absorption without a tactile coated/waxy symptom.
  Example phrases: "waxy feeling", "hair feels coated", "plastic-like texture", "filmy", "silicone buildup", "greasy but not moisturised", "hair feels sticky and waxy"

scalp_sensitivity: Scalp is irritated, itchy, tender, flaky, or reactive — due to sensitivity, dryness, or an adverse reaction to a product, NOT from product buildup. Focuses on scalp comfort and barrier health rather than buildup removal.
  Example phrases: "my scalp is itchy", "flaky scalp", "scalp irritation", "scalp is sensitive", "scalp hurts", "tender scalp after styling", "scalp reacts to products", "my child has a sensitive scalp", "scalp dryness", "scalp is inflamed", "scalp burns", "scalp feels sore", "dandruff", "itchy after washing", "scalp feels irritated by my conditioner"

clarified_recently: The guest reports already using a clarifying, detox, or deep-cleansing shampoo and the current issue remains. Understand equivalent descriptions; do not require a specific phrase or the word "clarified". A clarifying wash removes product and sebum residue.

chelated_recently: The guest reports already using a chelating shampoo or a hard-water wash and the current issue remains. A chelating wash removes mineral deposits. Do not set this for a clarifying or detox wash.

mineral_buildup: Clear evidence points specifically to mineral deposits from hard water or pool water. Do not infer minerals from dryness, roughness, or where the guest lives alone.

Conversation:
{conversation}

Return JSON with boolean keys for every signal above, plus confidence_score (0 to 1) and evidence_quote (string). Include clarified_recently and chelated_recently even when false."""

SIGNAL_FALLBACK_PROMPT = """\
Role: You are an expert Hair Health Analyst.

The user's message didn't clearly match any standard signal patterns. Your job is to reason about what their description *implies* about their hair or scalp health — even if they never used signal vocabulary.

Ask yourself: what situation is this person describing? What does that situation logically suggest about the state of their hair or scalp?

Signals to reason against:

absorption_blocked: Persistent moisture loss or physical repelling despite clean hair and conditioning.
  Implied by: water beading on clean hair or moisture not staying in despite cleansing and conditioning. NOT implied by: products sitting on top alone, general dryness, low porosity, climate, heat, or products performing poorly.

hold_loss: Curls or styles lose shape and definition over time.
  Implied by: styles not lasting through the day, results deteriorating between wash days, curls that start defined but don't stay that way.

breakage_active: Physical damage — snapping, shedding, or thinning strands.
  Implied by: noticing short hairs, hair accumulating in brushes or drains, perceiving hair as thinner or weaker than before.

buildup_present: Scalp or strands blocked by old product or sebum.
  Implied by: clear residue, greasy/heavy hair, or hair that looks or feels unclean quickly. Persistent dryness or products that have stopped performing do not establish buildup on their own.

coated_feel: A waxy or filmy layer on the strand blocking moisture.
  Implied by: explicit waxy, sticky, plastic-like, or filmy feel. Dryness or products no longer behaving as expected do not establish a coating on their own.

clarified_recently: The guest describes having already done a clarifying, detox, or deep-cleansing wash while the current problem persisted. Do not infer it from a question about whether to wash.

chelated_recently: The guest describes having already done a chelating or hard-water wash while the current problem persisted. Do not infer it from a clarifying wash or from a question.

mineral_buildup: The guest explicitly describes hard-water/mineral deposits or pool minerals affecting the hair. Do not infer it from dryness, roughness, or location alone.

scalp_sensitivity: Scalp is irritated or reactive — not from buildup but from sensitivity or adverse reaction.
  Implied by: scalp discomfort, itching, or flaking after product use; mention of a sensitive or reactive scalp; child or gentle-care context where scalp is the concern; scalp soreness that is not linked to heavy product use.

Only flag a signal if you can reason a clear path from what the user said to what the signal describes. If nothing can be reasonably inferred, set all to false and reflect that in a low confidence score.

User's message:
{conversation}

Return JSON with boolean keys for every signal and context fact above, plus confidence_score (0 to 1) and evidence_quote (string). Include clarified_recently and chelated_recently even when false."""

# Added after either prompt: the guest's words behind each label, one quote for
# each label (docs/REBUILD_PLAN.md, section 5.6). A quote is not a condition for
# a label, because that would change the labels that the fixed plan uses.
SIGNAL_QUOTES_FORMAT = """

Also return "quotes": an object with one entry for each signal or context fact that you set to true. The value is the customer's exact words that show it, copied word for word. Quote the CUSTOMER only, never the assistant."""

# Added only when the concierge already knows something about the guest. The
# fixed plan never adds it, so its labels stay as they were.
SIGNAL_KNOWN_FORMAT = """

What the concierge already knows about this customer:
{known}

If the customer's words above say that a signal in this list is no longer true, also return "corrections": an object with that signal name and the customer's exact words. A known signal that the conversation does not mention is not a correction."""

# --- The intent detector (app/chat/tools/detect_signals/intent_detector.py) ---

# 14 December 2026: the last key was "reasoning", a paragraph that explained the
# five labels. The code threw it away, and the paragraph was most of the answer.
# In 14 of 21 logged turns, this detector finished after the signal detector,
# and the turn waits for both. The paragraph was removed.
INTENT_PROMPT = """\
Role: You are an expert conversation analyst for a hair care concierge service.

Analyse the conversation below and classify the user's current engagement state across five dimensions.
Be honest — if signals are mixed or unclear, reflect that in lower clarity scores.

Dimensions to detect:

journey_state: Where is the user in their journey?
  - discovering    : Exploring broadly, no specific concern yet. "I want to learn more about my hair."
  - diagnosing     : Describing a specific problem, seeking root cause. "My hair keeps breaking off."
  - evaluating     : Comparing options or weighing a recommendation. "Should I use X or Y?"
  - conversion_ready : Ready to buy, asking for a direct recommendation. "What should I get?"
  - reassurance    : Seeking validation that their approach is right, OR expressing satisfaction with current results and wanting confirmation to continue. "I've tried everything, nothing works." OR "My routine is working well, am I on the right track?"
  - post_purchase  : Already bought a specific product and asking how to use it or what to expect from it. Must involve a direct usage question about a product they mention acquiring. "I got the product, now what?" NOT for general satisfaction with a routine that is working.
  - troubleshooting: Routine failed or produced unexpected results. "I followed the routine and it made it worse."

intent_clarity: How clear is the user about what they want?
  - low    : Vague, unfocused, or emotionally driven message
  - medium : Some clarity but still exploring or uncertain
  - high   : Direct, specific, actionable question

confidence_level: How confident does the user feel about their hair knowledge?
  - certain     : Assured language, knows their hair well
  - unsure      : Hesitant, asking basic questions, qualifying statements
  - overwhelmed : Expressed confusion, too many problems at once, defeated tone

friction_score: How much resistance or difficulty is the user experiencing?
  - low      : Smooth engagement, open to suggestions
  - moderate : Some hesitation, mild pushback, or unanswered questions
  - high     : Repeated confusion, resistance, frustration, feeling unheard, OR an explicit request to simplify — e.g. "too many steps", "I want something simple", "I cannot deal with complicated", "just tell me what to do"

emotional_state: What is the user's predominant emotional tone?
  - frustrated : Expressing annoyance, disappointment, or repeated failure
  - hopeful    : Optimistic, looking for a solution they believe exists
  - neutral    : Matter-of-fact, no strong emotional signal
  - fatigued   : Tired of trying, low energy, resigned tone

Return a JSON object with keys: journey_state, intent_clarity, confidence_level, friction_score, emotional_state.

Conversation:
{conversation}"""
