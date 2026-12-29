import asyncio
import json
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.core.behaviour.switches import ROUTINE_EMAIL_ENABLED, TELEMETRY_ENABLED
from app.routine.email.models import validate_customer_email
from app.routine.email.renderer import format_profile_line, payload_from_quiz_routine
from app.routine.email.sender import send_routine_email_in_background
from app.routine.quiz.models import OrchestratorInput
from app.tracking.telemetry.attribution import build_product_shown_rows
from app.tracking.telemetry.store import save_commerce_events
from app.tracking.telemetry.team_alerts import notify_quiz_routine_in_background

router = APIRouter(tags=["orchestrator"])
_background_tasks: set = set()


async def _stream_orchestrator_with_telemetry(
    input_data: OrchestratorInput,
    gen: AsyncGenerator[str, None],
    *,
    record_telemetry: bool,
    email_routine_enabled: bool,
) -> AsyncGenerator[str, None]:
    run_id = str(uuid.uuid4())
    had_error = False
    completed = False
    decision_state: Optional[str] = None
    step_names: List[str] = []
    raw_steps: List[Dict[str, Any]] = []
    shown_cards: List[Dict[str, Any]] = []
    seen_product_ids: set = set()

    want_parse = record_telemetry or (email_routine_enabled and bool(input_data.email))

    async for line in gen:
        if want_parse:
            try:
                event = json.loads(line)
                kind = event.get("type")
                if kind == "error":
                    had_error = True
                elif kind == "token_summary":
                    completed = True
                elif kind == "strategy" and isinstance(event.get("content"), dict):
                    decision_state = event["content"].get("decision_state")
                elif kind == "product_recommendation":
                    step_obj = event.get("content") or {}
                    if isinstance(step_obj, dict):
                        raw_steps.append(step_obj)
                    step_label = str(step_obj.get("action") or step_obj.get("step") or "").strip()
                    if step_label:
                        step_names.append(step_label)
                    for prod in step_obj.get("products") or []:
                        if not isinstance(prod, dict):
                            continue
                        meta = prod.get("metadata") if isinstance(prod.get("metadata"), dict) else {}
                        pid = str(prod.get("id") or meta.get("sku") or "").strip()
                        pname = str(meta.get("name") or prod.get("name") or "").strip()
                        if pid and pid not in seen_product_ids:
                            seen_product_ids.add(pid)
                            shown_cards.append({
                                "id": pid,
                                "name": pname or pid,
                                "category": meta.get("category"),
                                "brand": meta.get("brand"),
                                "routine_step": step_label,
                            })
            except Exception:
                pass
        yield line

    if completed and not had_error:
        if record_telemetry:
            if shown_cards:
                rows = build_product_shown_rows(
                    shown_cards,
                    user_id=input_data.user_id or "anonymous",
                    session_id=f"quiz-{run_id}",
                    execution_id=run_id,
                    surface="quiz",
                )
                save_task = asyncio.create_task(asyncio.to_thread(save_commerce_events, rows))
                _background_tasks.add(save_task)
                save_task.add_done_callback(_background_tasks.discard)

            notify_quiz_routine_in_background(
                user_id=input_data.user_id,
                location=input_data.location,
                texture=input_data.texture,
                density=input_data.density,
                porosity=input_data.porosity or input_data.moisture_behaviour,
                concerns=list(input_data.concerns or []),
                goals=list(input_data.hair_goals or []),
                decision_state=decision_state,
                step_names=step_names,
                product_names=[str(c["name"]) for c in shown_cards if c.get("name")],
                run_id=run_id,
            )

        if email_routine_enabled and input_data.email and raw_steps:
            try:
                clean_email = validate_customer_email(input_data.email)
                email_payload = payload_from_quiz_routine(
                    email=clean_email,
                    routine_data={
                        "decision_state": decision_state,
                        "routine": raw_steps,
                    },
                    first_name=input_data.first_name,
                    user_id=input_data.user_id,
                    session_id=f"quiz-{run_id}",
                    execution_id=run_id,
                    profile_summary=format_profile_line(
                        texture=input_data.texture,
                        porosity=input_data.porosity or input_data.moisture_behaviour,
                        density=input_data.density,
                    ),
                    surface="quiz",
                )
                send_routine_email_in_background(email_payload)
            except ValueError as err:
                print(f"[RoutineEmail] Skipped invalid quiz email: {err}")


@router.post("/run-orchestrator")
async def run_orchestrator_endpoint(input_data: OrchestratorInput):
    try:
        from app.routine.quiz.generator import orchestrator
        return StreamingResponse(
            _stream_orchestrator_with_telemetry(
                input_data,
                orchestrator(input_data),
                record_telemetry=TELEMETRY_ENABLED,
                email_routine_enabled=ROUTINE_EMAIL_ENABLED,
            ),
            media_type="text/plain",
        )
    except Exception as e:
        return {"error": "orchestrator backend failed to start", "detail": str(e)}


@router.get("/routine/{user_id}")
async def get_routine_endpoint(user_id: str):
    """
    Get the most recent routine for a user.
    """
    try:
        from app.core.database import get_db
        db = get_db()
        routine = db.get_active_routine(user_id)

        if not routine:
            # Return empty object if no routine found (not 404, to simplify frontend logic)
            return {"routine": None, "message": "No routine found"}

        return routine
    except Exception as e:
        return {"error": "Failed to retrieve routine", "detail": str(e)}
