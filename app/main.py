from fastapi import FastAPI
import os
from fastapi.middleware.cors import CORSMiddleware

from app.chat.search_route import router as search_router
from app.routine.quiz.route import router as orchestrator_router
from app.tracking.hair_events.route import router as events_router
from app.tracking.alerts.route import router as scenarios_router
from app.tracking.user.route import router as user_router
from app.tracking.telemetry.route import router as telemetry_router
from app.routine.recommendations.route import router as recommendations_router
from app.routine.email.route import router as routine_email_router
from app.chat.route import router as advisor_chat_router

app = FastAPI(title="Concierge API")

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include the router with the prefix

app.include_router(search_router, prefix="/search")
app.include_router(orchestrator_router, prefix="/orchestrator")
app.include_router(events_router, prefix="/api")
app.include_router(scenarios_router, prefix="/api/scenarios")
app.include_router(user_router, prefix="/api/user")
app.include_router(telemetry_router, prefix="/api/telemetry")
app.include_router(recommendations_router, prefix="/api")
app.include_router(routine_email_router, prefix="/api/routine")
app.include_router(advisor_chat_router, prefix="/api/advisor")

from app.routine.plans.runtime import install as install_plans
install_plans(app, enabled=os.getenv("PHASE1_ENABLED", "false").lower() == "true")

@app.get("/")
async def root():
    return {"message": "Hello from FastAPI!", "status": "active"}

@app.get("/health")
async def health_check():
    # The commit shows which deploy is live, so a test waits for the right one.
    return {"status": "healthy", "service": "concierge-api", "commit": os.getenv("RENDER_GIT_COMMIT", "")[:7]}

# Add this startup event to list all active routes in your terminal
@app.on_event("startup")
async def startup_event():
    # Supabase calls run in threads (asyncio.to_thread). The default pool size
    # depends on the CPU count the host reports. Set it so 50 users can wait on
    # the database at the same time on any Render plan.
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    workers = int(os.getenv("THREAD_POOL_SIZE", "50"))
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=workers))
    print(f"[Startup] cpu_count={os.cpu_count()} thread_pool_size={workers}")

    # The connection runs in a thread, so the app answers /health before it ends.
    from app.core.catalogue import warm_up
    asyncio.get_running_loop().run_in_executor(None, warm_up)

    print("\n--> REGISTERED ROUTES:")
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if path is not None:
            print(f"    {path} [{methods}]")
    print("----------------------\n")
