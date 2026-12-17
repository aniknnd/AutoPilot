"""Phase 1 acceptance tests: health, settings persistence, WS handshake."""
from __future__ import annotations


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_system(client):
    r = client.get("/api/system")
    assert r.status_code == 200
    body = r.json()
    assert body["machine"] in ("x86_64", "aarch64", "arm64")
    assert body["cpu_count"] and body["cpu_count"] >= 1


def test_settings_roundtrip_and_secret_filter(client):
    r = client.put("/api/settings", json={"values": {
        "ollama_url": "http://localhost:11434", "api_key": "should-not-stick"}})
    assert r.status_code == 200
    body = r.json()
    assert body["ollama_url"] == "http://localhost:11434"
    assert "api_key" not in body  # secrets never enter SQLite


def test_websocket_ping_pong_and_hello(client):
    with client.websocket_connect("/api/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "system.hello"
        assert "payload" in hello and "timestamp" in hello
        disc = ws.receive_json()
        assert disc["type"] in ("provider.connected", "provider.disconnected")
        ws.send_json({"type": "ping", "payload": {}})
        pong = ws.receive_json()
        assert pong["type"] == "system.pong"


def test_providers_list(client):
    r = client.get("/api/providers")
    assert r.status_code == 200
    assert r.json()[0]["id"] == "ollama"
