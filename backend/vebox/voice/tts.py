"""Text-to-speech via Microsoft Neural voices (edge-tts).

Hard requirements learned in October 2026 (docs/RESEARCH-2026.md §4):
* pin ``edge-tts>=7.3.1`` — earlier versions use the retired WebSocket endpoint
  and the v1 ``Sec-MS-GEC`` token, which now returns handshake-level 403;
* handshake 403s raise ``WSServerHandshakeError`` and bypass the library's own
  clock-skew retry, so we add application-level jittered exponential backoff;
* chunk long text into sentences so a mid-stream failure only loses one chunk;
* synthesis happens in a long-running process — restart after upgrading edge-tts
  (modules are imported once).

Failures degrade gracefully: callers receive ``None`` and fall back to text-only
replies. End users never see provider or infrastructure details.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time

from ..config import Settings
from ..telemetry import Telemetry

log = logging.getLogger("vebox.voice.tts")

# Neural voices per language. The English voice reading Uzbek sounds robotic,
# so the voice follows the text. Uzbek (Madina) is the default for Uzbek text.
VOICE_UZ = "uz-UZ-MadinaNeural"
VOICE_RU = "ru-RU-SvetlanaNeural"
VOICE_EN = "en-US-AriaNeural"

_UZ_LATIN_MARKERS = ("o‘", "g‘", "oʻ", "gʻ", "o'", "g'")
# Words that are distinctly Uzbek (none of them is a common English word).
_UZ_WORDS = {
    "salom", "assalomu", "alaykum", "rahmat", "bilan", "emas", "qanday", "nima",
    "uchun", "yordam", "olaman", "qalaysiz", "siz", "kerak", "bo'ladi", "qiling",
    "qilish", "yo'q", "bormi", "qilaman", "bugun", "ertaga",
}
_UZ_CYRILLIC = set("\u045e\u049b\u0493\u04b3")  # ў қ ғ ҳ


def pick_voice(text: str) -> str:
    """Choose a neural voice from the text's script and common Uzbek markers."""
    lowered = text.lower()
    letters = [c for c in lowered if c.isalpha()]
    if not letters:
        return VOICE_EN
    cyrillic = sum(1 for c in letters if "\u0400" <= c <= "\u04ff")
    if cyrillic / len(letters) > 0.5:
        if any(c in _UZ_CYRILLIC for c in lowered):
            return VOICE_UZ
        return VOICE_RU
    words = set(re.findall(r"[a-z'\u2018\u2019\u02bb]+", lowered))
    if any(m in lowered for m in _UZ_LATIN_MARKERS) or words & _UZ_WORDS:
        return VOICE_UZ
    return VOICE_EN

_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+|\n+")


class TTSError(Exception):
    pass


def chunk_sentences(text: str, max_chars: int) -> list[str]:
    """Split text into speakable chunks of at most ``max_chars`` characters."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    for sentence in _SENTENCE_RE.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        # Hard-split any single monster sentence.
        while len(sentence) > max_chars:
            cut = sentence.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            pieces.append(sentence)

    # Greedy pack small sentences up to max_chars (fewer WS handshakes).
    packed: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current} {piece}".strip() if current else piece
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                packed.append(current)
            current = piece
    if current:
        packed.append(current)
    return packed


def _is_handshake_403(exc: Exception) -> bool:
    name = type(exc).__name__
    text = str(exc)
    return "403" in text or "WSServerHandshake" in name or "Invalid response status" in text


class TextToSpeech:
    def __init__(self, settings: Settings, telemetry: Telemetry) -> None:
        self.settings = settings
        self.telemetry = telemetry
        self._edge_tts = None

    def _module(self):
        """Lazy import so unit tests and CPU-only hosts don't hard-require it."""
        if self._edge_tts is None:
            import edge_tts  # noqa: PLC0415 — deliberate lazy import

            self._edge_tts = edge_tts
        return self._edge_tts

    async def synthesize(self, text: str, voice: str | None = None) -> bytes | None:
        """Synthesize ``text`` to MP3 bytes; return ``None`` on failure (graceful)."""
        voice = voice or self.settings.tts_voice or pick_voice(text)
        chunks = chunk_sentences(text, self.settings.tts_max_chunk_chars)
        if not chunks:
            return None

        started = time.monotonic()
        audio_parts: list[bytes] = []
        for index, chunk in enumerate(chunks):
            data = await self._synthesize_chunk(chunk, voice, chunk_index=index)
            if data is None:
                # Degrade: return what we already have (playable prefix) or None.
                break
            audio_parts.append(data)

        elapsed = (time.monotonic() - started) * 1000
        self.telemetry.record_request("tts")
        if not audio_parts:
            return None
        self.telemetry.record_latency(elapsed)
        # Same-codec MP3 frames concatenate cleanly in browsers.
        return b"".join(audio_parts)

    async def _synthesize_chunk(
        self, text: str, voice: str, *, chunk_index: int, retries: int = 4
    ) -> bytes | None:
        edge_tts = self._module()
        last_exc: Exception | None = None

        for attempt in range(retries):
            try:
                communicate = edge_tts.Communicate(text, voice)
                buffer = bytearray()
                async for event in communicate.stream():
                    if event.get("type") == "audio":
                        buffer.extend(event.get("data") or b"")
                if buffer:
                    return bytes(buffer)
                last_exc = TTSError("empty audio stream")
            except Exception as exc:  # noqa: BLE001 — many upstream shapes
                last_exc = exc
                if not _is_handshake_403(exc) and attempt >= 1:
                    # Non-403 errors: one quick retry then give up on this chunk.
                    break
                # Jittered exponential backoff for 403/handshake issues.
                delay = (0.5 * (2 ** attempt)) + random.uniform(0.0, 0.4)
                log.info(
                    "tts chunk %s attempt %s failed (%s); retrying in %.1fs",
                    chunk_index, attempt + 1, type(exc).__name__, delay,
                )
                await asyncio.sleep(delay)

        log.warning("tts chunk %s failed permanently: %s", chunk_index, last_exc)
        return None
