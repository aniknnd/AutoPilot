"""Phase 2 tests: catalog integrity, verifier, manager status, downloader
resume/verify via httpx MockTransport, and the /api/models endpoints."""
from __future__ import annotations

import hashlib
import json

import httpx
import pytest

from app.models.downloader import download_file
from app.models.manager import ModelManager
from app.models.registry import CATALOG, get_spec
from app.models.verifier import sha256_file, verify_file


def test_catalog_required_models_present():
    required_ids = {
        "whisper-small", "bangla-asr-ct2", "piper-bn-google-medium",
        "piper-en-lessac-medium", "silero-vad",
    }
    assert required_ids <= set(CATALOG)
    assert not CATALOG["indicf5"].required and CATALOG["indicf5"].gated
    assert not CATALOG["qwen3-tts-0.6b"].required


def test_catalog_required_files_pinned():
    for spec in CATALOG.values():
        if not spec.required:
            continue
        assert spec.files, spec.id
        for f in spec.files:
            assert f.url.startswith("http"), (spec.id, f.name)
            assert len(f.sha256) == 64, (spec.id, f.name, f.sha256)
            assert f.size > 0, (spec.id, f.name)


def test_verifier_sha256(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"hello bhai-ai")
    digest = hashlib.sha256(b"hello bhai-ai").hexdigest()
    assert sha256_file(p) == digest
    assert verify_file(p, digest) == digest
    assert verify_file(p, "") == digest  # unpinned: computed, not failed
    with pytest.raises(ValueError):
        verify_file(p, "0" * 64)


def test_manager_status_missing_on_empty_dir(tmp_path):
    mgr = ModelManager(tmp_path)
    st = mgr.status("whisper-small")
    assert st["state"] == "missing"
    assert st["downloaded_bytes"] == 0
    assert st["total_bytes"] == get_spec("whisper-small").total_bytes
    assert set(mgr.status_all()) == set(CATALOG)
    assert len(mgr.catalog()) == len(CATALOG)


@pytest.mark.asyncio
async def test_downloader_resume_and_verify(tmp_path):
    content = b"0123456789abcdef" * 100
    digest = hashlib.sha256(content).hexdigest()
    seen_ranges = []

    def handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers.get("Range", "")
        seen_ranges.append(rng)
        if rng.startswith("bytes="):
            start = int(rng.split("=")[1].rstrip("-"))
            return httpx.Response(
                206, content=content[start:],
                headers={"Content-Length": str(len(content) - start)})
        return httpx.Response(200, content=content)

    dest = tmp_path / "model.bin"
    part = tmp_path / "model.bin.part"
    part.write_bytes(content[:100])  # simulate an interrupted download

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        await download_file(
            "https://example.test/model.bin", dest,
            expected_sha256=digest, expected_size=len(content),
            client=client)
    assert seen_ranges == ["bytes=100-"]
    assert dest.read_bytes() == content
    assert not part.exists()


@pytest.mark.asyncio
async def test_downloader_rejects_gated_without_token(tmp_path, monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    mgr = ModelManager(tmp_path)
    with pytest.raises(RuntimeError, match="HF_TOKEN"):
        await mgr.download("indicf5")


def test_manager_remove(tmp_path):
    mgr = ModelManager(tmp_path)
    spec = get_spec("silero-vad")
    dest = mgr.dest_dir(spec)
    dest.mkdir(parents=True)
    (dest / "silero_vad.onnx").write_bytes(b"x" * spec.files[0].size)
    assert mgr.status("silero-vad")["state"] == "installed"
    (tmp_path / "registry.json").write_text(json.dumps(
        {"silero-vad": {"files": {}, "installed_at": "2026-01-01T00:00:00+00:00"}}))
    assert mgr.remove("silero-vad") is True
    assert not dest.exists()
    assert mgr.status("silero-vad")["state"] == "missing"
    assert "silero-vad" not in json.loads((tmp_path / "registry.json").read_text())


def test_models_api(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import models as models_api
    from app.config import Settings

    app = FastAPI()
    app.state.settings = Settings(data_dir=tmp_path)
    app.include_router(models_api.router, prefix="/api")
    with TestClient(app) as client:
        r = client.get("/api/models")
        assert r.status_code == 200
        body = r.json()
        assert body["models_dir"] == str(tmp_path / "models")
        assert {m["id"] for m in body["models"]} == set(CATALOG)
        whisper = next(m for m in body["models"] if m["id"] == "whisper-small")
        assert whisper["state"] == "missing" and whisper["required"] is True
        assert client.get("/api/models/downloads").json() == {}
        assert client.post("/api/models/nope/download").status_code == 404
        # gated optional model without HF_TOKEN -> clear 400, no task started
        r = client.post("/api/models/indicf5/download")
        assert r.status_code == 400 and "HF_TOKEN" in r.json()["detail"]
        assert client.post("/api/models/whisper-small/cancel").json()["cancelled"] is False
        assert client.delete("/api/models/whisper-small").json()["removed"] is False
