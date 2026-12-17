"""Agent/planner/executor units, filesystem sandbox, terminal validation,
capture status, AT-SPI helper smoke, orchestrator JSON fallback + native
tool calling, and a mini-API approval flow."""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.agent.executor import ToolExecutor
from app.agent.orchestrator import AgentOrchestrator
from app.agent.planner import extract_json_action, normalize_tool_result
from app.security.approvals import PermissionManager
from app.tools import filesystem, terminal

SYSTEM_PYTHON = "/usr/bin/python3"
HELPER = Path(__file__).resolve().parents[1] / "app" / "computer" / "atspi_helper.py"


# -- filesystem sandbox -------------------------------------------------------
def test_repo_root_calc():
    expected = Path(filesystem.__file__).resolve().parents[3]
    assert filesystem.REPO_ROOT == expected
    assert filesystem.REPO_ROOT.name == "AutoPilot"
    roots = filesystem.allowed_roots()
    assert Path.home().resolve() in roots
    assert expected.resolve() in roots


def test_filesystem_sandbox_and_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "ALLOWED_ROOTS", [tmp_path.resolve()])
    target = tmp_path / "note.txt"
    out = filesystem.write_file(target, "hello sandbox")
    assert out["verified"] is True
    back = filesystem.read_file(target)
    assert back["content"] == "hello sandbox"
    assert filesystem.list_dir(tmp_path)[0]["name"] == "note.txt"

    with pytest.raises(PermissionError):
        filesystem.read_file("/etc/passwd")
    with pytest.raises(PermissionError):
        filesystem.write_file("/etc/bhai-ai-evil.txt", "x")
    with pytest.raises(PermissionError):
        filesystem.list_dir("/etc")

    deleted = filesystem.delete_path(target)
    assert deleted["deleted"] is True
    assert not target.exists()


# -- terminal validation --------------------------------------------------------
def test_terminal_argv_validation_and_echo():
    async def scenario():
        res = await terminal.run_command(["echo", "hello-terminal"])
        assert res["returncode"] == 0
        assert "hello-terminal" in res["stdout"]
        with pytest.raises((ValueError, TypeError)):
            await terminal.run_command("echo as-string")  # string rejected
        with pytest.raises(ValueError):
            await terminal.run_command([])
        with pytest.raises((ValueError, TypeError)):
            await terminal.run_command(["echo", 42])
        with pytest.raises(PermissionError):
            await terminal.run_command(["rm", "-rf", "/"])
    asyncio.run(scenario())


# -- planner parsing ---------------------------------------------------------------
@pytest.mark.parametrize("sample,expected_tool", [
    ('{"tool": "list_files", "args": {"path": "."}}', "list_files"),
    ('prefix text {"tool":"read_file","args":{"path":"a.txt"}} suffix', "read_file"),
    ('```json\n{"tool": "open_url", "args": {"url": "https://example.com"}}\n```', "open_url"),
    ('{"tool":"run_terminal","args":{"argv":["echo","x"]}}', "run_terminal"),
])
def test_extract_json_action_samples(sample, expected_tool):
    obj = extract_json_action(sample)
    assert obj is not None
    assert obj["tool"] == expected_tool
    norm = normalize_tool_result(sample)
    assert norm["tool"] == expected_tool
    assert isinstance(norm["args"], dict)


def test_extract_json_action_final_and_plain():
    assert extract_json_action('{"final": "all done"}') == {"final": "all done"}
    assert normalize_tool_result('{"final": "all done"}') == {"final": "all done"}
    assert extract_json_action("no json here at all") is None
    assert normalize_tool_result("plain answer") == {"final": "plain answer"}


# -- executor gating (mocked desktop: only filesystem tools run for real) -----------
def test_executor_write_requires_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "ALLOWED_ROOTS", [tmp_path.resolve()])

    async def scenario():
        manager = PermissionManager()
        executor = ToolExecutor(manager)
        target = tmp_path / "gated.txt"
        task = asyncio.create_task(executor.execute(
            {"name": "write_file", "args": {"path": str(target), "content": "gated!"}},
            manager, {}))
        await asyncio.sleep(0.1)
        assert len(manager.pending) == 1
        assert not target.exists()  # nothing ran before approval
        (approval_id, _rec), = manager.pending.items()
        manager.approve(approval_id)
        result = await asyncio.wait_for(task, timeout=5)
        assert target.read_text() == "gated!"
        assert "verified" in result or "exists=True" in result
    asyncio.run(scenario())


