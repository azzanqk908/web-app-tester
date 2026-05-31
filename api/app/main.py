"""FastAPI app entry point."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from . import applications, chat, db, jobs, worker
from .auth import require_access
from .cleanup import retention_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    worker.configure(asyncio.get_running_loop())
    await worker.resume_unfinished_jobs()
    retention_task = asyncio.create_task(retention_loop())
    try:
        yield
    finally:
        retention_task.cancel()
        try:
            await retention_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="web-app-tester", version="0.1.0", lifespan=lifespan)

# One consistent gate across the whole API surface. Applied at include time so
# no route — read or write — can be added later without it. `/api/health`
# stays open below for the container healthcheck.
_guard = [Depends(require_access)]
app.include_router(applications.router, dependencies=_guard)
app.include_router(jobs.router, dependencies=_guard)
app.include_router(chat.router, dependencies=_guard)


@app.get("/api/health")
def health():
    return {"ok": True, "version": app.version}
