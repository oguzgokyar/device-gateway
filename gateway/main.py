"""device-gateway FastAPI uygulaması (Faz 0: sağlık ucu + hub iskeleti)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI

from gateway import __version__
from gateway.config import Settings, get_settings
from gateway.hub.agent_hub import AgentHub
from gateway.hub.protocol import PROTO_VERSION


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    hub = AgentHub(command_timeout_s=cfg.command_timeout_s)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Faz 1: liveness görevi burada başlatılacak (gateway/hub/liveness.py)
        yield

    app = FastAPI(title="device-gateway", version=__version__, lifespan=lifespan)
    app.state.settings = cfg
    app.state.hub = hub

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
