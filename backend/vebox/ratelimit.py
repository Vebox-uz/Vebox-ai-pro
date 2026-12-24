"""Friendly soft rate limiting.

Token-bucket per user: bursts are absorbed, sustained abuse is slowed down with a
*polite* message and ``Retry-After`` instead of a hard abort — right-sized for
friends and small invite cohorts.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


class RateLimitExceeded(Exception):
    """Raised when a user is over their soft budget."""

    def __init__(self, retry_after_seconds: float) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            f"You're sending messages a little faster than the assistant can keep up. "
            f"Please try again in {max(1, int(retry_after_seconds))} seconds."
        )


@dataclass
class _Bucket:
    tokens: float
    updated_at: float


@dataclass
class SoftRateLimiter:
    """Per-user token bucket with a friendly backoff."""

    capacity: float = 20.0
    refill_per_sec: float = 0.5
    _buckets: dict[str, _Bucket] = field(default_factory=dict)

    def _bucket(self, user_id: str) -> _Bucket:
        now = time.monotonic()
        bucket = self._buckets.get(user_id)
        if bucket is None:
            bucket = _Bucket(tokens=self.capacity, updated_at=now)
            self._buckets[user_id] = bucket
            # Bounded memory: drop the oldest half if the map grows too large.
            if len(self._buckets) > 5_000:
                oldest = sorted(self._buckets.items(), key=lambda kv: kv[1].updated_at)
                for uid, _ in oldest[: len(oldest) // 2]:
                    del self._buckets[uid]
            return bucket
        elapsed = now - bucket.updated_at
        bucket.tokens = min(self.capacity, bucket.tokens + elapsed * self.refill_per_sec)
        bucket.updated_at = now
        return bucket

    def check(self, user_id: str, cost: float = 1.0) -> None:
        """Consume ``cost`` tokens or raise :class:`RateLimitExceeded`."""
        bucket = self._bucket(user_id)
        if bucket.tokens >= cost:
            bucket.tokens -= cost
            return
        deficit = cost - bucket.tokens
        retry_after = deficit / self.refill_per_sec if self.refill_per_sec > 0 else 60.0
        raise RateLimitExceeded(retry_after)

    def try_check(self, user_id: str, cost: float = 1.0) -> bool:
        """Non-raising variant for soft paths (e.g. telemetry polling)."""
        try:
            self.check(user_id, cost)
            return True
        except RateLimitExceeded:
            return False
