"""Bounded in-RAM caches: exact + semantic response cache and per-user context memory.

Both structures are hard-bounded (entries + TTL) so a long-lived process on a
16 GB host can never be OOM-killed by cache growth — a lesson carried over from
HF Spaces CPU/ZeroGPU zombie/OOM post-mortems (see docs/RESEARCH-2026.md).
"""

from __future__ import annotations

import hashlib
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

T = TypeVar("T")

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WS_RE = re.compile(r"\s+", re.UNICODE)


def normalize_for_semantic_key(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace.

    Cheap exact-ish normalization that catches the most common duplicate phrasing
    ("What time is it?" vs "what time is it") without an embedding model.
    """
    return _WS_RE.sub(" ", _PUNCT_RE.sub(" ", text.lower())).strip()


@dataclass
class TTLLRUCache(Generic[T]):
    """Thread-safe-enough (single event loop) TTL + LRU cache with a hard entry cap."""

    max_entries: int = 512
    ttl_seconds: float = 600.0
    hits: int = 0
    misses: int = 0
    _store: OrderedDict[str, tuple[float, T]] = field(default_factory=OrderedDict)

    def get(self, key: str, now: float | None = None) -> T | None:
        now = time.monotonic() if now is None else now
        item = self._store.get(key)
        if item is None:
            self.misses += 1
            return None
        expires_at, value = item
        if now >= expires_at:
            del self._store[key]
            self.misses += 1
            return None
        self._store.move_to_end(key)
        self.hits += 1
        return value

    def set(self, key: str, value: T, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        if key in self._store:
            del self._store[key]
        self._store[key] = (now + self.ttl_seconds, value)
        while len(self._store) > self.max_entries:
            self._store.popitem(last=False)  # evict least-recently-used

    def clear(self) -> None:
        self._store.clear()

    @property
    def hit_ratio(self) -> float:
        total = self.hits + self.misses
        return (self.hits / total) if total else 0.0

    def stats(self) -> dict[str, Any]:
        return {
            "entries": len(self._store),
            "max_entries": self.max_entries,
            "hits": self.hits,
            "misses": self.misses,
            "hit_ratio": round(self.hit_ratio, 4),
        }


class ResponseCache:
    """Combined exact + semantic response cache for LLM/STT/TTS results."""

    def __init__(self, max_entries: int = 512, ttl_seconds: float = 600.0) -> None:
        self.exact: TTLLRUCache[str] = TTLLRUCache(max_entries, ttl_seconds)
        self.semantic: TTLLRUCache[str] = TTLLRUCache(max_entries, ttl_seconds)

    @staticmethod
    def exact_key(messages: list[dict[str, Any]], model_class: str) -> str:
        """Hash the full message list + a model-class tag (provider-agnostic)."""
        blob = repr((model_class, messages)).encode("utf-8", "ignore")
        return hashlib.sha256(blob).hexdigest()

    @staticmethod
    def semantic_key(last_user_text: str) -> str:
        normalized = normalize_for_semantic_key(last_user_text)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def get(self, exact_key: str, semantic_key: str | None = None) -> str | None:
        value = self.exact.get(exact_key)
        if value is not None:
            return value
        if semantic_key:
            return self.semantic.get(semantic_key)
        return None

    def set(self, exact_key: str, semantic_key: str | None, response: str) -> None:
        # Never cache tool-loop intermediates or empty answers.
        if not response:
            return
        self.exact.set(exact_key, response)
        if semantic_key:
            self.semantic.set(semantic_key, response)

    def stats(self) -> dict[str, Any]:
        return {"exact": self.exact.stats(), "semantic": self.semantic.stats()}


# ----------------------------------------------------------------------
# Per-user RAM context (working memory)
# ----------------------------------------------------------------------

@dataclass
class UserContext:
    user_id: str
    turns: list[dict[str, str]] = field(default_factory=list)
    touched_at: float = 0.0


class UserMemory:
    """Bounded, RAM-resident working-memory snapshot for active users.

    Active users get instant voice turns without touching PostgreSQL; idle entries
    are evicted cleanly (LRU by touch time) once ``max_users`` is exceeded.
    """

    def __init__(self, max_users: int = 500, max_turns: int = 40) -> None:
        self.max_users = max_users
        self.max_turns = max_turns
        self._users: OrderedDict[str, UserContext] = OrderedDict()

    def get(self, user_id: str) -> list[dict[str, str]]:
        ctx = self._users.get(user_id)
        if ctx is None:
            return []
        self._users.move_to_end(user_id)
        return list(ctx.turns)

    def append(self, user_id: str, role: str, content: str) -> None:
        now = time.monotonic()
        ctx = self._users.get(user_id)
        if ctx is None:
            ctx = UserContext(user_id=user_id, touched_at=now)
            self._users[user_id] = ctx
            while len(self._users) > self.max_users:
                self._users.popitem(last=False)  # evict least-recently-active user
        else:
            self._users.move_to_end(user_id)
        ctx.touched_at = now
        ctx.turns.append({"role": role, "content": content})
        # Keep only the most recent turns (each turn = user + assistant pair).
        if len(ctx.turns) > self.max_turns * 2:
            del ctx.turns[: len(ctx.turns) - self.max_turns * 2]

    def drop(self, user_id: str) -> None:
        self._users.pop(user_id, None)

    def clear(self) -> None:
        self._users.clear()

    def stats(self) -> dict[str, Any]:
        return {
            "active_users": len(self._users),
            "max_users": self.max_users,
            "max_turns": self.max_turns,
            "resident_turns": sum(len(c.turns) for c in self._users.values()),
        }