def test_executor_low_tool_runs_without_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "ALLOWED_ROOTS", [tmp_path.resolve()])
    (tmp_path / "a.txt").write_text("low-content")

    async def scenario():
        manager = PermissionManager()
        executor = ToolExecutor(manager)
        result = await executor.execute(
            {"name": "read_file", "args": {"path": str(tmp_path / "a.txt")}}, manager, {})
        assert "low-content" in result
        result = await executor.execute(
            {"name": "list_files", "args": {"path": str(tmp_path)}}, manager, {})
        assert "a.txt" in result
    asyncio.run(scenario())


def test_executor_unknown_tool_errors():
    async def scenario():
        executor = ToolExecutor(PermissionManager())
        with pytest.raises(ValueError):
            await executor.execute({"name": "nope_tool", "args": {}}, None, {})
    asyncio.run(scenario())


def test_executor_mouse_tools_require_approval_and_dispatch(monkeypatch):
    from app.computer import mouse

    calls = []
    monkeypatch.setattr(mouse, "move_sync",
                        lambda x, y: calls.append(("move", x, y)) or {"moved": [x, y]})
    monkeypatch.setattr(mouse, "click_sync",
                        lambda x, y, button=1: calls.append(("click", x, y, button))
                        or {"clicked": [x, y], "button": button})

    async def scenario():
        manager = PermissionManager()
        executor = ToolExecutor(manager)
        move_task = asyncio.create_task(executor.execute(
            {"name": "move_mouse", "args": {"x": 120, "y": 45}}, manager, {}))
        await asyncio.sleep(0.05)
        assert calls == []
        (approval_id, _record), = manager.pending.items()
        manager.approve(approval_id)
        moved = json.loads(await asyncio.wait_for(move_task, timeout=5))

        click_task = asyncio.create_task(executor.execute(
            {"name": "click_mouse", "args": {"x": 120, "y": 45}}, manager, {}))
        await asyncio.sleep(0.05)
        assert calls == [("move", 120, 45)]
        (approval_id, _record), = manager.pending.items()
        manager.approve(approval_id)
        clicked = json.loads(await asyncio.wait_for(click_task, timeout=5))
        assert moved == {"moved": [120, 45]}
        assert clicked == {"clicked": [120, 45], "button": 1}
        assert calls == [("move", 120, 45), ("click", 120, 45, 1)]
    asyncio.run(scenario())


def test_x11_mouse_move_uses_injected_display(monkeypatch):
    from Xlib import X
    from Xlib.ext import xtest
    from app.computer.linux_backend import X11Backend

    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")

    class FakeDisplay:
        def __init__(self):
            self.sync_count = 0

        def sync(self):
            self.sync_count += 1

    display = FakeDisplay()
    events = []
    monkeypatch.setattr(
        xtest, "fake_input",
        lambda d, event, **kwargs: events.append((d, event, kwargs)))
    result = X11Backend(display).move(123, 456)
    assert result == {"moved": [123, 456]}
    assert events == [(display, X.MotionNotify, {"x": 123, "y": 456})]
    assert display.sync_count == 1


def test_wayland_mouse_injection_fails_with_session_guidance(monkeypatch):
    from app.computer.linux_backend import X11Backend

    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    with pytest.raises(RuntimeError, match="choose an Xorg/X11 session"):
        X11Backend().move(100, 100)


def test_gui_task_exposes_only_desktop_interaction_tools():
    from app.agent.planner import schemas_for_task

    names = {schema["name"] for schema in schemas_for_task(
        "Open a new tab in Chrome browser")}
    assert {"list_windows", "read_screen", "move_mouse", "click_mouse"} <= names
    assert "run_terminal" not in names
    assert "open_url" not in names
    assert "click_element" not in names


def test_executor_rejects_tools_hidden_for_gui_task():
    async def scenario():
        executor = ToolExecutor(PermissionManager())
        with pytest.raises(ValueError, match="not available for this task"):
            await executor.execute(
                {"name": "run_terminal", "args": {"argv": ["true"]}},
                ctx={"allowed_tools": {"click_mouse", "read_screen"}})
    asyncio.run(scenario())


