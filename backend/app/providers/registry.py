"""Provider registry.

Phase 1 shipped the Ollama adapter (real, local-first). Phase 3 adds the
cloud adapters behind this same interface: OpenAI, Anthropic, Gemini, Groq,
and arbitrary OpenAI-compatible endpoints ("custom").

``cfg`` keys: ``base_url``, ``model``, ``api_key`` (resolved server-side
from the secret store by the API layer — never persisted in settings).
An optional ``transport`` may be passed for tests.
"""
from __future__ import annotations

import httpx

from app.config import settings
from app.providers.anthropic import AnthropicProvider
from app.providers.base import LLMProvider
from app.providers.custom import CustomProvider
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai import OpenAIProvider

PROVIDER_IDS = ("ollama", "openai", "anthropic", "gemini", "groq", "custom")

_META: dict[str, dict] = {
    "ollama": {
        "label": "Ollama (local)", "phase": 1,
        "capabilities": {"streaming": True, "vision": "model-dependent",
                         "tool_calling": "model-dependent"},
        "requires_api_key": False,
    },
    "openai": {
        "label": "OpenAI", "phase": 3,
        "capabilities": {"streaming": True, "vision": "model-dependent",
                         "tool_calling": True},
        "requires_api_key": True,
    },
    "anthropic": {
        "label": "Anthropic (Claude)", "phase": 3,
        "capabilities": {"streaming": True, "vision": True,
                         "tool_calling": True},
        "requires_api_key": True,
    },
    "gemini": {
        "label": "Google Gemini", "phase": 3,
        "capabilities": {"streaming": True, "vision": True,
                         "tool_calling": True},
        "requires_api_key": True,
    },
    "groq": {
        "label": "Groq", "phase": 3,
        "capabilities": {"streaming": True, "vision": "model-dependent",
                         "tool_calling": "model-dependent"},
        "requires_api_key": True,
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)", "phase": 3,
        "capabilities": {"streaming": True, "vision": "model-dependent",
                         "tool_calling": "model-dependent"},
        "requires_api_key": False,
    },
}

DEFAULT_BASE_URLS: dict[str, str] = {
    "ollama": "",  # resolved from settings.ollama_url at call time
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "groq": "https://api.groq.com/openai/v1",
    "custom": "",
}


def get_provider(name: str, cfg: dict | None = None, *,
                 transport: httpx.AsyncBaseTransport | None = None) -> LLMProvider:
    cfg = cfg or {}
    transport = transport or cfg.get("transport")
    base_url = cfg.get("base_url") or ""
    model = cfg.get("model") or ""
    api_key = cfg.get("api_key") or ""
    timeout_s = settings.request_timeout_s

    if name == "ollama":
        return OllamaProvider(
            base_url=base_url or settings.ollama_url,
            default_model=model or settings.ollama_model,
            timeout_s=timeout_s, transport=transport)
    if name == "openai":
        return OpenAIProvider(
            api_key=api_key, default_model=model,
            base_url=base_url or DEFAULT_BASE_URLS["openai"],
            timeout_s=timeout_s, transport=transport)
    if name == "anthropic":
        return AnthropicProvider(
            api_key=api_key, default_model=model,
            base_url=base_url or DEFAULT_BASE_URLS["anthropic"],
            timeout_s=timeout_s, transport=transport)
    if name == "gemini":
        return GeminiProvider(
            api_key=api_key, default_model=model,
            base_url=base_url or DEFAULT_BASE_URLS["gemini"],
            timeout_s=timeout_s, transport=transport)
    if name == "groq":
        return GroqProvider(
            api_key=api_key, default_model=model,
            base_url=base_url or DEFAULT_BASE_URLS["groq"],
            timeout_s=timeout_s, transport=transport)
    if name == "custom":
        return CustomProvider(
            base_url=base_url, api_key=api_key, default_model=model,
            timeout_s=timeout_s, transport=transport)
    raise ValueError(
        f"Unknown provider '{name}'. Available providers: "
        f"{', '.join(PROVIDER_IDS)}.")


def available_providers() -> list[dict]:
    return [
        {"id": pid, "label": _META[pid]["label"], "phase": _META[pid]["phase"],
         "capabilities": dict(_META[pid]["capabilities"]),
         "requires_api_key": _META[pid]["requires_api_key"]}
        for pid in PROVIDER_IDS
    ]


def provider_meta(provider_id: str) -> dict | None:
    meta = _META.get(provider_id)
    if meta is None:
        return None
    return {"id": provider_id, "label": meta["label"], "phase": meta["phase"],
            "capabilities": dict(meta["capabilities"]),
            "requires_api_key": meta["requires_api_key"]}
