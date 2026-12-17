"""Phase 3 tests: provider wire formats (httpx.MockTransport), secret store,
registry, and the providers API (secrets never leave the server)."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.providers.anthropic import AnthropicProvider
from app.providers.base import ConnectionResult, ProviderError
from app.providers.custom import CustomProvider
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai import OpenAIProvider
from app.providers.registry import available_providers, get_provider
from app.security import secret_store
from app.security.secret_store import SecretStoreUnavailable


def run(coro):
    return asyncio.run(coro)


async def collect(agen):
    return [chunk async for chunk in agen]


TOOLS = [{"type": "function", "function": {
    "name": "get_weather", "description": "Get weather",
    "parameters": {"type": "object",
                   "properties": {"city": {"type": "string"}},
                   "required": ["city"]}}}]

IMAGE_MSG = {"role": "user", "content": [
    {"type": "text", "text": "what is this?"},
    {"type": "image", "data": "QUJD", "mime": "image/png"}]}


# -- OpenAI-compatible -------------------------------------------------------


def test_openai_stream_parse_and_auth():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        lines = [
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
            {"choices": [{"delta": {}}]},
        ]
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in lines) + "data: [DONE]\n\n"
        return httpx.Response(200, content=body.encode(),
                              headers={"content-type": "text/event-stream"})

    provider = OpenAIProvider(api_key="sk-test", default_model="gpt-4o-mini",
                              transport=httpx.MockTransport(handler))
    chunks = run(collect(provider.chat([{"role": "user", "content": "hi"}])))
    assert chunks == ["Hel", "lo"]
    assert seen["path"] == "/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["stream"] is True
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]


def test_openai_chat_with_tools_and_vision_translation():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {
            "content": None,
            "tool_calls": [{"id": "call_1", "type": "function",
                            "function": {"name": "get_weather",
                                         "arguments": '{"city": "Dhaka"}'}}],
        }}]})

    provider = OpenAIProvider(api_key="sk-test", default_model="gpt-4o-mini",
                              transport=httpx.MockTransport(handler))
    text, calls = run(provider.chat_with_tools(
        [IMAGE_MSG], TOOLS))
    assert text is None
    assert len(calls) == 1
    assert calls[0].id == "call_1"
    assert calls[0].name == "get_weather"
    assert calls[0].arguments == {"city": "Dhaka"}
    body = seen["body"]
    assert body["tools"][0]["function"]["name"] == "get_weather"
    content = body["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "what is this?"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"] == "data:image/png;base64,QUJD"


def test_openai_list_models_capabilities_honest():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [
            {"id": "gpt-4o-mini"}, {"id": "gpt-3.5-turbo-instruct"},
            {"id": "some-unknown-model"}]})

    provider = OpenAIProvider(api_key="sk-test",
                              transport=httpx.MockTransport(handler))
    models = {m.id: m.capabilities for m in run(provider.list_models())}
    assert models["gpt-4o-mini"].streaming is True
    assert models["gpt-4o-mini"].vision is True
    assert models["gpt-4o-mini"].tool_calling is True
    # Unknown / legacy ids must not over-claim.
    assert models["some-unknown-model"].vision is False
    assert models["some-unknown-model"].tool_calling is False


def test_groq_and_custom_bases():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})

    groq = GroqProvider(api_key="gsk-test", transport=httpx.MockTransport(handler))
    assert groq.base_url == "https://api.groq.com/openai/v1"
    models = run(groq.list_models())
    assert models[0].id == "llama-3.3-70b-versatile"
    assert models[0].capabilities.tool_calling is True
    assert models[0].capabilities.vision is False

    custom = CustomProvider(base_url="http://localhost:9999/v1",
                            transport=httpx.MockTransport(handler))
    assert custom.base_url == "http://localhost:9999/v1"
    cmodels = run(custom.list_models())
    # Unknown endpoint: streaming only, never claim vision/tools.
    assert cmodels[0].capabilities.streaming is True
    assert cmodels[0].capabilities.vision is False
    assert cmodels[0].capabilities.tool_calling is False


def test_openai_missing_key_fails_cleanly():
    provider = OpenAIProvider(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={})))
    result = run(provider.test_connection())
    assert result.ok is False
    assert "API key" in result.detail


# -- Anthropic ---------------------------------------------------------------


def test_anthropic_stream_system_extraction():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["api_key"] = request.headers.get("x-api-key")
        seen["version"] = request.headers.get("anthropic-version")
        seen["body"] = json.loads(request.content)
        events = [
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": "Bon"}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": "jour"}},
            {"type": "message_stop"},
        ]
        body = "".join(
            f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx.Response(200, content=body.encode(),
                              headers={"content-type": "text/event-stream"})

    provider = AnthropicProvider(api_key="sk-ant", default_model="claude-sonnet-4-5",
                                 transport=httpx.MockTransport(handler))
    chunks = run(collect(provider.chat([
        {"role": "system", "content": "Be terse."},
        {"role": "user", "content": "hi"}])))
    assert chunks == ["Bon", "jour"]
    assert seen["path"] == "/v1/messages"
    assert seen["api_key"] == "sk-ant"
    assert seen["version"] == "2023-06-01"
    assert seen["body"]["system"] == "Be terse."
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]
    assert seen["body"]["max_tokens"] >= 1


def test_anthropic_tool_use_parse():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "content": [
                {"type": "text", "text": "Checking."},
                {"type": "tool_use", "id": "toolu_1", "name": "get_weather",
                 "input": {"city": "Dhaka"}}],
            "stop_reason": "tool_use"})

    provider = AnthropicProvider(api_key="sk-ant", default_model="claude-sonnet-4-5",
                                 transport=httpx.MockTransport(handler))
    text, calls = run(provider.chat_with_tools(
        [{"role": "user", "content": "weather?"}], TOOLS))
    assert text == "Checking."
    assert calls[0].name == "get_weather"
    assert calls[0].arguments == {"city": "Dhaka"}
    assert seen["body"]["tools"][0]["input_schema"]["required"] == ["city"]


def test_anthropic_image_part_translation():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "a cat"}]})

    provider = AnthropicProvider(api_key="sk-ant", default_model="claude-sonnet-4-5",
                                 transport=httpx.MockTransport(handler))
    out = run(collect(provider.chat([IMAGE_MSG], stream=False)))
    assert out == ["a cat"]
    blocks = seen["body"]["messages"][0]["content"]
    assert blocks[1]["type"] == "image"
    assert blocks[1]["source"] == {"type": "base64", "media_type": "image/png",
                                   "data": "QUJD"}


# -- Gemini ------------------------------------------------------------------


def test_gemini_part_translation_and_stream():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["query"] = str(request.url.query)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        chunks = [
            {"candidates": [{"content": {"parts": [{"text": "Hello "}]}}]},
            {"candidates": [{"content": {"parts": [{"text": "world"}]}}]},
        ]
        body = "".join(f"data: {json.dumps(c)}\r\n\r\n" for c in chunks)
        return httpx.Response(200, content=body.encode(),
                              headers={"content-type": "text/event-stream"})

    provider = GeminiProvider(api_key="AIza-test", default_model="gemini-2.5-flash",
                              transport=httpx.MockTransport(handler))
    chunks = run(collect(provider.chat([
        {"role": "system", "content": "Be nice."},
        IMAGE_MSG])))
    assert chunks == ["Hello ", "world"]
    assert seen["path"] == "/v1beta/models/gemini-2.5-flash:streamGenerateContent"
    assert "alt=sse" in seen["query"]
    assert seen["key"] == "AIza-test"
    body = seen["body"]
    assert body["systemInstruction"] == {"parts": [{"text": "Be nice."}]}
    parts = body["contents"][0]["parts"]
    assert parts[0] == {"text": "what is this?"}
    assert parts[1] == {"inline_data": {"mime_type": "image/png", "data": "QUJD"}}


def test_gemini_tools_and_function_response():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": "Ferret says hi"},
            {"functionCall": {"name": "get_weather", "args": {"city": "Dhaka"}}},
        ]}}]})

    provider = GeminiProvider(api_key="AIza-test", default_model="gemini-2.5-flash",
                              transport=httpx.MockTransport(handler))
    text, calls = run(provider.chat_with_tools([
        {"role": "user", "content": "weather?"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_9", "name": "get_weather", "arguments": {"city": "Dhaka"}}]},
        {"role": "tool", "tool_call_id": "call_9", "name": "get_weather",
         "content": "sunny"},
    ], TOOLS))
    assert text == "Ferret says hi"
    assert calls[0].name == "get_weather"
    assert calls[0].arguments == {"city": "Dhaka"}
    body = seen["body"]
    assert body["tools"][0]["functionDeclarations"][0]["name"] == "get_weather"
    contents = body["contents"]
    assert contents[1]["role"] == "model"
    assert contents[1]["parts"][0]["functionCall"]["args"] == {"city": "Dhaka"}
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "get_weather"
    assert contents[2]["parts"][0]["functionResponse"]["response"] == {"result": "sunny"}


def test_gemini_list_models_strips_prefix():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [
            {"name": "models/gemini-2.5-flash", "displayName": "Gemini 2.5 Flash"},
            {"name": "models/text-embedding-004"}]})

    provider = GeminiProvider(api_key="AIza-test",
                              transport=httpx.MockTransport(handler))
    models = {m.id: m for m in run(provider.list_models())}
    assert models["gemini-2.5-flash"].capabilities.vision is True
    assert models["text-embedding-004"].capabilities.streaming is False
    assert models["text-embedding-004"].capabilities.vision is False


# -- Ollama ------------------------------------------------------------------


def test_ollama_tools_and_vision_parse():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.request.content) if False else json.loads(request.content)
        return httpx.Response(200, json={"message": {
            "role": "assistant", "content": "",
            "tool_calls": [{"function": {"name": "get_weather",
                                         "arguments": {"city": "Dhaka"}}}]}})

    provider = OllamaProvider(base_url="http://localhost:11434",
                              default_model="llama3.1",
                              transport=httpx.MockTransport(handler))
    text, calls = run(provider.chat_with_tools([IMAGE_MSG], TOOLS))
    assert len(calls) == 1
    assert calls[0].name == "get_weather"
    assert calls[0].arguments == {"city": "Dhaka"}
    body = seen["body"]
    assert body["tools"][0]["function"]["name"] == "get_weather"
    assert body["messages"][0]["content"] == "what is this?"
    assert body["messages"][0]["images"] == ["QUJD"]


def test_ollama_chat_unchanged_and_capabilities_from_tags():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/chat"):
            return httpx.Response(200, json={"message": {"content": "hi there"}})
        return httpx.Response(200, json={"models": [
            {"name": "llava:7b", "capabilities": ["completion", "vision"]},
            {"name": "llama3.1", "capabilities": ["completion", "tools"]},
            {"name": "plain"}]})

    provider = OllamaProvider(base_url="http://localhost:11434",
                              default_model="llama3.1",
                              transport=httpx.MockTransport(handler))
    out = run(collect(provider.chat([{"role": "user", "content": "hi"}], stream=False)))
    assert out == ["hi there"]
    models = {m.id: m.capabilities for m in run(provider.list_models())}
    assert models["llava:7b"].vision is True
    assert models["llava:7b"].tool_calling is False
    assert models["llama3.1"].tool_calling is True
    assert models["plain"].vision is False
    assert models["plain"].tool_calling is False


# -- registry ----------------------------------------------------------------


def test_registry_all_providers_and_unknown():
    opts = [p["id"] for p in available_providers()]
    assert opts == ["ollama", "openai", "anthropic", "gemini", "groq", "custom"]
    phases = {p["id"]: p["phase"] for p in available_providers()}
    assert phases["ollama"] == 1
    assert all(phases[p] == 3 for p in opts if p != "ollama")

    assert isinstance(get_provider("ollama", {}), OllamaProvider)
    assert isinstance(get_provider("openai", {"api_key": "x"}), OpenAIProvider)
    assert isinstance(get_provider("anthropic", {"api_key": "x"}), AnthropicProvider)
    assert isinstance(get_provider("gemini", {"api_key": "x"}), GeminiProvider)
    assert isinstance(get_provider("groq", {"api_key": "x"}), GroqProvider)
    custom = get_provider("custom", {"base_url": "http://h/v1", "model": "m"})
    assert isinstance(custom, CustomProvider)
    assert custom.base_url == "http://h/v1"

    with pytest.raises(ValueError) as excinfo:
        get_provider("nope", {})
    assert "ollama" in str(excinfo.value)
    assert "custom" in str(excinfo.value)


def test_base_default_chat_with_tools_raises():
    class Minimal(OllamaProvider):
        pass

    provider = OllamaProvider(base_url="http://localhost:11434")
    # Ollama implements tools; use a bare LLMProvider subclass for the default.
    from app.providers.base import LLMProvider

    class Bare(LLMProvider):
        async def chat(self, messages, model="", stream=True):
            yield ""
        async def list_models(self):
            return []
        async def test_connection(self):
            return ConnectionResult(True)

    with pytest.raises(ProviderError, match="tool calling not supported"):
        run(Bare().chat_with_tools([], []))


# -- secret store ------------------------------------------------------------


@pytest.fixture()
def fake_keyring(monkeypatch):
    store: dict[tuple[str, str], str] = {}

    def get_password(service, username):
        return store.get((service, username))

    def set_password(service, username, password):
        store[(service, username)] = password

    def delete_password(service, username):
        store.pop((service, username), None)

    monkeypatch.setattr(secret_store.keyring, "get_password", get_password)
    monkeypatch.setattr(secret_store.keyring, "set_password", set_password)
    monkeypatch.setattr(secret_store.keyring, "delete_password", delete_password)
    return store


def test_secret_store_roundtrip(fake_keyring):
    assert secret_store.get_secret("openai") is None
    assert secret_store.has_secret("openai") is False
    secret_store.set_secret("openai", "sk-secret")
    assert secret_store.get_secret("openai") == "sk-secret"
    assert secret_store.has_secret("openai") is True
    # stored under the documented service name
    assert fake_keyring[("bhai-ai-desktop", "openai")] == "sk-secret"
    secret_store.delete_secret("openai")
    assert secret_store.has_secret("openai") is False
    secret_store.delete_secret("openai")  # idempotent


def test_secret_store_unavailable(monkeypatch):
    def boom(*args):
        raise RuntimeError("no secret service")

    monkeypatch.setattr(secret_store.keyring, "get_password", boom)
    monkeypatch.setattr(secret_store.keyring, "set_password", boom)
    with pytest.raises(SecretStoreUnavailable):
        secret_store.get_secret("openai")
    with pytest.raises(SecretStoreUnavailable):
        secret_store.set_secret("openai", "sk-secret")
    with pytest.raises(SecretStoreUnavailable):
        secret_store.has_secret("openai")


# -- providers API -----------------------------------------------------------


def _catalog_entry(client, pid):
    r = client.get("/api/providers")
    assert r.status_code == 200
    for entry in r.json():
        if entry["id"] == pid:
            return entry
    raise AssertionError(f"{pid} not in catalog")


def test_providers_api_config_roundtrip_secret_never_returned(client, fake_keyring):
    entry = _catalog_entry(client, "openai")
    assert entry["base_url"] == "https://api.openai.com/v1"
    assert entry["has_api_key"] is False

    r = client.put("/api/providers/openai/config", json={
        "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini",
        "api_key": "sk-secret-value"})
    assert r.status_code == 200
    body = r.json()
    assert "sk-secret-value" not in r.text
    assert body["has_api_key"] is True
    assert body["configured"] is True
    assert body["model"] == "gpt-4o-mini"

    entry = _catalog_entry(client, "openai")
    assert entry["has_api_key"] is True
    assert entry["configured"] is True
    assert "sk-secret-value" not in client.get("/api/providers").text
    # secret must not leak into the generic settings store either
    assert "sk-secret-value" not in client.get("/api/settings").text

    # omitted api_key keeps the stored secret
    r = client.put("/api/providers/openai/config", json={"model": "gpt-4o"})
    assert r.status_code == 200
    assert r.json()["has_api_key"] is True
    assert r.json()["model"] == "gpt-4o"

    # empty api_key deletes it
    r = client.put("/api/providers/openai/config", json={"api_key": ""})
    assert r.status_code == 200
    assert r.json()["has_api_key"] is False

    # DELETE removes cfg + secret
    client.put("/api/providers/openai/config", json={
        "model": "gpt-4o-mini", "api_key": "sk-secret-2"})
    r = client.delete("/api/providers/openai/config")
    assert r.status_code == 200
    assert r.json()["has_api_key"] is False
    assert r.json()["configured"] is False
    assert secret_store.get_secret("openai") is None


def test_providers_api_test_uses_stored_secret_server_side(client, fake_keyring, monkeypatch):
    captured = {}

    class StubProvider:
        def __init__(self, cfg):
            captured.update(cfg)
        async def test_connection(self):
            return ConnectionResult(True, "stub ok")
        async def list_models(self):
            from app.providers.base import ModelInfo
            return [ModelInfo(id="stub-model")]

    monkeypatch.setattr("app.api.providers.get_provider",
                        lambda pid, cfg: StubProvider(cfg))
    client.put("/api/providers/gemini/config", json={
        "model": "gemini-2.5-flash", "api_key": "AIza-secret"})
    r = client.post("/api/providers/gemini/test", json={})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert captured["api_key"] == "AIza-secret"  # resolved server-side
    assert "AIza-secret" not in r.text
    assert captured["model"] == "gemini-2.5-flash"

    r = client.get("/api/providers/gemini/models")
    assert r.status_code == 200
    assert r.json() == {"models": ["stub-model"]}

    client.delete("/api/providers/gemini/config")


def test_providers_api_unknown_provider_404(client, fake_keyring):
    assert client.put("/api/providers/nope/config",
                      json={"model": "x"}).status_code == 404
    assert client.delete("/api/providers/nope/config").status_code == 404
    assert client.post("/api/providers/nope/test", json={}).status_code == 404
    assert client.get("/api/providers/nope/models").status_code == 404


def test_providers_api_ollama_legacy_sync(client, fake_keyring):
    r = client.put("/api/providers/ollama/config", json={
        "base_url": "http://localhost:11434", "model": "llama3.1"})
    assert r.status_code == 200
    settings = client.get("/api/settings").json()
    assert settings.get("ollama_url") == "http://localhost:11434"
    assert settings.get("ollama_model") == "llama3.1"
    entry = _catalog_entry(client, "ollama")
    assert entry["model"] == "llama3.1"
    assert entry["configured"] is True
    client.delete("/api/providers/ollama/config")
