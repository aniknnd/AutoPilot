"""ModelManager: catalog status, verified resumable downloads, registry.

State per model is derived from disk (files present + sizes) plus the
in-memory task table for downloading/failed.  A successful download
records ``{files: {name: sha256}, installed_at}`` per model in
``<models_dir>/registry.json``.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from app.models.downloader import download_file
from app.models.registry import CATALOG, ModelSpec, get_spec
from app.models.verifier import sha256_file

log = logging.getLogger("bhai-ai.models")

ProgressCallback = Callable[[dict[str, Any]], Any]


class ModelManager:
    def __init__(
        self,
        models_dir: str | Path,
        on_progress: ProgressCallback | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
    ):
        self.models_dir = Path(models_dir)
        self.on_progress = on_progress
        self._http_client = http_client  # injectable for MockTransport tests
        self._tasks: dict[str, asyncio.Task] = {}
        self._progress: dict[str, dict[str, Any]] = {}
        self._errors: dict[str, str] = {}

    # -- paths / registry -------------------------------------------------
    def dest_dir(self, spec: ModelSpec) -> Path:
        return self.models_dir / spec.dest

    def _registry_path(self) -> Path:
        return self.models_dir / "registry.json"

    def _load_registry(self) -> dict[str, Any]:
        p = self._registry_path()
        if not p.exists():
            return {}
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            log.warning("corrupt registry.json — treating as empty")
            return {}

    def _save_registry(self, data: dict[str, Any]) -> None:
        self.models_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._registry_path().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self._registry_path())

    # -- catalog / status -------------------------------------------------
    def catalog(self) -> list[dict[str, Any]]:
        return [spec.to_dict() for spec in CATALOG.values()]

    def is_installed(self, model_id: str) -> bool:
        return self.status(model_id)["state"] == "installed"

    def status(self, model_id: str) -> dict[str, Any]:
        spec = get_spec(model_id)
        dest = self.dest_dir(spec)
        downloaded = 0
        present = 0
        for f in spec.files:
            fp = dest / f.name
            part = Path(str(fp) + ".part")
            if fp.exists():
                size = fp.stat().st_size
                downloaded += size
                if not f.size or size == f.size:
                    present += 1
            elif part.exists():
                downloaded += part.stat().st_size

        task = self._tasks.get(model_id)
        if task is not None and not task.done():
            state = "downloading"
        elif present == len(spec.files):
            state = "installed"
        elif downloaded > 0:
            state = "partial"
        elif model_id in self._errors and not task:
            state = "failed"
        elif model_id in self._errors:
            state = "failed"
        else:
            state = "missing"

        out: dict[str, Any] = {
            "model_id": model_id,
            "state": state,
            "downloaded_bytes": downloaded,
            "total_bytes": spec.total_bytes,
            "error": self._errors.get(model_id),
            "dest": str(dest),
        }
        if state == "downloading" and model_id in self._progress:
            out["progress"] = dict(self._progress[model_id])
        return out

    def status_all(self) -> dict[str, dict[str, Any]]:
        return {mid: self.status(mid) for mid in CATALOG}

    def downloads_snapshot(self) -> dict[str, dict[str, Any]]:
        return {mid: dict(p) for mid, p in self._progress.items()
                if (t := self._tasks.get(mid)) is not None and not t.done()}

    # -- download ---------------------------------------------------------
    def _headers_for(self, spec: ModelSpec) -> dict[str, str]:
        token = os.environ.get("HF_TOKEN", "")
        if spec.gated and not token:
            raise RuntimeError(
                f"model {spec.id!r} is gated on Hugging Face: set HF_TOKEN "
                "to a token granted access to the repo, then retry")
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def _emit(self, payload: dict[str, Any]) -> None:
        if self.on_progress is None:
            return
        try:
            result = self.on_progress(payload)
            if inspect.isawaitable(result):
                await result
        except Exception:
            log.exception("on_progress callback failed")

    def start(self, model_id: str) -> asyncio.Task:
        """Start a background download task (prevents concurrent duplicates)."""
        spec = get_spec(model_id)  # KeyError -> caller maps to 404
        headers = self._headers_for(spec)  # RuntimeError -> gated, before task
        existing = self._tasks.get(model_id)
        if existing is not None and not existing.done():
            raise RuntimeError(f"download already in progress for {model_id!r}")
        task = asyncio.create_task(self._download(spec, headers))
        self._tasks[model_id] = task
        return task

    async def download(self, model_id: str) -> dict[str, Any]:
        """Awaitable download (used directly in tests/CLI)."""
        spec = get_spec(model_id)
        headers = self._headers_for(spec)
        existing = self._tasks.get(model_id)
        if existing is not None and not existing.done():
            raise RuntimeError(f"download already in progress for {model_id!r}")
        return await self._download(spec, headers)

    async def _download(self, spec: ModelSpec, headers: dict[str, str]) -> dict[str, Any]:
        dest = self.dest_dir(spec)
        dest.mkdir(parents=True, exist_ok=True)
        self._errors.pop(spec.id, None)
        overall_done = 0
        hashes: dict[str, str] = {}
        try:
            for f in spec.files:
                fp = dest / f.name
                if fp.exists() and (not f.size or fp.stat().st_size == f.size):
                    if f.sha256:
                        from app.models.verifier import verify_file

                        try:
                            hashes[f.name] = verify_file(fp, f.sha256)
                            overall_done += fp.stat().st_size
                            continue
                        except ValueError:
                            log.warning("%s: existing %s failed sha256 — re-downloading",
                                        spec.id, f.name)
                    else:
                        hashes[f.name] = sha256_file(fp)
                        overall_done += fp.stat().st_size
                        continue

                async def _prog(downloaded: int, total: int, _f=f, _done=overall_done):
                    payload = {
                        "model_id": spec.id,
                        "file": _f.name,
                        "downloaded": downloaded,
                        "total": total,
                        "overall_downloaded": _done + downloaded,
                        "overall_total": spec.total_bytes,
                    }
                    self._progress[spec.id] = payload
                    await self._emit(payload)

                await download_file(
                    f.url, fp,
                    expected_sha256=f.sha256,
                    expected_size=f.size,
                    model_id=spec.id,
                    headers=headers,
                    on_progress=_prog,
                    client=self._http_client,
                )
                hashes[f.name] = f.sha256 or sha256_file(fp)
                overall_done += f.size or fp.stat().st_size
        except asyncio.CancelledError:
            self._errors[spec.id] = "cancelled"
            self._progress.pop(spec.id, None)
            raise
        except Exception as exc:
            self._errors[spec.id] = str(exc)
            self._progress.pop(spec.id, None)
            log.error("download failed for %s: %s", spec.id, exc)
            raise

        registry = self._load_registry()
        registry[spec.id] = {
            "files": hashes,
            "installed_at": datetime.now(timezone.utc).isoformat(),
        }
        self._save_registry(registry)
        self._progress.pop(spec.id, None)
        return self.status(spec.id)

    def cancel(self, model_id: str) -> bool:
        task = self._tasks.get(model_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    # -- remove -----------------------------------------------------------
    def remove(self, model_id: str) -> bool:
        spec = get_spec(model_id)
        task = self._tasks.get(model_id)
        if task is not None and not task.done():
            task.cancel()
        dest = self.dest_dir(spec)
        removed = dest.exists()
        if removed:
            shutil.rmtree(dest, ignore_errors=True)
        # also clear any stray .part files inside parent sub-tree leftovers
        registry = self._load_registry()
        if model_id in registry:
            del registry[model_id]
            self._save_registry(registry)
            removed = True
        self._errors.pop(model_id, None)
        self._progress.pop(model_id, None)
        self._tasks.pop(model_id, None)
        return removed


_manager: ModelManager | None = None
_managers_by_dir: dict[str, ModelManager] = {}


def get_manager(models_dir: str | Path | None = None) -> ModelManager:
    """Singleton ModelManager bound to settings.models_dir (overrideable)."""
    global _manager
    if models_dir is None:
        if _manager is None:
            from app.config import settings

            _manager = ModelManager(settings.models_dir)
        return _manager
    key = str(Path(models_dir))
    if key not in _managers_by_dir:
        _managers_by_dir[key] = ModelManager(models_dir)
    return _managers_by_dir[key]
