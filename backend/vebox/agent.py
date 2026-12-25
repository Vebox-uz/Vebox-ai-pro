"""Provider-agnostic tool-loop agent.

Native tool-calling formats differ per provider (OpenAI vs Gemini), so VeboxAI
uses one uniform protocol: the model emits ``TOOL: {"name": ..., "args": {...}}``
on a line by itself; the agent executes it and feeds a ``TOOLRESULT: ...`` line
back. Tool output is re-injected as *data* (the system prompt's injection
defence applies). The loop is bounded (``max_rounds``) so a misbehaving model
can never spin.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from .providers.base import ProviderError
from .router import LLMRouter
from .tools import ToolError, execute

log = logging.getLogger("vebox.agent")

TOOL_LINE_RE = re.compile(
    r"^\s*TOOL:\s*(\{.*\})\s*$", re.DOTALL | re.MULTILINE
)
MAX_ROUNDS = 3
TOOL_RESULT_LIMIT = 1500


def _find_tool_call(text: str) -> tuple[str, dict[str, Any]] | None:
    """Extract the last complete TOOL: JSON object from a model reply."""
    matches = TOOL_LINE_RE.findall(text)
    if not matches:
        return None
    try:
        payload = json.loads(matches[-1])
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or "name" not in payload:
        return None
    args = payload.get("args") or {}
    if not isinstance(args, dict):
        args = {}
    return str(payload["name"]), args


def _strip_tool_lines(text: str) -> str:
    return TOOL_LINE_RE.sub("", text).strip()


@dataclass
class AgentResult:
    text: str
    tool_calls: list[str] = field(default_factory=list)
    rounds: int = 0
    provider: str = "none"
    model: str = "none"


class Agent:
    def __init__(self, router: LLMRouter) -> None:
        self.router = router

    # ------------------------------------------------------------------
    async def run(self, messages: list[dict[str, str]], *, semantic_key: str | None = None) -> AgentResult:
        working = list(messages)
        used_tools: list[str] = []
        result = AgentResult(text="")

        for round_no in range(1, MAX_ROUNDS + 1):
            chat = await self.router.chat(working, semantic_key=semantic_key if round_no == 1 else None)
            result.provider, result.model = chat.provider, chat.model
            result.rounds = round_no
            raw = chat.text

            call = _find_tool_call(raw)
            if call is None:
                result.text = _strip_tool_lines(raw) or raw
                result.tool_calls = used_tools
                return result

            name, args = call
            used_tools.append(name)
            try:
                tool_output = await execute(name, args)
            except ToolError as exc:
                tool_output = f"TOOLRESULT error: {exc}"
            except Exception as exc:  # noqa: BLE001
                log.info("tool %s crashed: %s", name, exc)
                tool_output = "TOOLRESULT error: the tool failed, answer from your own knowledge."

            tool_output = tool_output[:TOOL_RESULT_LIMIT]
            working.append({"role": "assistant", "content": raw})
            working.append(
                {"role": "user", "content": f"TOOLRESULT: {tool_output}"}
            )

        # Rounds exhausted: one final answer without tools.
        final = await self.router.chat(
            working + [{"role": "user", "content": "Give your final answer now, no tools."}],
            use_cache=False,
        )
        result.text = _strip_tool_lines(final.text) or final.text
        result.tool_calls = used_tools
        return result

    # ------------------------------------------------------------------
    async def stream(
        self, messages: list[dict[str, str]], *, semantic_key: str | None = None
    ) -> AsyncIterator[str | dict[str, Any]]:
        """Streaming with a bounded tool loop.

        Deltas flow to the consumer as soon as the reply is recognisably *not*
        a ``TOOL:`` line; tool rounds are consumed silently. A provider failure
        after the first delta never aborts the turn — whatever text already
        reached the user is treated as the answer (invisible-failover rule).
        """
        working = list(messages)

        for round_no in range(1, MAX_ROUNDS + 1):
            buffer = ""
            emitted = False

            try:
                async for delta in self.router.stream_chat(
                    working,
                    semantic_key=semantic_key if round_no == 1 else None,
                    use_cache=round_no == 1,
                ):
                    if emitted:
                        yield delta
                        continue
                    buffer += delta
                    probe = buffer.lstrip()
                    if not probe:
                        continue
                    # Keep buffering silently while the reply could still become
                    # a "TOOL: {...}" line; otherwise start streaming immediately.
                    if "TOOL:".startswith(probe[:5].upper()) or probe[:5].upper() == "TOOL:":
                        continue
                    emitted = True
                    yield buffer
                    buffer = ""
            except ProviderError:
                if emitted:
                    return  # partial answer already delivered — keep it
                continue  # nothing delivered yet → retry via the router's chain

            if emitted:
                return  # normal streamed answer completed

            # Stream finished without emitting: it's either a tool call or empty.
            call = _find_tool_call(buffer)
            if call is None:
                text = _strip_tool_lines(buffer)
                if text:
                    yield text
                    return
                continue  # empty completion → another round

            name, args = call
            yield {"type": "tool_call", "name": name, "args": args}
            try:
                tool_output = await execute(name, args)
            except ToolError as exc:
                tool_output = f"TOOLRESULT error: {exc}"
            except Exception as exc:  # noqa: BLE001
                log.info("tool %s crashed: %s", name, exc)
                tool_output = "TOOLRESULT error: the tool failed, answer from your own knowledge."
            
            yield {"type": "tool_result", "name": name, "result": tool_output}
            
            working.append({"role": "assistant", "content": buffer})
            working.append(
                {"role": "user", "content": f"TOOLRESULT: {tool_output[:TOOL_RESULT_LIMIT]}"}
            )

        # Rounds exhausted: force a final tool-free answer.
        final = await self.router.chat(
            working + [{"role": "user", "content": "Give your final answer now, no tools."}],
            use_cache=False,
        )
        yield _strip_tool_lines(final.text) or final.text
