"""Multi-key rotation engine.

Any provider env var containing comma-separated keys (``GROQ_API_KEYS="k1,k2,k3"``)
is parsed into a :class:`KeyPool` that provides:

* round-robin selection among healthy keys,
* health scoring (successes raise a key's score, failures lower it),
* cooldown with exponential backoff on ``429`` / quota / ``5xx`` errors
  (honouring ``Retry-After`` when the caller passes it),
* a snapshot for the admin dashboard.

The pool is intentionally synchronous and lock-free: asyncio on a single event loop
serialises access, and all operations are O(1) dict/list work.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

# Status classes that mean "this key is out of budget for a while".
QUOTA_STATUSES = {402, 403, 429}
RETRYABLE_SERVER_STATUSES = {500, 502, 503, 504, 529}

BASE_COOLDOWN_SECONDS = 5.0
MAX_COOLDOWN_SECONDS = 900.0
QUOTA_BASE_COOLDOWN_SECONDS = 60.0
QUOTA_MAX_COOLDOWN_SECONDS = 3600.0


@dataclass
class KeyState:
    """Mutable health record for a single API key."""

    key: str
    successes: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    score: float = 1.0
    cooldown_until: float = 0.0
    last_error: str | None = None
    last_used_at: float = 0.0

    def in_cooldown(self, now: float) -> bool:
        return now < self.cooldown_until


@dataclass
class KeyPool:
    """Round-robin key rotation with health scoring and cooldown."""

    name: str
    keys: tuple[str, ...]
    _cursor: int = 0
    states: dict[str, KeyState] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.states = {k: KeyState(key=k) for k in self.keys}

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------
    def acquire(self, now: float | None = None) -> KeyState | None:
        """Return the next healthy key (round-robin), or ``None`` if all are cooling down.

        Keys are probed starting after the cursor; a key past its cooldown is
        immediately reusable (cooldown is a *probation*, not a permanent ban).
        """
        if not self.keys:
            return None
        now = time.monotonic() if now is None else now
        n = len(self.keys)
        for offset in range(n):
            idx = (self._cursor + offset) % n
            state = self.states[self.keys[idx]]
            if not state.in_cooldown(now):
                self._cursor = (idx + 1) % n
                state.last_used_at = now
                return state
        # Every key is cooling down: return the one whose cooldown ends first
        # so the caller still has a candidate to try (better than hard-failing).
        soonest = min(self.states.values(), key=lambda s: s.cooldown_until)
        self._cursor = (self.keys.index(soonest.key) + 1) % n
        soonest.last_used_at = now
        return soonest

    # ------------------------------------------------------------------
    # Health reporting
    # ------------------------------------------------------------------
    def report_success(self, key: str) -> None:
        state = self.states.get(key)
        if state is None:
            return
        state.successes += 1
        state.consecutive_failures = 0
        state.cooldown_until = 0.0
        state.score = min(1.0, state.score + 0.05)
        state.last_error = None

    def report_failure(
        self,
        key: str,
        status: int | None = None,
        error: str | None = None,
        retry_after: float | None = None,
        now: float | None = None,
    ) -> float:
        """Record a failure and apply a cooldown. Returns the cooldown length applied."""
        state = self.states.get(key)
        if state is None:
            return 0.0
        now = time.monotonic() if now is None else now
        state.failures += 1
        state.consecutive_failures += 1
        state.score = max(0.0, state.score - 0.2)
        state.last_error = error or (f"HTTP {status}" if status else "unknown error")

        quota_like = status in QUOTA_STATUSES
        server_like = status in RETRYABLE_SERVER_STATUSES or status is None

        if quota_like:
            span = min(
                QUOTA_BASE_COOLDOWN_SECONDS * (2 ** min(state.consecutive_failures - 1, 6)),
                QUOTA_MAX_COOLDOWN_SECONDS,
            )
        elif server_like:
            span = min(
                BASE_COOLDOWN_SECONDS * (2 ** min(state.consecutive_failures - 1, 6)),
                MAX_COOLDOWN_SECONDS,
            )
        else:  # 4xx client errors (bad request, model not found) — brief pause only
            span = BASE_COOLDOWN_SECONDS

        if retry_after and retry_after > 0:
            # Respect the server's Retry-After but never beyond the quota ceiling.
            span = max(span, min(retry_after, QUOTA_MAX_COOLDOWN_SECONDS))

        state.cooldown_until = now + span
        return span

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    @property
    def available_count(self) -> int:
        return self.available_count_at(time.monotonic())

    def available_count_at(self, now: float) -> int:
        return sum(1 for s in self.states.values() if not s.in_cooldown(now))

    @property
    def is_empty(self) -> bool:
        return not self.keys

    def snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        return {
            "name": self.name,
            "total": len(self.keys),
            "available": self.available_count,
            "keys": [
                {
                    # Never leak the key itself — only a stable short fingerprint.
                    "fingerprint": _fingerprint(s.key),
                    "score": round(s.score, 3),
                    "successes": s.successes,
                    "failures": s.failures,
                    "cooldown_remaining": round(max(0.0, s.cooldown_until - now), 1),
                    "last_error": s.last_error,
                }
                for s in self.states.values()
            ],
        }


def _fingerprint(key: str) -> str:
    """Stable, non-reversible identifier for admin displays."""
    tail = key[-4:] if len(key) >= 4 else key
    return f"…{tail} (len {len(key)})"
