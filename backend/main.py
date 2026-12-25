"""FastAPI application entrypoint for Dellivery NDR Rescue."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api import chat_routes, eval_hooks, ops_routes
from backend.db.database import get_connection, init_db
from backend.db.repository import NDRRepository

load_dotenv()


def create_app(db_path: str | None = None) -> FastAPI:
    conn = get_connection(db_path)
    init_db(conn)
    repo = NDRRepository(conn)

    def _get_repo() -> NDRRepository:
        return repo

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        poll_task = None
        if os.getenv("TMS_API_KEY", "").strip():
            interval = max(15, int(os.getenv("POLL_INTERVAL_SECONDS", "60")))

            async def _bg_poll() -> None:
                while True:
                    try:
                        await ops_routes.sync_ndrs(limit=50, repo=repo)
                    except Exception:
                        pass
                    await asyncio.sleep(interval)

            poll_task = asyncio.create_task(_bg_poll())
        try:
            yield
        finally:
            if poll_task is not None:
                poll_task.cancel()
            conn.close()

    app = FastAPI(title="Dellivery NDR Rescue", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.dependency_overrides[eval_hooks.get_repo] = _get_repo
    app.dependency_overrides[ops_routes.get_repo] = _get_repo
    app.dependency_overrides[chat_routes.get_repo] = _get_repo

    app.include_router(eval_hooks.router)
    app.include_router(ops_routes.router)
    app.include_router(chat_routes.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    dist_dir = Path("frontend/dist")
    if dist_dir.exists():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="frontend")

    return app


app = create_app()
