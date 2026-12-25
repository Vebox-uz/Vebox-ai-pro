"""In-RAM telemetry for the admin dashboard.

Everything is counted in process memory and exposed through ``/admin/telemetry``
*directly on the engine* — the Cloudflare Worker never proxies admin traffic, so
dashboard polling consumes zero Worker request quota (see docs/ARCHITECTURE.md).
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

MAX_LATENCY_SAMPLES = 200
MAX_EVENT_LOG = 200


@dataclass
class Telemetry:
    started_at: float = field(default_factory=time.time)

    requests_total: int = 0
    chat_requests: int = 0
    stt_requests: int = 0
    tts_requests: int = 0
    ws_connections: int = 0

    # provider -> {"requests", "failovers", "errors", "tokens_in", "tokens_out"}
    providers: dict[str, dict[str, int]] = field(
        default_factory=lambda: defaultdict(
            lambda: {
                "requests": 0,
                "failovers": 0,
                "errors": 0,
                "tokens_in": 0,
                "tokens_out": 0,
            }
        )
    )
    error_statuses: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    tool_calls: dict[str, dict[str, int]] = field(
        default_factory=lambda: defaultdict(lambda: {"calls": 0, "errors": 0, "total_ms": 0})
    )
    cache: dict[str, int] = field(
        default_factory=lambda: defaultdict(int)
    )  # hit / miss
    rate_limit_events: int = 0
    quota_rejections: int = 0
    #: Requests politely rejected because the engine was at max concurrency.
    load_shed_events: int = 0
    #: Chat generations currently in flight (concurrency gauge).
    inflight_chats: int = 0
    latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=MAX_LATENCY_SAMPLES))
    recent_events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_EVENT_LOG))

    # ------------------------------------------------------------------
    def record_request(self, kind: str) -> None:
        self.requests_total += 1
        if kind == "chat":
            self.chat_requests += 1
        elif kind == "stt":
            self.stt_requests += 1
        elif kind == "tts":
            self.tts_requests += 1

    def record_provider(self, provider: str, *, request: bool = False, failover: bool = False,
                        error: bool = False, tokens_in: int = 0, tokens_out: int = 0) -> None:
        bucket = self.providers[provider]
        if request:
            bucket["requests"] += 1
        if failover:
            bucket["failovers"] += 1
        if error:
            bucket["errors"] += 1
        bucket["tokens_in"] += tokens_in
        bucket["tokens_out"] += tokens_out

    def record_error(self, status: int | str) -> None:
        self.error_statuses[str(status)] += 1

    def record_tool(self, name: str, *, ok: bool, elapsed_ms: float) -> None:
        bucket = self.tool_calls[name]
        bucket["calls"] += 1
        bucket["total_ms"] += int(elapsed_ms)
        if not ok:
            bucket["errors"] += 1

    def record_cache(self, hit: bool) -> None:
        self.cache["hit" if hit else "miss"] += 1

    def record_latency(self, ms: float) -> None:
        self.latencies_ms.append(ms)

    def record_event(self, kind: str, detail: str) -> None:
        self.recent_events.append({"ts": time.time(), "kind": kind, "detail": detail})

    # ------------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        lat = list(self.latencies_ms)
        lat_sorted = sorted(lat)
        p50 = lat_sorted[len(lat_sorted) // 2] if lat_sorted else 0.0
        p95 = lat_sorted[int(len(lat_sorted) * 0.95)] if lat_sorted else 0.0
        cache_hits = self.cache["hit"]
        cache_total = cache_hits + self.cache["miss"]
        return {
            "uptime_seconds": round(time.time() - self.started_at, 1),
            "requests_total": self.requests_total,
            "chat_requests": self.chat_requests,
            "stt_requests": self.stt_requests,
            "tts_requests": self.tts_requests,
            "ws_connections": self.ws_connections,
            "providers": {k: dict(v) for k, v in self.providers.items()},
            "errors_by_status": dict(self.error_statuses),
            "tools": {
                name: {
                    **bucket,
                    "avg_ms": (bucket["total_ms"] // bucket["calls"]) if bucket["calls"] else 0,
                }
                for name, bucket in self.tool_calls.items()
            },
            "cache": {
                **dict(self.cache),
                "hit_ratio": round(cache_hits / cache_total, 4) if cache_total else 0.0,
            },
            "rate_limit_events": self.rate_limit_events,
            "quota_rejections": self.quota_rejections,
            "load_shed_events": self.load_shed_events,
            "inflight_chats": self.inflight_chats,
            "latency_ms": {
                "samples": len(lat),
                "p50": round(p50, 1),
                "p95": round(p95, 1),
            },
            "recent_events": list(self.recent_events),
        }
