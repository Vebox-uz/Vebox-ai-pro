"""Ordered cross-provider failover router.

Chat requests flow: response cache → provider chain (Gemini → Groq → OpenRouter).
Within a provider the model registry's ordered list is tried; on 429/5xx/timeouts
the router silently moves to the next key, model, or provider. Users never see an
upstream error string — failover is invisible, and a total outage degrades to a
friendly message (docs/ARCHITECTURE.md §hard rules).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import AsyncIterator

from .cache import ResponseCache
from .keypool import KeyPool
from .providers.base import BaseProvider, ChatResult, ProviderError
from .registry import ModelRegistry
from .telemetry import Telemetry

log = logging.getLogger("vebox.router")

FALLBACK_MESSAGE = (
    "I'm having trouble reaching my brain right now — give me a few seconds and "
    "try that again."
)


@dataclass
class RouterConfig:
    temperature: float = 0.7
    max_tokens: int = 1024
    max_provider_attempts: int = 3  # per provider: distinct models to try


@dataclass
class LLMRouter:
    """Failover-capable chat router over an ordered provider chain."""

    providers: list[BaseProvider]
    registry: ModelRegistry
    cache: ResponseCache
    telemetry: Telemetry
    pools: dict[str, KeyPool] = field(default_factory=dict)
    config: RouterConfig = field(default_factory=RouterConfig)

    # ------------------------------------------------------------------
    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        semantic_key: str | None = None,
        use_cache: bool = True,
    ) -> ChatResult:
        """Non-streaming chat with cache + full failover chain."""
        started = time.monotonic()
        exact_key = ResponseCache.exact_key(messages, "chat")

        if use_cache:
            cached = self.cache.get(exact_key, semantic_key)
            if cached is not None:
                self.telemetry.record_cache(hit=True)
                return ChatResult(text=cached, provider="cache", model="cache")
            self.telemetry.record_cache(hit=False)

        last_error: ProviderError | None = None
        failovers = 0

        for provider in self.providers:
            models = self.registry.models_for(provider.name)
            if not models:
                continue
            for model in models[: self.config.max_provider_attempts]:
                try:
                    result = await provider.chat(
                        messages,
                        model,
                        temperature=self.config.temperature,
                        max_tokens=self.config.max_tokens,
                    )
                except ProviderError as exc:
                    last_error = exc
                    self.telemetry.record_provider(
                        provider.name, request=True, error=True,
                    )
                    self.telemetry.record_error(exc.status or "net")
                    self.telemetry.record_event(
                        "provider_error", f"{provider.name}: {exc}"
                    )
                    log.info("provider %s failed (%s); failing over", provider.name, exc)
                    if failovers > 0 or exc.status in {429, 500, 502, 503, 504, 529}:
                        self.telemetry.record_provider(provider.name, failover=True)
                    failovers += 1
                    if not exc.retryable:
                        break  # next provider entirely (e.g. misconfigured key)
                    continue

                if result.text:
                    self.telemetry.record_provider(
                        provider.name,
                        request=True,
                        tokens_in=result.tokens_in,
                        tokens_out=result.tokens_out,
                    )
                    if failovers:
                        self.telemetry.record_event(
                            "failover_ok", f"served by {provider.name}/{result.model}"
                        )
                    if use_cache:
                        self.cache.set(exact_key, semantic_key, result.text)
                    result.latency_ms = (time.monotonic() - started) * 1000
                    return result
                # Empty answer → treat as soft failure, try next model/provider.
                last_error = ProviderError(provider.name, "empty completion")
                failovers += 1

        log.error("all providers exhausted: %s", last_error)
        self.telemetry.record_event("outage", str(last_error or "no providers"))
        return ChatResult(text=FALLBACK_MESSAGE, provider="none", model="none")

    # ------------------------------------------------------------------
    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        semantic_key: str | None = None,
        use_cache: bool = True,
    ) -> AsyncIterator[str]:
        """Streaming chat: failover happens *before* the first delta reaches the user."""
        started = time.monotonic()
        exact_key = ResponseCache.exact_key(messages, "chat")

        if use_cache:
            cached = self.cache.get(exact_key, semantic_key)
            if cached is not None:
                self.telemetry.record_cache(hit=True)
                yield cached
                return
            self.telemetry.record_cache(hit=False)

        collected: list[str] = []
        last_error: ProviderError | None = None
        failovers = 0

        for provider in self.providers:
            models = self.registry.models_for(provider.name)
            if not models:
                continue
            for model in models[: self.config.max_provider_attempts]:
                try:
                    first = True
                    async for delta in provider.stream_chat(
                        messages,
                        model,
                        temperature=self.config.temperature,
                        max_tokens=self.config.max_tokens,
                    ):
                        if not delta:
                            continue
                        if first:
                            self.telemetry.record_provider(
                                provider.name,
                                request=True,
                                failover=bool(failovers),
                            )
                            first = False
                        collected.append(delta)
                        yield delta
                    if collected:
                        if failovers:
                            self.telemetry.record_event(
                                "failover_ok", f"stream served by {provider.name}"
                            )
                        full = "".join(collected)
                        if use_cache:
                            self.cache.set(exact_key, semantic_key, full)
                        self.telemetry.record_latency(
                            (time.monotonic() - started) * 1000
                        )
                        return
                except ProviderError as exc:
                    last_error = exc
                    self.telemetry.record_provider(provider.name, request=True, error=True)
                    self.telemetry.record_error(exc.status or "net")
                    failovers += 1
                    if not exc.retryable:
                        break
                    # Pre-first-delta failure → safe to failover silently.
                    # Post-first-delta the client already received text; re-raise
                    # so the session layer can finish with what it has.
                    if collected:
                        raise
                    continue

        if collected:
            yield "".join(collected)
            return
        log.error("stream: all providers exhausted: %s", last_error)
        yield FALLBACK_MESSAGE
