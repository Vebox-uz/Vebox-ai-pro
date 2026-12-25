"""Tool registry: uniform JSON-schema descriptions + safe execution.

All tools return short, speakable results (never raw HTML) and are treated as
untrusted input by the prompt's injection-defence rules.
"""

from __future__ import annotations

import inspect
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

log = logging.getLogger("vebox.tools")

TOOL_TIMEOUT_SECONDS = 12.0


class ToolError(Exception):
    """Friendly tool failure — the message is safe to show the model/user."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Awaitable[str]]


_REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, parameters: dict[str, Any]) -> Callable:
    """Decorator registering an async function as a voice tool."""

    def wrap(fn: Callable[..., Awaitable[str]]) -> Callable[..., Awaitable[str]]:
        _REGISTRY[name] = Tool(
            name=name,
            description=description,
            parameters=parameters,
            handler=fn,
        )
        return fn

    return wrap


def get(name: str) -> Tool | None:
    return _REGISTRY.get(name)


def all_tools() -> list[Tool]:
    return list(_REGISTRY.values())


def schemas() -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description, "parameters": t.parameters}
        for t in _REGISTRY.values()
    ]


async def execute(name: str, args: dict[str, Any] | None) -> str:
    """Run a tool with a timeout; always return a speakable string."""
    entry = _REGISTRY.get(name)
    if entry is None:
        raise ToolError(f"Unknown tool: {name}")
    args = args or {}
    # Only pass arguments the handler declares.
    sig = inspect.signature(entry.handler)
    kwargs = {k: v for k, v in args.items() if k in sig.parameters}
    started = time.monotonic()
    try:
        result = await asyncio_wait(entry.handler(**kwargs), TOOL_TIMEOUT_SECONDS)
    except ToolError:
        _record(name, ok=False, started=started)
        raise
    except Exception as exc:  # noqa: BLE001
        _record(name, ok=False, started=started)
        log.info("tool %s failed: %s", name, exc)
        raise ToolError("That tool could not complete right now.") from exc
    _record(name, ok=True, started=started)
    return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)


def _record(name: str, *, ok: bool, started: float) -> None:
    telemetry = _REGISTRY_TELEMETRY.get("current")
    if telemetry is not None:
        telemetry.record_tool(name, ok=ok, elapsed_ms=(time.monotonic() - started) * 1000)


# Set by the app at startup so tools can record telemetry without circular imports.
_REGISTRY_TELEMETRY: dict[str, Any] = {"current": None}


def bind_telemetry(telemetry: Any) -> None:
    _REGISTRY_TELEMETRY["current"] = telemetry


async def asyncio_wait(awaitable: Awaitable[str], timeout: float) -> str:
    import asyncio  # noqa: PLC0415

    return await asyncio.wait_for(awaitable, timeout)
