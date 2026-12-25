"""Google Gemini adapter (Generative Language API, v1beta).

Free-tier facts (Dec 2026): limits are per *project*, 429 on RPM/RPD breach,
deprecated IDs auto-route — the registry's discovery prunes dead IDs (see
docs/RESEARCH-2026.md §1).
"""

from __future__ import annotations

from typing import Any

from ..keypool import KeyPool
from .base import BaseProvider, ChatResult

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider(BaseProvider):
    name = "gemini"

    def __init__(self, pool: KeyPool, timeout: float = 30.0) -> None:
        super().__init__(pool, timeout)
        self.chat_path_suffix = ""  # built per-call

    def _headers(self, key: str) -> dict[str, str]:
        # Header style works for both generateContent calls and avoids key-in-URL logs.
        return {"x-goog-api-key": key, "Content-Type": "application/json"}

    def _url(self, path: str) -> str:
        return f"{BASE_URL}/{path}"

    def chat_path(self, model: str) -> str:
        return f"models/{model}:generateContent"

    def _chat_payload(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        contents: list[dict[str, Any]] = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                continue
            if role not in {"user", "assistant"}:
                continue
            contents.append(
                {
                    "role": "model" if role == "assistant" else "user",
                    "parts": [{"text": m.get("content") or ""}],
                }
            )
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        return payload

    def _parse_chat(self, data: dict[str, Any], model: str) -> ChatResult:
        candidates = data.get("candidates") or []
        text = ""
        if candidates:
            parts = (candidates[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        usage = data.get("usageMetadata") or {}
        return ChatResult(
            text=text,
            provider=self.name,
            model=model,
            tokens_in=int(usage.get("promptTokenCount") or 0),
            tokens_out=int(usage.get("candidatesTokenCount") or 0),
            latency_ms=float(data.get("_latency_ms") or 0.0),
        )
