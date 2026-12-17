"""BhaiAI Desktop backend entrypoint (Phases 1-7 wired).

Run:  uv run uvicorn app.main:app --host 127.0.0.1 --port 8765
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    agent, chat, computer, conversations, health, models, providers, screen,
    settings as settings_api, system, tools, voice,
)
from app.config import Settings, settings as default_settings
from app.database.repository import Repository

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bhai-ai")


@asynccontextmanager
async def lifespan(app: FastAPI):
    repo = Repository()
    await repo.init()
    app.state.repo = repo
    app.state.settings = default_settings
    log.info("database ready at %s", default_settings.db_path)
    yield
    await repo.close()
    log.info("shutdown complete")


def create_app(cfg: Settings | None = None) -> FastAPI:
    cfg = cfg or default_settings
    app = FastAPI(title=cfg.app_name, version=cfg.version, lifespan=lifespan)
    app.state.settings = cfg
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:1420", "http://127.0.0.1:1420",   # Vite dev
            "tauri://localhost", "http://tauri.localhost",      # Tauri
        ],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(system.router, prefix="/api")
    app.include_router(settings_api.router, prefix="/api")
    app.include_router(providers.router, prefix="/api")
    app.include_router(conversations.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(models.router, prefix="/api")
    app.include_router(voice.router, prefix="/api")
    app.include_router(screen.router, prefix="/api")
    app.include_router(computer.router, prefix="/api")
    app.include_router(tools.router, prefix="/api")
    app.include_router(agent.router, prefix="/api")
    return app


app = create_app()
