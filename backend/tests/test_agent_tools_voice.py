"""Agent tool-loop + tool implementations + voice helpers + rate limiter."""

from __future__ import annotations

import pytest

from vebox.agent import _find_tool_call, _strip_tool_lines
from vebox.providers.base import ChatResult
from vebox.ratelimit import RateLimitExceeded, SoftRateLimiter
from vebox.router import LLMRouter
from vebox.telemetry import Telemetry
from vebox.tools import execute
from vebox.tools.mathutil import calculate
from vebox.tools.registry import ToolError
from vebox.tools.timeutil import current_time
from vebox.tools.units import convert
from vebox.voice.tts import chunk_sentences


# ----------------------------------------------------------------------
# Tool-call protocol parsing
# ----------------------------------------------------------------------
def test_find_tool_call_parses_json_line():
    text = 'TOOL: {"name": "time", "args": {"timezone": "Asia/Tashkent"}}'
    call = _find_tool_call(text)
    assert call is not None
    name, args = call
    assert name == "time"
    assert args["timezone"] == "Asia/Tashkent"


def test_find_tool_call_ignores_normal_answers():
    assert _find_tool_call("The capital of France is Paris.") is None
    assert _find_tool_call("") is None
    assert _find_tool_call("TOOL: {broken json") is None


def test_strip_tool_lines():
    text = 'before\nTOOL: {"name": "math", "args": {"expression": "1+1"}}\nafter'
    assert "TOOL:" not in _strip_tool_lines(text)


# ----------------------------------------------------------------------
# Tools
# ----------------------------------------------------------------------
@pytest.mark.asyncio
async def test_math_tool_safe_evaluation():
    assert await calculate("(18 * 7) + 42") == "(18 * 7) + 42 = 168"
    assert await calculate("10 / 4") == "10 / 4 = 2.5"
    with pytest.raises(ToolError):
        await calculate("__import__('os').system('id')")
    with pytest.raises(ToolError):
        await calculate("1/0")


@pytest.mark.asyncio
async def test_units_tool_length_and_temperature():
    result = await convert(1, "km", "m")
    assert "1000" in result and "m" in result
    result = await convert(32, "f", "c")
    assert "0" in result
    with pytest.raises(ToolError):
        await convert(1, "parsec", "m")


@pytest.mark.asyncio
async def test_time_tool_reports_tashkent():
    result = await current_time("Asia/Tashkent")
    assert "Asia/Tashkent" in result
    assert "UTC" in result
    with pytest.raises(ToolError):
        await current_time("Mars/Olympus")


@pytest.mark.asyncio
async def test_execute_unknown_tool_is_friendly():
    with pytest.raises(ToolError, match="Unknown tool"):
        await execute("nope", {})


# ----------------------------------------------------------------------
# Agent loop with a scripted router
# ----------------------------------------------------------------------
class ScriptedRouter(LLMRouter):
    def __init__(self, script: list[object]) -> None:
        from vebox.cache import ResponseCache as RC
        from vebox.registry import ModelRegistry

        self._script = list(script)
        super().__init__(
            providers=[],
            registry=ModelRegistry(preferences={}),
            cache=RC(max_entries=8, ttl_seconds=10),
            telemetry=Telemetry(),
            pools={},
        )

    async def chat(self, messages, *, semantic_key=None, use_cache=True):
        step = self._next(messages)
        if isinstance(step, Exception):
            raise step
        return ChatResult(text=str(step), provider="script", model="script")

    async def stream_chat(self, messages, *, semantic_key=None, use_cache=True):
        step = self._next(messages)
        if isinstance(step, Exception):
            raise step
        yield str(step)

    def _next(self, messages):
        step = self._script.pop(0)
        if callable(step):
            step = step(messages)
        return step


@pytest.mark.asyncio
async def test_agent_runs_tool_then_answers():
    router = ScriptedRouter(
        [
            'TOOL: {"name": "math", "args": {"expression": "2+2"}}',
            lambda messages: "TOOLRESULT: 2 + 2 = 4" and "The answer is 4.",
        ]
    )
    from vebox.agent import Agent

    agent = Agent(router)
    result = await agent.run([{"role": "user", "content": "2+2?"}])
    assert result.text == "The answer is 4."
    assert result.tool_calls == ["math"]
    assert result.rounds == 2


@pytest.mark.asyncio
async def test_agent_direct_answer_single_round():
    from vebox.agent import Agent

    router = ScriptedRouter(["Just a direct reply."])
    agent = Agent(router)
    result = await agent.run([{"role": "user", "content": "hi"}])
    assert result.text == "Just a direct reply."
    assert result.rounds == 1
    assert result.tool_calls == []


@pytest.mark.asyncio
async def test_agent_stream_tool_round_then_answer():
    from vebox.agent import Agent

    router = ScriptedRouter(
        [
            'TOOL: {"name": "time", "args": {}}',
            "It is 3 PM in Tashkent.",
        ]
    )
    agent = Agent(router)
    chunks = [c async for c in agent.stream([{"role": "user", "content": "time?"}]) if isinstance(c, str)]
    assert "".join(chunks) == "It is 3 PM in Tashkent."


# ----------------------------------------------------------------------
# TTS chunking
# ----------------------------------------------------------------------
def test_chunk_sentences_respects_max_chars():
    text = "Sentence one is here. " * 50
    chunks = chunk_sentences(text, max_chars=300)
    assert all(len(c) <= 300 for c in chunks)
    assert len(chunks) > 1
    # Reassembled content preserves all words.
    assert " ".join(chunks).split() == text.split()


def test_chunk_sentences_handles_monster_sentence():
    word = "supercalifragilistic " * 40
    chunks = chunk_sentences(word, max_chars=500)
    assert all(len(c) <= 500 for c in chunks)


def test_chunk_sentences_empty():
    assert chunk_sentences("", 100) == []


# ----------------------------------------------------------------------
# Soft rate limiter
# ----------------------------------------------------------------------
def test_rate_limiter_allows_burst_then_blocks():
    limiter = SoftRateLimiter(capacity=3, refill_per_sec=0.0)
    limiter.check("u1")
    limiter.check("u1")
    limiter.check("u1")
    with pytest.raises(RateLimitExceeded) as exc:
        limiter.check("u1")
    assert exc.value.retry_after_seconds > 0
    assert "faster" in str(exc.value)  # friendly wording


def test_rate_limiter_isolates_users():
    limiter = SoftRateLimiter(capacity=1, refill_per_sec=0.0)
    limiter.check("a")
    with pytest.raises(RateLimitExceeded):
        limiter.check("a")
    limiter.check("b")  # other users unaffected
