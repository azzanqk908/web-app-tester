"""FastAPI app entry point."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import applications, chat, db, jobs, worker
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
app.include_router(applications.router)
app.include_router(jobs.router)
app.include_router(chat.router)


@app.get("/api/health")
def health():
    return {"ok": True, "version": app.version}
