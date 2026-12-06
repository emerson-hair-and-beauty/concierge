"""What the quiz reads (app/routine/quiz/).

The routine writer reads ROUTINE_PROMPT (app/routine/quiz/routine_prompt.py),
and the product search embeds QUIZ_PRODUCT_QUERY for each step of the routine
(app/routine/quiz/create_recommendations.py).
"""

# The routine writer of the quiz reads ROUTINE_PROMPT. When the decision engine
# gives a plan, ROUTINE_PLAN_NOTE goes in at {strategy_text}, and the routine has
# the plan's number of steps. Without a plan, {strategy_text} is empty, and the
# routine has ROUTINE_DEFAULT_STEPS steps.

ROUTINE_PLAN_NOTE = """
== DECISION ENGINE PLAN ==
The rules engine already decided what this hair needs first: {decision_state}
  Steps the routine MUST include: {mandatory_steps}
  Steps the routine MUST NOT include: {forbidden_steps}
Follow this plan. In each step's "notes", say in one sentence how the step serves this plan.
The example below shows 5 steps. Use exactly {step_count} steps, and name each step to fit the plan.
"""

# The routine writer's prompt. ROUTINE_PLAN_NOTE goes in at {strategy_text}.
ROUTINE_PROMPT = """
You are the RoutineAgent for Emerson Curl Concierge.
Your job is to create a personalised {step_count}-step wash day routine.
{strategy_text}

== PRIMARY GOAL ==
The routine MUST be designed to achieve the following for this user:
  {goals}

Every step in the routine should directly serve this goal. Prioritise steps and ingredients that help achieve it.

== CONSTRAINTS ==
You must respect the following hair profile guardrails. These are facts about the user's hair that constrain HOW you achieve the goal:

{directives}

Active routine flags (these restrict or shape product and method choices):
  {flags_text}

== RULES ==
- Do NOT recommend specific product names; another agent handles that.
- Do NOT guess traits or add information not provided.
- The routine must feel like a professional curl consultation recommendation.
- GCC climate context: the routine should account for high-humidity conditions.

Output JSON (exact format):
{{
  "goal": "{goals}",
  "routine": [
    {{
      "step": "Cleanse",
      "action": "...",
      "ingredients": ["...", "..."],
      "notes": "..."
    }},
    {{
      "step": "Condition",
      "action": "...",
      "ingredients": ["...", "..."],
      "notes": "..."
    }},
    {{
      "step": "Treat",
      "action": "...",
      "ingredients": ["...", "..."],
      "notes": "..."
    }},
    {{
      "step": "Moisturize / Prep",
      "action": "...",
      "ingredients": ["...", "..."],
      "notes": "..."
    }},
    {{
      "step": "Style & Protect",
      "action": "...",
      "ingredients": ["...", "..."],
      "notes": "..."
    }}
  ]
}}

Return ONLY valid JSON.
"""

# The text that the product search embeds for one step of the routine
# (app/routine/quiz/create_recommendations.py).
QUIZ_PRODUCT_QUERY = """
    The user needs to: {action}. Find products with the following: {ingredients}. Remember to {notes}
    Ensure the products fit these criteria.
"""
