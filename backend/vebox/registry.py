"""Dynamic model registry with automatic discovery.

Model IDs rot fast (Groq retired its Llama chat models in August 2026, Gemini
auto-routes deprecated IDs since December 2026 — see docs/RESEARCH-2026.md), so the
registry keeps an ordered *preference list* per provider and intersects it with what
the provider's ``/models`` endpoint actually serves. Discovery failures fall back to
the static preference list — a model outage must never take the assistant down.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger("vebox.registry")

DISCOVERY_TTL_SECONDS = 6 * 3600.0

DISCOVERY_ENDPOINTS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
    "groq": "https://api.groq.com/openai/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
}


@dataclass
class ModelRegistry:
    """Provider → ordered usable model list, refreshed from live discovery."""

    preferences: dict[str, tuple[str, ...]]
    _cache: dict[str, tuple[float, tuple[str, ...]]] = field(default_factory=dict)

    def models_for(self, provider: str) -> tuple[str, ...]:
        """Preference list intersected with the latest discovery (if fresh)."""
        pref = self.preferences.get(provider, ())
        entry = self._cache.get(provider)
        if entry and time.monotonic() - entry[0] < DISCOVERY_TTL_SECONDS:
            discovered = entry[1]
            if discovered:
                # Preference order wins; discovery's job is to *prune* dead IDs,
                # not to surprise us with models we never validated.
                ordered = tuple(m for m in pref if m in discovered)
                return ordered or pref
        return pref

    async def refresh(self, client: httpx.AsyncClient) -> None:
        """Best-effort discovery refresh for every provider with a known endpoint."""
        for provider, url in DISCOVERY_ENDPOINTS.items():
            if provider not in self.preferences:
                continue
            try:
                resp = await client.get(url, timeout=10.0)
                resp.raise_for_status()
                ids = _extract_model_ids(provider, resp.json())
                if ids:
                    self._cache[provider] = (time.monotonic(), tuple(ids))
                    pref = self.preferences.get(provider, ())
                    live = [m for m in pref if m in ids]
                    dead = [m for m in pref if m not in ids]
                    if dead:
                        log.info(
                            "discovery: %s models not currently served: %s",
                            provider,
                            ", ".join(dead),
                        )
                    if pref and not live:
                        log.warning(
                            "discovery: none of the preferred %s models are live; "
                            "keeping preference list as-is",
                            provider,
                        )
            except Exception as exc:  # noqa: BLE001 — discovery must never be fatal
                log.info("discovery failed for %s: %s", provider, exc)

    def seed(self, provider: str, model_ids: list[str]) -> None:
        """Test helper: inject a discovery result."""
        self._cache[provider] = (time.monotonic(), tuple(model_ids))


def _extract_model_ids(provider: str, payload: Any) -> list[str]:
    ids: list[str] = []
    if provider == "gemini":
        for item in payload.get("models", []) if isinstance(payload, dict) else []:
            name = item.get("name", "")
            if name.startswith("models/"):
                name = name[len("models/"):]
            if name:
                ids.append(name)
    else:  # groq / openrouter — OpenAI-style {data: [{id}]}
        for item in payload.get("data", []) if isinstance(payload, dict) else []:
            mid = item.get("id")
            if mid:
                ids.append(mid)
    return ids
