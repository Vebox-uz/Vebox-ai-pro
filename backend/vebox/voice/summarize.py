"""Condense a long chat answer into a short spoken summary.

The full text always stays in the chat; only the voice rendition is summarized.
If the answer is already short (or summarization fails), the original is used.
"""

from __future__ import annotations

import logging

from ..router import LLMRouter

log = logging.getLogger("vebox.voice.summarize")

SPOKEN_SUMMARY_PROMPT = (
    "Rewrite the following answer as a spoken response of at most 4 short sentences. "
    "Keep every key fact and the same language as the original. Plain prose only — "
    "no markdown, no lists, no preamble like 'Here is'. If it is already 4 sentences "
    "or fewer, return it unchanged.\n\nAnswer:\n"
)

CHAR_THRESHOLD = 420  # below this, no summarization round-trip is needed


async def spoken_summary(router: LLMRouter, full_text: str) -> str:
    text = full_text.strip()
    if len(text) <= CHAR_THRESHOLD:
        return text
    try:
        messages = [
            {"role": "system", "content": "You condense answers for text-to-speech."},
            {"role": "user", "content": SPOKEN_SUMMARY_PROMPT + text},
        ]
        result = await router.chat(messages, use_cache=True)
        summary = result.text.strip()
        # Guard against degenerate outputs.
        if not summary or len(summary) > len(text):
            return text
        return summary
    except Exception as exc:  # noqa: BLE001 — speech must never break the chat
        log.info("summarize failed, speaking original: %s", exc)
        return text
