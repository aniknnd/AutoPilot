"""Google Gemini adapter — generativelanguage.googleapis.com/v1beta.

Streamed via ``models/{model}:streamGenerateContent?alt=sse``; tools via
``functionDeclarations`` / ``functionCall`` / ``functionResponse`` parts.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.providers.base import (
    ConnectionResult, LLMProvider, ModelInfo, ProviderCapabilities, ProviderError,
    ToolCall, content_images, content_parts, content_to_text,
    message_tool_calls, normalize_tool,
)

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def _model_caps(model_id: str) -> ProviderCapabilities:
    mid = model_id.lower().split("/")[-1]
    # Text-embedding / AQA models are not chat models at all.
    if mid.startswith(("text-embedding", "embedding", "aqa")):
        return ProviderCapabilities(streaming=False, vision=False,
                                    tool_calling=False)
    if mid.startswith("gemini-"):
        # Gemini chat models are multimodal and support function calling.
        return ProviderCapabilities(streaming=True, vision=True,
                                    tool_calling=True)
    return ProviderCapabilities(streaming=True, vision=False,
                                tool_calling=False)


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: str = "", default_model: str = "",
                 base_url: str = DEFAULT_BASE_URL, timeout_s: float = 120.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(transport=transport)
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key or ""
        self.default_model = default_model
        self.timeout_s = timeout_s
        self.capabilities = ProviderCapabilities(
            streaming=True, vision=True, tool_calling=True)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["x-goog-api-key"] = self.api_key
        return headers

    def _client(self, timeout_s: float | None = None) -> httpx.AsyncClient:
        return super()._client(self.base_url, timeout_s or self.timeout_s,
                               headers=self._headers())

    def _require(self, model: str) -> str:
        if not self.api_key:
            raise ProviderError(
                "No API key configured for provider 'gemini'. "
                "Add one in Settings.")
        model = model or self.default_model
        if not model:
            raise ProviderError(
                "No model selected for provider 'gemini'. "
                "Pick one in Settings.")
        return model

    # -- translation --------------------------------------------------------

    @staticmethod
    def _translate(messages: list[dict]) -> tuple[str, list[dict]]:
        system_parts: list[str] = []
        contents: list[dict] = []
        for msg in messages:
            role = msg.get("role", "user")
            if role == "system":
                text = content_to_text(msg.get("content"))
                if text:
                    system_parts.append(text)
                continue
            if role == "tool":
                text = content_to_text(msg.get("content"))
                contents.append({
                    "role": "user",
                    "parts": [{
                        "functionResponse": {
                            "name": str(msg.get("name") or msg.get("tool_call_id") or ""),
                            "response": {"result": text},
                        },
                    }],
                })
                continue
            parts: list[dict] = []
            for part in content_parts(msg.get("content")):
                ptype = part.get("type")
                if ptype == "image":
                    parts.append({"inline_data": {
                        "mime_type": part.get("mime") or part.get("mime_type")
                                     or part.get("media_type") or "image/png",
                        "data": part.get("data") or "",
                    }})
                elif ptype in ("text", "input_text", None):
                    text = str(part.get("text") or "")
                    if text:
                        parts.append({"text": text})
            for tc in message_tool_calls(msg):
                fc: dict[str, Any] = {"name": tc["name"], "args": tc["arguments"]}
                if tc.get("id"):
                    fc["id"] = tc["id"]
                parts.append({"functionCall": fc})
            if not parts:
                parts = [{"text": ""}]
            contents.append({
                "role": "model" if role == "assistant" else "user",
                "parts": parts,
            })
        return "\n\n".join(system_parts), contents

    @staticmethod
    def _translate_tools(tools: list[dict]) -> list[dict]:
        decls: list[dict] = []
        for tool in tools or []:
            name, description, params = normalize_tool(tool)
            if not name:
                continue
            decls.append({"name": name, "description": description,
                          "parameters": params})
        return [{"functionDeclarations": decls}] if decls else []

    def _payload(self, messages: list[dict],
                 tools: list[dict] | None = None) -> dict[str, Any]:
        system, contents = self._translate(messages)
        payload: dict[str, Any] = {"contents": contents}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            wire_tools = self._translate_tools(tools)
            if wire_tools:
                payload["tools"] = wire_tools
        return payload

    # -- interface ----------------------------------------------------------

    async def test_connection(self) -> ConnectionResult:
        if not self.api_key:
            return ConnectionResult(
                False, "No API key configured for provider 'gemini'. "
                       "Add one in Settings.")
        try:
            async with self._client(timeout_s=10.0) as c:
                r = await c.get("/models")
                r.raise_for_status()
            return ConnectionResult(
                True, f"Provider 'gemini' reachable at {self.base_url}")
        except Exception as exc:
            return ConnectionResult(
                False, f"Could not reach provider 'gemini' at "
                       f"{self.base_url}. ({exc})")

    async def list_models(self) -> list[ModelInfo]:
        if not self.api_key:
            raise ProviderError(
                "No API key configured for provider 'gemini'. "
                "Add one in Settings.")
        try:
            async with self._client(timeout_s=15.0) as c:
                r = await c.get("/models")
                r.raise_for_status()
                data = r.json().get("models", [])
        except Exception as exc:
            raise ProviderError(
                f"Model list failed for provider 'gemini': {exc}") from exc
        models: list[ModelInfo] = []
        for m in data:
            raw_name = (m or {}).get("name", "")
            mid = raw_name[len("models/"):] if raw_name.startswith("models/") else raw_name
            if mid:
                models.append(ModelInfo(
                    id=mid, name=(m or {}).get("displayName") or mid,
                    capabilities=_model_caps(mid)))
        return models

    async def chat(self, messages: list[dict], model: str = "",
                   stream: bool = True) -> AsyncIterator[str]:
        model = self._require(model)
        payload = self._payload(messages)
        path = f"/models/{model}:streamGenerateContent" if stream \
            else f"/models/{model}:generateContent"
        params = {"alt": "sse"} if stream else None
        try:
            async with self._client() as c:
                if stream:
                    async with c.stream("POST", path, json=payload,
                                        params=params) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            text = _gemini_delta_text(line)
                            if text:
                                yield text
                else:
                    r = await c.post(path, json=payload, params=params)
                    r.raise_for_status()
                    yield _gemini_response_text(r.json())
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"Chat failed for provider 'gemini': {exc}") from exc

    async def chat_with_tools(self, messages: list[dict], tools: list[dict],
                              model: str = "") -> tuple[str | None, list[ToolCall]]:
        model = self._require(model)
        payload = self._payload(messages, tools=tools)
        try:
            async with self._client() as c:
                r = await c.post(f"/models/{model}:generateContent", json=payload)
                r.raise_for_status()
                data = r.json()
        except Exception as exc:
            raise ProviderError(
                f"Tool chat failed for provider 'gemini': {exc}") from exc
        texts: list[str] = []
        calls: list[ToolCall] = []
        for part in _gemini_parts(data):
            if "text" in part and part.get("text"):
                texts.append(str(part["text"]))
            elif "functionCall" in part:
                fc = part.get("functionCall") or {}
                args = fc.get("args")
                calls.append(ToolCall(
                    id=str(fc.get("id") or fc.get("name") or ""),
                    name=str(fc.get("name") or ""),
                    arguments=args if isinstance(args, dict) else {},
                ))
        calls = [c for c in calls if c.name]
        return ("".join(texts) or None), calls


def _gemini_parts(data: dict) -> list[dict]:
    candidates = data.get("candidates") or []
    if not candidates:
        return []
    content = candidates[0].get("content") or {}
    return [p for p in (content.get("parts") or []) if isinstance(p, dict)]


def _gemini_response_text(data: dict) -> str:
    return "".join(str(p.get("text") or "") for p in _gemini_parts(data)
                   if "text" in p)


def _gemini_delta_text(line: str) -> str:
    if not line or not line.startswith("data:"):
        return ""
    payload = line[len("data:"):].strip()
    if not payload or payload == "[DONE]":
        return ""
    try:
        chunk = json.loads(payload)
    except ValueError:
        return ""
    return _gemini_response_text(chunk)