def test_open_application_matches_chrome_in_google_chrome_desktop_entry(
        tmp_path, monkeypatch):
    from app.agent.executor import _desktop_entry_matches

    entry = tmp_path / "google-chrome.desktop"
    entry.write_text("[Desktop Entry]\nName=Google Chrome\n")
    assert _desktop_entry_matches(entry, "", "chrome")
    assert _desktop_entry_matches(entry, "google-chrome", "")
    assert not _desktop_entry_matches(entry, "", "firefox")


# -- capture status ------------------------------------------------------------------
def test_capture_status_reports_backends():
    from app.vision import capture
    st = capture.status()
    assert set(st["backends"]) == {"portal", "grim", "gnome-screenshot", "mss"}
    assert all(isinstance(v, bool) for v in st["backends"].values())
    assert "last_capture" in st


def test_image_prepare_downscales(tmp_path):
    from PIL import Image
    from app.vision.image_context import prepare
    src = tmp_path / "big.png"
    Image.new("RGB", (2000, 1000), (10, 20, 30)).save(src)
    b64, mime = prepare(src, max_dim=100)
    assert mime == "image/png"
    import base64, io
    with Image.open(io.BytesIO(base64.b64decode(b64))) as im:
        assert max(im.size) <= 100


def test_describe_capability_guard_blocks_before_call(tmp_path):
    from app.vision.image_context import describe
    from app.providers.base import ProviderCapabilities

    class FakeCapsProvider:
        name = "somecloud"
        capabilities = ProviderCapabilities(streaming=False, vision=False)
        called = False
        async def chat(self, messages, model="", stream=True):
            self.called = True
            yield "should not happen"

    async def scenario():
        provider = FakeCapsProvider()
        img = tmp_path / "x.png"
        from PIL import Image
        Image.new("RGB", (8, 8)).save(img)
        with pytest.raises(RuntimeError, match="does not support images"):
            await describe("what?", img, provider_name="somecloud", model="m1", provider=provider)
        assert provider.called is False
    asyncio.run(scenario())


# -- AT-SPI helper smoke (system python) ---------------------------------------------
def test_atspi_helper_smoke():
    if not Path(SYSTEM_PYTHON).exists() or not HELPER.exists():
        pytest.skip("system python / atspi helper not available")
    try:
        proc = subprocess.run(
            [SYSTEM_PYTHON, str(HELPER), "list_apps", "{}"],
            capture_output=True, text=True, timeout=30)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"atspi helper could not run: {exc}")
    lines = [l for l in proc.stdout.splitlines() if l.strip()]
    assert lines, f"helper produced no stdout (rc={proc.returncode}, stderr={proc.stderr[-400:]})"
    envelope = json.loads(lines[-1])
    assert "ok" in envelope  # clear error shape even when AT-SPI bus is down
    if envelope["ok"]:
        assert isinstance(envelope["result"], list)


# -- orchestrator: JSON fallback ------------------------------------------------------
class FakeJSONProvider:
    name = "fake-json"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    async def chat(self, messages, model="", stream=True):
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        yield reply


def test_orchestrator_json_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "ALLOWED_ROOTS", [tmp_path.resolve()])
    (tmp_path / "hello.txt").write_text("from-orchestrator")

    async def scenario():
        replies = [
            json.dumps({"tool": "list_files", "args": {"path": str(tmp_path)}}),
            json.dumps({"tool": "read_file", "args": {"path": str(tmp_path / "hello.txt")}}),
            json.dumps({"final": "Found hello.txt containing from-orchestrator"}),
        ]
        provider = FakeJSONProvider(replies)
        events = []

        async def on_event(type_, payload):
            events.append((type_, payload))

        orchestrator = AgentOrchestrator(PermissionManager())
        final = await orchestrator.run("list and read the file", provider, model="fake",
                                       on_event=on_event)
        assert "from-orchestrator" in final
        types = [t for t, _ in events]
        assert "agent.plan" in types
        assert "agent.action" in types
        assert "agent.action_completed" in types
    asyncio.run(scenario())


