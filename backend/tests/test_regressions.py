"""Regressions: TTS rate-limit cost argument and model-level failover."""

import pytest


def test_friendly_rate_limit_accepts_cost():
    from app import _friendly_rate_limit  # noqa: PLC0415 — app import is heavy

    _friendly_rate_limit("regression-user", cost=0.5)  # must not raise TypeError


@pytest.mark.asyncio
async def test_server_error_moves_to_next_model_without_rotating_keys():
    from vebox.keypool import KeyPool
    from vebox.providers.base import ProviderError
    from vebox.providers.gemini import GeminiProvider

    pool = KeyPool(name="gemini", keys=("k1", "k2", "k3"))
    provider = GeminiProvider(pool)
    seen = []

    class Resp:
        status_code = 503
        headers = {}
        text = '{"error": {"message": "overloaded"}}'

        def json(self):
            return {}

    class Client:
        is_closed = False

        async def post(self, url, **kw):
            seen.append(kw["headers"])
            return Resp()

    provider._client = Client()
    with pytest.raises(ProviderError) as info:
        await provider._post_json("models/x:generateContent", {}, attempts=3)
    assert info.value.status == 503 and info.value.retryable
    assert len(seen) == 1  # one call for this model, no key rotation
