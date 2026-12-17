"""OpenAI adapter (api.openai.com)."""
from __future__ import annotations

import httpx

from app.providers.custom import OpenAICompatibleProvider
from app.providers.base import ProviderCapabilities


class OpenAIProvider(OpenAICompatibleProvider):
    name = "openai"
    base_url = "https://api.openai.com/v1"
    requires_api_key = True

    def __init__(self, api_key: str = "", default_model: str = "",
                 base_url: str = "https://api.openai.com/v1",
                 timeout_s: float = 120.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(base_url=base_url, api_key=api_key,
                         default_model=default_model, timeout_s=timeout_s,
                         transport=transport)
        self.capabilities = ProviderCapabilities(
            streaming=True, vision=True, tool_calling=True)

    def _model_capabilities(self, model_id: str) -> ProviderCapabilities:
        # Inherited prefix heuristics cover the documented vision/tool models
        # (gpt-4o*, gpt-4.1*, gpt-5*, o-series, ...); unknown ids stay False.
        return super()._model_capabilities(model_id)