def test_orchestrator_native_tool_calling(tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "ALLOWED_ROOTS", [tmp_path.resolve()])
    (tmp_path / "n.txt").write_text("native-content")

    class FakeNativeProvider:
        name = "fake-native"
        def __init__(self):
            self.calls = 0
        async def chat_with_tools(self, messages, tools, model=""):
            self.calls += 1
            if self.calls == 1:
                return ("", [{"name": "read_file", "args": {"path": str(tmp_path / "n.txt")}}])
            return ("Native done: native-content", [])
        async def chat(self, messages, model="", stream=True):
            yield "fallback-should-not-run"

    async def scenario():
        orchestrator = AgentOrchestrator(PermissionManager())
        final = await orchestrator.run("read n.txt", FakeNativeProvider(), model="fake")
        assert "native-content" in final
    asyncio.run(scenario())


# -- API mini-app: computer approval flow + tools catalog + mcp servers --------------
class FakeRepo:
    def __init__(self):
        self._settings = {}

    async def get_settings(self):
        return dict(self._settings)

    async def set_settings(self, patch):
        self._settings.update(patch)
        return dict(self._settings)


def _mini_client(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import agent as agent_api, computer as computer_api
    from app.api import screen as screen_api, tools as tools_api
    from app.config import Settings

    app = FastAPI()
    app.state.repo = FakeRepo()
    app.state.settings = Settings(data_dir=tmp_path)
    app.include_router(screen_api.router, prefix="/api")
    app.include_router(computer_api.router, prefix="/api")
    app.include_router(tools_api.router, prefix="/api")
    app.include_router(agent_api.router, prefix="/api")
    return TestClient(app), app


def test_api_screen_status_tools_catalog_and_mcp_config(tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "ALLOWED_ROOTS", [tmp_path.resolve()])
    client, _app = _mini_client(tmp_path)
    with client as c:
        r = c.get("/api/screen/status")
        assert r.status_code == 200
        body = r.json()
        assert set(body["backends"]) == {"portal", "grim", "gnome-screenshot", "mss"}

        r = c.get("/api/tools")
        assert r.status_code == 200
        catalog = r.json()
        levels = {t["name"]: t["level"] for t in catalog}
        assert levels["read_file"] == "low"
        assert levels["write_file"] == "medium"
        assert levels["delete_path"] == "high"
        assert levels["run_terminal"] == "high"
        assert levels["move_mouse"] == "medium"
        assert levels["click_mouse"] == "medium"

        fake = str(Path(__file__).with_name("fake_mcp_server.py"))
        r = c.put("/api/tools/mcp/servers", json={"servers": [{
            "id": "fake", "name": "Fake", "command": sys.executable,
            "args": [fake], "enabled": True, "level": "medium"}]})
        assert r.status_code == 200
        r = c.get("/api/tools/mcp/servers")
        assert r.json()[0]["id"] == "fake"

        r = c.post("/api/tools/mcp/fake/test")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert {t["name"] for t in body["tools"]} == {"echo", "add"}

        r = c.get("/api/tools/mcp/fake/tools")
        assert r.status_code == 200
        assert {t["name"] for t in r.json()["tools"]} == {"echo", "add"}


def test_api_computer_pending_approval_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(filesystem, "ALLOWED_ROOTS", [tmp_path.resolve()])
    manager = PermissionManager()
    import app.api.computer as computer_api
    monkeypatch.setattr(computer_api, "_manager", lambda: manager)
    client, _app = _mini_client(tmp_path)
    target = tmp_path / "via-api.txt"
    with client as c:
        r = c.get("/api/computer/status")
        assert r.status_code == 200
        assert r.json()["emergency_stopped"] is False

        r = c.post("/api/computer/action", json={
            "action": "write_file",
            "params": {"path": str(target), "content": "api-approved"}})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "pending"
        approval_id = body["approval_id"]
        assert approval_id
        assert not target.exists()

        r = c.post(f"/api/computer/approvals/{approval_id}/approve")
        assert r.status_code == 200

        import time
        for _ in range(50):
            r = c.get(f"/api/computer/approvals/{approval_id}")
            if r.json()["status"] == "done":
                break
            time.sleep(0.1)
        assert r.json()["status"] == "done", r.json()
        assert target.read_text() == "api-approved"

        # Emergency stop blocks + can be reset.
        r = c.post("/api/computer/emergency-stop", json={"stopped": True})
        assert r.json()["emergency_stopped"] is True
        r = c.post("/api/computer/emergency-stop", json={"stopped": False})
        assert r.json()["emergency_stopped"] is False

        r = c.post("/api/computer/session-grant", json={"medium": True})
        assert r.json()["session_medium_granted"] is True
        c.post("/api/computer/session-grant", json={"medium": False})
