"""Speech-to-text via Groq Whisper with key rotation.

Audio is limited to ~25 MB per request (Groq Whisper); larger recordings are
rejected politely before touching the network so we never burn quota on doomed
calls.
"""

from __future__ import annotations

import logging

from ..config import Settings
from ..providers.groq import GroqProvider
from ..telemetry import Telemetry

log = logging.getLogger("vebox.voice.stt")

MAX_AUDIO_BYTES = 24 * 1024 * 1024


class STTError(Exception):
    pass


class SpeechToText:
    def __init__(self, groq: GroqProvider, settings: Settings, telemetry: Telemetry) -> None:
        self.groq = groq
        self.settings = settings
        self.telemetry = telemetry

    async def transcribe(self, audio: bytes, filename: str = "audio.webm") -> str:
        if not audio:
            raise STTError("The recording is empty — please try again.")
        if len(audio) > MAX_AUDIO_BYTES:
            raise STTError("That recording is too long. Please keep it under a minute.")
        try:
            text = await self.groq.transcribe(
                audio,
                filename,
                models=self.settings.groq_stt_models,
            )
        except Exception as exc:  # noqa: BLE001 — normalise upstream failures
            log.warning("stt failed: %s", exc)
            raise STTError(
                "I couldn't hear that clearly — please try recording again."
            ) from exc
        self.telemetry.record_request("stt")
        if not text:
            raise STTError("I couldn't make out any words — please try again.")
        return text.strip()
