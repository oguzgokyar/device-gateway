"""device-gateway FastAPI uygulaması."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from gateway import __version__
from gateway.api.admin import router as admin_router
from gateway.api.agent_setup import router as agent_setup_router
from gateway.api.events import EventBus
from gateway.api.v1 import router as v1_router
from gateway.config import Settings, get_settings, resolve_app_commit
from gateway.devices.leases import LeaseManager
from gateway.devices.tasks import TaskManager
from gateway.hub.agent_hub import AgentHub
from gateway.hub.liveness import liveness_loop
from gateway.hub.protocol import PROTO_VERSION
from gateway.hub.ws_endpoint import router as agent_ws_router
from gateway.skills.echo import EchoSkill
from gateway.skills.mt5 import MT5Skill
from gateway.skills.registry import SkillRegistry
from gateway.storage.db import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    db_path = ":memory:" if cfg.data_dir == ":memory:" else str(Path(cfg.data_dir) / "gateway.db")
    db = Database(db_path)
    hub = AgentHub(command_timeout_s=cfg.command_timeout_s)
    leases = LeaseManager(db)
    events = EventBus(db)

    skills = SkillRegistry()
    skills.register(EchoSkill())
    skills.register(MT5Skill(allow_live_orders=cfg.allow_live_orders))

    tasks = TaskManager(db, hub, skills, events)

    def _on_liveness_tick() -> None:
        for exp in leases.purge_expired():
            events.publish("lease.expired", exp, client_id=exp["client_id"])

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.mark_all_offline()
        db.mark_running_tasks_failed_restart()
        task = asyncio.create_task(
            liveness_loop(
                hub,
                db,
                ping_interval_s=cfg.ping_interval_s,
                liveness_timeout_s=cfg.liveness_timeout_s,
                on_tick=_on_liveness_tick,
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
    app.state.leases = leases
    app.state.events = events
    app.state.skills = skills
    app.state.tasks = tasks

    app.include_router(agent_ws_router)
    app.include_router(agent_setup_router)
    app.include_router(admin_router)
    app.include_router(v1_router)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {
            "status": "ok",
            "version": __version__,
            "commit": resolve_app_commit(cfg),
            "proto": PROTO_VERSION,
            "devices_online": len(hub.list_agents()),
            "skills": skills.names(),
            "time": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }

    web_dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    index_html = web_dist / "index.html"
    if web_dist.is_dir() and index_html.is_file():
        for spa_path in ("/devices", "/setup", "/screen", "/accounts", "/api", "/audit", "/settings"):
            @app.get(spa_path, include_in_schema=False)
            async def _spa_page() -> FileResponse:
                return FileResponse(str(index_html))

        app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="web")

    return app


app = create_app()
