"""Key pool: round-robin, health scoring, cooldown semantics."""

from __future__ import annotations

from vebox.keypool import KeyPool


def test_round_robin_cycles_keys():
    pool = KeyPool("groq", ("k1", "k2", "k3"))
    picks = [pool.acquire().key for _ in range(6)]
    assert picks == ["k1", "k2", "k3", "k1", "k2", "k3"]


def test_empty_pool_returns_none():
    pool = KeyPool("gemini", ())
    assert pool.acquire() is None
    assert pool.is_empty


def test_429_applies_cooldown_and_skips_key():
    pool = KeyPool("groq", ("k1", "k2"))
    now = 1000.0
    first = pool.acquire(now=now)
    assert first.key == "k1"
    span = pool.report_failure("k1", status=429, error="rate limited", now=now)
    assert span > 0
    # k1 is cooling down → next acquire must pick k2.
    second = pool.acquire(now=now + 1)
    assert second.key == "k2"
    assert pool.available_count_at(now + 1) == 1


def test_retry_after_is_respected():
    pool = KeyPool("groq", ("k1",))
    now = 500.0
    span = pool.report_failure("k1", status=429, retry_after=120.0, now=now)
    assert span >= 120.0
    assert pool.acquire(now=now + 60) is not None  # still returns a candidate…
    # …but the key remains in cooldown until the window passes.
    assert pool.states["k1"].in_cooldown(now + 60)
    assert not pool.states["k1"].in_cooldown(now + 121)


def test_success_resets_failures_and_cooldown():
    pool = KeyPool("groq", ("k1",))
    now = 0.0
    pool.report_failure("k1", status=503, now=now)
    assert pool.states["k1"].consecutive_failures == 1
    pool.report_success("k1")
    assert pool.states["k1"].consecutive_failures == 0
    assert pool.states["k1"].cooldown_until == 0.0
    assert pool.states["k1"].score >= 0.85  # recovered after a single failure


def test_exponential_backoff_grows_for_repeated_quota_errors():
    pool = KeyPool("gemini", ("k1",))
    now = 0.0
    spans = [pool.report_failure("k1", status=429, now=now + i) for i in range(4)]
    assert spans[3] > spans[0]
    assert spans[-1] <= 3600.0


def test_snapshot_never_leaks_key_material():
    pool = KeyPool("openrouter", ("sk-secret-key-123456",))
    snap = pool.snapshot()
    blob = repr(snap)
    assert "sk-secret-key-123456" not in blob
    assert snap["keys"][0]["fingerprint"].endswith("(len 20)")
    assert snap["total"] == 1
