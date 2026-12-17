"""Application configuration.

Paths follow the XDG basedir spec:
- Data / models:  ~/.local/share/bhai-ai/
- Config:         ~/.config/bhai-ai/
Secrets are NEVER stored here or in SQLite; see app/security/ (Phase 3+).
"""
from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings


def _xdg_data_home() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    return Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"


class Settings(BaseSettings):
    app_name: str = "BhaiAI Desktop"
    version: str = "0.1.0"
    host: str = "127.0.0.1"
    port: int = 8765

    data_dir: Path = _xdg_data_home() / "bhai-ai"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = ""
    request_timeout_s: float = 120.0

    model_config = {"env_prefix": "BHAI_"}

    @property
    def db_path(self) -> Path:
        return self.data_dir / "bhai.db"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def database_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.db_path}"


settings = Settings()
