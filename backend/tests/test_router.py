"""Router failover: invisible cross-provider switching + caching."""

from __future__ import annotations

from typing import AsyncIterator

import pytest

from vebox.cache import ResponseCache
from vebox.keypool import KeyPool
from vebox.providers.base import BaseProvider, ChatResult, ProviderError
from vebox.registry import ModelRegistry
from vebox.router import FALLBACK_MESSAGE, LLMRouter
from vebox.telemetry import Telemetry


class FakeProvider(BaseProvider):
    """Scripted provider: fails N times, then answers."""

    def __init__(self, name: str, script: list[object], pool_keys: tuple[str, ...] = ("k",)) -> None:
        self.name = name
        self.pool = KeyPool(name, pool_keys)
        self.timeout = 1.0
        self._client = None
        self.script = list(script)
        self.calls = 0

    async def client(self):  # pragma: no cover — unused by fakes
        raise NotImplementedError

    async def aclose(self) -> None:
        pass

    def _headers(self, key: str) -> dict[str, str]:
        return {}

    def _url(self, path: str) -> str:
        return path

    async def chat(self, messages, model, *, temperature=0.7, max_tokens=1024) -> ChatResult:
        self.calls += 1
        if not self.script:
            raise ProviderError(self.name, "script exhausted", status=500)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return ChatResult(text=str(step), provider=self.name, model=model)

    async def stream_chat(self, messages, model, **kw) -> AsyncIterator[str]:
        result = await self.chat(messages, model, **kw)
        yield result.text


def build_router(providers: list[FakeProvider]) -> LLMRouter:
    prefs = {p.name: ("m1", "m2", "m3") for p in providers}
    return LLMRouter(
        providers=providers,  # type: ignore[arg-type]
        registry=ModelRegistry(preferences=prefs),
        cache=ResponseCache(max_entries=16, ttl_seconds=60.0),
        telemetry=Telemetry(),
        pools={p.name: p.pool for p in providers},
    )


MESSAGES = [{"role": "user", "content": "hello"}]


@pytest.mark.asyncio
async def test_failover_to_second_provider_on_429():
    p1 = FakeProvider("gemini", [ProviderError("gemini", "429", status=429)])
    p2 = FakeProvider("groq", ["answer from groq"])
    router = build_router([p1, p2])

    result = await router.chat(MESSAGES, use_cache=False)

    assert result.text == "answer from groq"
    assert result.provider == "groq"
    # The router exhausts the provider's model list (3 scripted attempts) before
    # moving to the next provider — failover stays invisible to the user.
    assert p1.calls == 3 and p2.calls == 1
    # Failover + request telemetry recorded on the failing provider.
    assert router.telemetry.providers["gemini"]["failovers"] >= 1
    assert router.telemetry.providers["groq"]["requests"] == 1


@pytest.mark.asyncio
async def test_model_fallback_within_provider():
    # First model raises, second model in the same provider answers.
    p1 = FakeProvider("gemini", [ProviderError("gemini", "model down", status=404), "ok"])
    router = build_router([p1])
    result = await router.chat(MESSAGES, use_cache=False)
    assert result.text == "ok"
    assert p1.calls == 2


@pytest.mark.asyncio
async def test_total_outage_returns_friendly_message():
    p1 = FakeProvider("gemini", [ProviderError("gemini", "429", status=429)] * 3)
    router = build_router([p1])
    result = await router.chat(MESSAGES, use_cache=False)
    assert result.text == FALLBACK_MESSAGE
    assert "429" not in result.text and "provider" not in result.text.lower()


@pytest.mark.asyncio
async def test_response_cache_serves_second_request():
    p1 = FakeProvider("groq", ["cached answer"])
    router = build_router([p1])
    first = await router.chat(MESSAGES)
    second = await router.chat(MESSAGES)
    assert first.text == second.text == "cached answer"
    assert p1.calls == 1  # second call came from cache
    assert router.telemetry.cache["hit"] == 1


@pytest.mark.asyncio
async def test_stream_failover_happens_before_first_delta():
    p1 = FakeProvider("gemini", [ProviderError("gemini", "503", status=503)])
    p2 = FakeProvider("groq", ["streamed answer"])
    router = build_router([p1, p2])
    chunks = [c async for c in router.stream_chat(MESSAGES, use_cache=False)]
    assert "".join(chunks) == "streamed answer"
    assert p2.calls == 1
