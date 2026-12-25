"""OpenRouter adapter — OpenAI-compatible chat over `:free` models.

Free-plan facts (Dec 2026): 20 req/min, 50 req/day until $10 lifetime credits
(then 1,000/day); daily counter resets 00:00 UTC; `X-RateLimit-*` headers on 429.
Never list paid fallbacks — this adapter only ever requests `:free`/router models.
"""

from __future__ import annotations

from typing import Any

from ..keypool import KeyPool
from .base import BaseProvider

BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterProvider(BaseProvider):
    name = "openrouter"

    def __init__(self, pool: KeyPool, timeout: float = 30.0) -> None:
        super().__init__(pool, timeout)
        # Identification headers recommended by OpenRouter for app attribution.
        self.extra_headers = {
            "HTTP-Referer": "https://ai.vebox.uz",
            "X-Title": "VeboxAI",
        }

    def _headers(self, key: str) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        headers.update(self.extra_headers)
        return headers

    def _url(self, path: str) -> str:
        return f"{BASE_URL}/{path.lstrip('/')}"

    def _chat_payload(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        # Safety: refuse paid models even if misconfigured.
        if not (model.endswith(":free") or model == "openrouter/free"):
            payload["model"] = "openrouter/free"
        return payload
