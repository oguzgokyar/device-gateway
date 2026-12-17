"""device-gateway FastAPI uygulaması."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI

from gateway import __version__
from gateway.api.agent_setup import router as agent_setup_router
from gateway.config import Settings, get_settings
from gateway.hub.agent_hub import AgentHub
from gateway.hub.liveness import liveness_loop
from gateway.hub.protocol import PROTO_VERSION
from gateway.hub.ws_endpoint import router as agent_ws_router
from gateway.storage.db import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    db_path = ":memory:" if cfg.data_dir == ":memory:" else str(Path(cfg.data_dir) / "gateway.db")
    db = Database(db_path)
    hub = AgentHub(command_timeout_s=cfg.command_timeout_s)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.mark_all_offline()
        task = asyncio.create_task(
            liveness_loop(
                hub,
                db,
                ping_interval_s=cfg.ping_interval_s,
                liveness_timeout_s=cfg.liveness_timeout_s,
            )
        )
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            db.close()

    app = FastAPI(title="device-gateway", version=__version__, lifespan=lifespan)
    app.state.settings = cfg
    app.state.db = db
    app.state.hub = hub

    app.include_router(agent_ws_router)
    app.include_router(agent_setup_router)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {
            "status": "ok",
            "version": __version__,
            "proto": PROTO_VERSION,
            "devices_online": len(hub.list_agents()),
            "time": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }

    return app


app = create_app()
