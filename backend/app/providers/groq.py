"""Groq adapter (api.groq.com/openai/v1 — OpenAI-compatible)."""
from __future__ import annotations

import httpx

from app.providers.custom import OpenAICompatibleProvider
from app.providers.base import ProviderCapabilities


class GroqProvider(OpenAICompatibleProvider):
    name = "groq"
    base_url = "https://api.groq.com/openai/v1"
    requires_api_key = True

    def __init__(self, api_key: str = "", default_model: str = "",
                 base_url: str = "https://api.groq.com/openai/v1",
                 timeout_s: float = 120.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(base_url=base_url, api_key=api_key,
                         default_model=default_model, timeout_s=timeout_s,
                         transport=transport)
        # Provider-level summary is model-dependent on Groq (not every hosted
        # model accepts images/tools); per-model flags come from
        # _model_capabilities below.
        self.capabilities = ProviderCapabilities(
            streaming=True, vision=False, tool_calling=False)

    def _model_capabilities(self, model_id: str) -> ProviderCapabilities:
        mid = model_id.lower().split("/")[-1]
        vision = (
            "vision" in mid
            or mid.startswith("llama-3.2-11b-vision")
            or mid.startswith("llama-3.2-90b-vision")
            or mid.startswith("meta-llama/llama-4")
            or mid.startswith("llama-4")
        )
        tool_calling = any(mid.startswith(p) for p in (
            "llama-3.1", "llama-3.3", "llama-4", "mixtral", "mistral",
            "qwen", "deepseek", "gpt-oss",
        )) and "vision" not in mid.replace("-vision-preview", "")
        # Vision-preview Llama 3.2 models do not accept tool calls.
        if "vision" in mid:
            tool_calling = False
        return ProviderCapabilities(streaming=True, vision=vision,
                                    tool_calling=tool_calling)
