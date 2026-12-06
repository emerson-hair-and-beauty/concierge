"""The routine writer of the quiz: fill in its prompt, and stream the routine.

The prompt texts are in app/core/behaviour/prompts/quiz.py (ROUTINE_PROMPT,
ROUTINE_PLAN_NOTE), and the default number of steps is in
app/core/behaviour/limits.py (ROUTINE_DEFAULT_STEPS).
"""
from app.core.behaviour.limits import ROUTINE_DEFAULT_STEPS
from app.core.behaviour.prompts.quiz import ROUTINE_PLAN_NOTE, ROUTINE_PROMPT
from app.core.llm import stream_text


def routine_prompt(advice: dict) -> str:
    """
    Build a RoutineAgent prompt from the collated advice object.

    advice: {
        "goals": "Long-lasting definition, Frizz control",  ← primary objective
        "directives": { texture: "...", density: "...", ... },  ← guardrails
        "routine_flags": { texture: [...], density: [...], ... }
    }
    """
    goals = advice.get("goals", "General curl health")
    directives = advice.get("directives", {})
    routine_flags = advice.get("routine_flags", {})

    # Flatten flags into a readable list
    all_flags = []
    for flag_list in routine_flags.values():
        all_flags.extend(flag_list)
    flags_text = ", ".join(sorted(set(all_flags))) if all_flags else "standard_care"

    # Decision engine output (optional). It sets the main need, the step
    # count, and the steps the routine must include or leave out.
    strategy = advice.get("strategy")
    step_count = ROUTINE_DEFAULT_STEPS
    strategy_text = ""
    if strategy is not None:
        rc = strategy.routine_constraints
        step_count = rc.step_count_target
        strategy_text = ROUTINE_PLAN_NOTE.format(
            decision_state=strategy.decision_state,
            mandatory_steps=", ".join(rc.mandatory_steps) or "none",
            forbidden_steps=", ".join(rc.forbidden_steps) or "none",
            step_count=step_count,
        )

    prompt = ROUTINE_PROMPT.format(
        step_count=step_count, strategy_text=strategy_text, goals=goals, directives=directives, flags_text=flags_text,
    )
    print(prompt)
    return prompt


async def generateRoutine(advice: dict):
    prompt = routine_prompt(advice)

    full_text = ""
    async for chunk in stream_text(prompt):
        yield chunk
        if chunk["type"] == "content":
            full_text += chunk["content"]
    
    # We don't return here anymore, we yield chunks. 
    # The caller (orchestrator) will need the final full_text to parse JSON and proceed.
    # We can yield a special chunk at the end or the caller can accumulate.
    # To keep it simple, after the loop finishes, the caller has the full text if they accumulated it.
