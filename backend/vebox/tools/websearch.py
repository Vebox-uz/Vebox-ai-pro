"""Voice-friendly web search (DuckDuckGo).

Returns a compact, speakable summary — never raw HTML. Two layers:
1. DuckDuckGo Instant Answer API (JSON) for direct answers;
2. DuckDuckGo HTML lite endpoint parsed for top result titles/snippets.

Any fetched text is untrusted data (the system prompt's injection defence
applies when the model reads it).
"""

from __future__ import annotations

import html
import logging
import re
from typing import Any

import httpx

from .registry import ToolError, tool

log = logging.getLogger("vebox.tools.websearch")

UA = "Mozilla/5.0 (compatible; VeboxAI/1.0; +https://vebox.uz)"
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean(fragment: str) -> str:
    text = html.unescape(_TAG_RE.sub(" ", fragment))
    return _WS_RE.sub(" ", text).strip()


async def _instant_answer(client: httpx.AsyncClient, query: str) -> str | None:
    try:
        resp = await client.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
            headers={"User-Agent": UA},
            timeout=8.0,
        )
        if resp.status_code != 200:
            return None
        data: dict[str, Any] = resp.json()
    except Exception as exc:  # noqa: BLE001
        log.info("instant answer failed: %s", exc)
        return None

    parts: list[str] = []
    answer = _clean(data.get("Answer") or data.get("AbstractText") or "")
    source = _clean(data.get("AnswerSource") or data.get("AbstractSource") or "")
    if answer:
        parts.append(answer + (f" (source: {source})" if source else ""))
    definition = data.get("Definition")
    if definition and not parts:
        parts.append(_clean(str(definition)))
    related = data.get("RelatedTopics") or []
    if not parts and isinstance(related, list):
        for item in related[:2]:
            if isinstance(item, dict) and item.get("Text"):
                parts.append(_clean(item["Text"]))
                break
    return " | ".join(parts) if parts else None


async def _top_results(client: httpx.AsyncClient, query: str) -> list[str]:
    try:
        resp = await client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": UA},
            timeout=8.0,
        )
        if resp.status_code != 200:
            return []
        body = resp.text
    except Exception as exc:  # noqa: BLE001
        log.info("ddg html failed: %s", exc)
        return []

    results: list[str] = []
    # Result blocks: <a class="result__a" ...>Title</a> and snippet in result__snippet.
    for match in re.finditer(
        r'class="result__a"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>',
        body,
        flags=re.DOTALL,
    ):
        title = _clean(match.group(1))
        snippet = _clean(match.group(2))
        if title:
            results.append(f"{title} — {snippet}" if snippet else title)
        if len(results) >= 3:
            break
    if not results:
        # Fallback: pull the first few anchor titles.
        for match in re.finditer(r'<a[^>]+class="result__a"[^>]*>(.*?)</a>', body, re.DOTALL):
            title = _clean(match.group(1))
            if title:
                results.append(title)
            if len(results) >= 3:
                break
    return results


@tool(
    name="websearch",
    description=(
        "Search the live web for fresh facts (news, weather, prices, scores). "
        "Returns up to three short, speakable result summaries."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Concise search query"}
        },
        "required": ["query"],
    },
)
async def websearch(query: str) -> str:
    query = (query or "").strip()
    if not query:
        raise ToolError("The search query was empty.")
    async with httpx.AsyncClient(follow_redirects=True) as client:
        direct = await _instant_answer(client, query)
        results = await _top_results(client, query)
    blocks = ([direct] if direct else []) + results
    if not blocks:
        raise ToolError("No results came back — please rephrase the query.")
    # Bound the payload: voice-safe, short, speakable.
    summary = " || ".join(blocks[:4])
    return summary[:1200]
