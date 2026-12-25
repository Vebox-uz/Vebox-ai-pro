"""Provider abstraction shared by Gemini, Groq, and OpenRouter adapters."""

from __future__ import annotations

import abc
import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator

import httpx

from ..keypool import QUOTA_STATUSES, RETRYABLE_SERVER_STATUSES, KeyPool, KeyState

log = logging.getLogger("vebox.providers")

# Statuses where trying another key/provider is pointless (bad request, auth
# config errors) versus retryable ones.
FATAL_CLIENT_STATUSES = {400, 401, 404, 413, 422}


class ProviderError(Exception):
    """Structured upstream failure the router can act on."""

    def __init__(
        self,
        provider: str,
        message: str,
        status: int | None = None,
        *,
        retryable: bool = True,
        retry_after: float | None = None,
    ) -> None:
        self.provider = provider
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after
        super().__init__(f"[{provider}] {message}")


@dataclass
class ChatResult:
    text: str
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: float = 0.0


def classify_status(status: int) -> tuple[bool, bool]:
    """Return ``(retryable, quota_like)`` for an HTTP status."""
    if status in QUOTA_STATUSES:
        return True, True
    if status in RETRYABLE_SERVER_STATUSES:
        return True, False
    if status in FATAL_CLIENT_STATUSES:
        return False, False
    return True, False


def parse_retry_after(headers: httpx.Headers) -> float | None:
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


class BaseProvider(abc.ABC):
    """HTTP provider with key rotation baked in."""

    name: str = "base"
    requires_keys: bool = True

    def __init__(self, pool: KeyPool, timeout: float = 30.0) -> None:
        self.pool = pool
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    # ------------------------------------------------------------------
    async def client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(self.timeout))
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    # ------------------------------------------------------------------
    @abc.abstractmethod
    def _headers(self, key: str) -> dict[str, str]: ...

    @abc.abstractmethod
    def _url(self, path: str) -> str: ...

    async def _post_json(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        attempts: int | None = None,
    ) -> dict[str, Any]:
        """POST with key rotation: walk the pool until one key succeeds."""
        if self.pool.is_empty and self.requires_keys:
            raise ProviderError(self.name, "no API keys configured", retryable=False)

        max_attempts = attempts or (len(self.pool.keys) + 1)
        last_error: ProviderError | None = None

        for _ in range(max(1, max_attempts)):
            state: KeyState | None = self.pool.acquire()
            if state is None:
                break
            client = await self.client()
            started = time.monotonic()
            try:
                resp = await client.post(
                    self._url(path),
                    json=payload,
                    headers=self._headers(state.key),
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                self.pool.report_failure(state.key, status=None, error=str(exc))
                # Timeouts are model-level: retrying every key would multiply the
                # wait (keys × timeout). Fail over to the next model instead.
                raise ProviderError(self.name, f"transport error: {exc}") from exc

            elapsed_ms = (time.monotonic() - started) * 1000
            if resp.status_code < 400:
                self.pool.report_success(state.key)
                data = resp.json()
                data.setdefault("_latency_ms", elapsed_ms)
                return data

            retryable, quota_like = classify_status(resp.status_code)
            retry_after = parse_retry_after(resp.headers)
            self.pool.report_failure(
                state.key,
                status=resp.status_code,
                error=_error_summary(resp),
                retry_after=retry_after,
            )
            last_error = ProviderError(
                self.name,
                _error_summary(resp),
                status=resp.status_code,
                retryable=retryable,
                retry_after=retry_after,
            )
            if not retryable:
                raise last_error
            if not quota_like:
                # 5xx = the model is busy, not this key: next model, no key rotation.
                raise last_error
            # quota-like (429) → immediately try the next key
            await asyncio.sleep(0.05)

        raise last_error or ProviderError(self.name, "no keys available", retryable=True)

    # ------------------------------------------------------------------
    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> ChatResult:
        payload = self._chat_payload(messages, model, temperature, max_tokens)
        data = await self._post_json(self.chat_path(model), payload)
        return self._parse_chat(data, model)

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        """Yield text deltas. Subclasses may override for true SSE streaming."""
        result = await self.chat(messages, model, temperature=temperature, max_tokens=max_tokens)
        yield result.text

    # ------------------------------------------------------------------
    # Payload / parse hooks (OpenAI-compatible by default)
    # ------------------------------------------------------------------
    chat_path_suffix = "/chat/completions"

    def chat_path(self, model: str) -> str:  # noqa: ARG002 - signature symmetry
        return self.chat_path_suffix

    def _chat_payload(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        return {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }

    def _parse_chat(self, data: dict[str, Any], model: str) -> ChatResult:
        choices = data.get("choices") or []
        text = ""
        if choices:
            msg = choices[0].get("message") or {}
            text = (msg.get("content") or "").strip()
        usage = data.get("usage") or {}
        return ChatResult(
            text=text,
            provider=self.name,
            model=model,
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            latency_ms=float(data.get("_latency_ms") or 0.0),
        )


def _error_summary(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error")
        if isinstance(err, dict):
            return f"HTTP {resp.status_code}: {err.get('message') or err.get('code') or 'error'}"
        if isinstance(err, str):
            return f"HTTP {resp.status_code}: {err}"
    except Exception:  # noqa: BLE001
        pass
    return f"HTTP {resp.status_code}"
