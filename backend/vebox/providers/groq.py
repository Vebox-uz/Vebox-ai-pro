"""Groq adapter — OpenAI-compatible chat plus Whisper speech-to-text.

Free plan (Dec 2026): 10 RPM / 100 RPD on chat models after the 2026-12-14 limit
change; `whisper-large-v3(-turbo)` for STT with 1,800 audio-seconds/hour caps.
Llama chat IDs were retired 2026-08-16 — the registry prunes dead IDs.
"""

from __future__ import annotations

import logging

import httpx

from .base import BaseProvider, ProviderError, classify_status, parse_retry_after

log = logging.getLogger("vebox.providers.groq")

BASE_URL = "https://api.groq.com/openai/v1"


class GroqProvider(BaseProvider):
    name = "groq"

    def _headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def _url(self, path: str) -> str:
        return f"{BASE_URL}/{path.lstrip('/')}"

    # ------------------------------------------------------------------
    # Speech-to-text (Whisper)
    # ------------------------------------------------------------------
    async def transcribe(
        self,
        audio: bytes,
        filename: str,
        model: str = "whisper-large-v3-turbo",
        *,
        models: tuple[str, ...] = (),
    ) -> str:
        """Transcribe audio with key rotation across the STT model fallback list."""
        candidate_models = models or (model,)
        if self.pool.is_empty:
            raise ProviderError(self.name, "no API keys configured", retryable=False)

        last_error: ProviderError | None = None
        for stt_model in candidate_models:
            for _ in range(len(self.pool.keys) + 1):
                state = self.pool.acquire()
                if state is None:
                    break
                client = await self.client()
                try:
                    resp = await client.post(
                        self._url("/audio/transcriptions"),
                        headers={"Authorization": f"Bearer {state.key}"},
                        data={"model": stt_model, "response_format": "json"},
                        files={"file": (filename, audio, "application/octet-stream")},
                    )
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    self.pool.report_failure(state.key, error=str(exc))
                    last_error = ProviderError(self.name, f"transport error: {exc}")
                    continue
                if resp.status_code < 400:
                    self.pool.report_success(state.key)
                    data = resp.json()
                    return (data.get("text") or "").strip()
                retryable, _ = classify_status(resp.status_code)
                self.pool.report_failure(
                    state.key,
                    status=resp.status_code,
                    error=f"STT HTTP {resp.status_code}",
                    retry_after=parse_retry_after(resp.headers),
                )
                last_error = ProviderError(
                    self.name, f"STT HTTP {resp.status_code}", status=resp.status_code,
                    retryable=retryable,
                )
                if not retryable:
                    break
        raise last_error or ProviderError(self.name, "transcription failed", retryable=True)
