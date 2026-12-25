"""Environment-driven configuration for the VeboxAI engine.

Every secret is read from environment variables only. Provider API keys support the
comma-separated multi-key convention, e.g. ``GROQ_API_KEYS="k1,k2,k3"``, which the
key pool parses into a rotation list.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def split_keys(raw: str | None) -> tuple[str, ...]:
    """Parse a comma-separated env var into a clean tuple of keys."""
    if not raw:
        return ()
    return tuple(k.strip() for k in raw.split(",") if k.strip())


def _split_list(raw: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if not raw:
        return default
    return tuple(v.strip() for v in raw.split(",") if v.strip())


def _bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


DEFAULT_ORIGINS = (
    "https://ai.vebox.uz",
    "https://vebox.uz",
)


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings assembled from the environment."""

    # --- CORS / origins -------------------------------------------------
    allowed_origins: tuple[str, ...] = DEFAULT_ORIGINS
    allow_dev_origins: bool = False
    dev_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")

    # --- Provider keys (comma-separated in the environment) -------------
    gemini_keys: tuple[str, ...] = ()
    groq_keys: tuple[str, ...] = ()
    openrouter_keys: tuple[str, ...] = ()

    # --- Model preferences (ordered fallback lists) ---------------------
    # Order = failover order. Flash-Lite first: fastest, and on the free tier it
    # allows ~500 requests/day per model vs ~20/day for the full Flash models.
    gemini_models: tuple[str, ...] = (
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
    )
    groq_models: tuple[str, ...] = (
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "qwen/qwen3.8-27b",
    )
    openrouter_models: tuple[str, ...] = (
        "openrouter/free",
        "google/gemma-4-31b-it:free",
        "nvidia/nemotron-3.5-lightning:free",
    )
    groq_stt_models: tuple[str, ...] = (
        "whisper-large-v3-turbo",
        "whisper-large-v3",
    )

    # --- Database -------------------------------------------------------
    database_url: str = ""

    # --- Persistent storage (HF Storage Bucket mount) -------------------
    # Directory for the file-backed store when DATABASE_URL is unset.
    # Resolved by load_settings(): DATA_DIR/STORAGE_DIR env > "/data" (HF
    # bucket mount, when present) > "data" (local dev). See vebox.storage.
    data_dir: str = ""
    # Informational only (bucket name from the Space settings screenshot).
    storage_bucket: str = ""

    # --- Auth -----------------------------------------------------------
    jwt_secret: str = ""
    jwt_ttl_seconds: int = 7 * 24 * 3600
    github_client_id: str = ""
    github_client_secret: str = ""

    # --- Admin ----------------------------------------------------------
    admin_token: str = ""

    # --- Quotas / limits (soft, friendly) -------------------------------
    #: Per-account daily message allowance. Demo default: 15/day — enough to
    #: genuinely try the assistant, small enough to protect free capacity.
    user_daily_message_limit: int = 15
    rate_limit_capacity: float = 20.0
    rate_limit_refill_per_sec: float = 0.5
    #: Max simultaneously generated answers before the engine politely sheds
    #: load with a 503 ("many users are chatting right now") instead of
    #: queueing forever.
    max_concurrent_chats: int = 24

    # --- RAM budgets ----------------------------------------------------
    cache_max_entries: int = 512
    cache_ttl_seconds: int = 600
    memory_max_users: int = 500
    memory_max_turns: int = 40

    # --- Voice ----------------------------------------------------------
    #: Empty = pick by the text's language (see vebox.voice.tts.pick_voice).
    tts_voice: str = ""
    tts_max_chunk_chars: int = 600

    # --- Engine ---------------------------------------------------------
    engine_port: int = 7860
    upstream_timeout_seconds: float = 60.0

    extra: dict[str, str] = field(default_factory=dict)

    @property
    def cors_origins(self) -> tuple[str, ...]:
        origins = list(self.allowed_origins)
        if self.allow_dev_origins:
            origins.extend(self.dev_origins)
        return tuple(origins)


def _resolve_data_dir(e: dict[str, str]) -> str:
    """DATA_DIR/STORAGE_DIR env > HF bucket mount /data > local ./data."""
    raw = e.get("DATA_DIR") or e.get("STORAGE_DIR")
    if raw:
        return raw
    if Path("/data").exists():
        return "/data"
    return "data"


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Build :class:`Settings` from ``env`` (defaults to ``os.environ``)."""
    e = env if env is not None else os.environ
    return Settings(
        allowed_origins=_split_list(e.get("ALLOWED_ORIGINS"), DEFAULT_ORIGINS),
        allow_dev_origins=_bool(e.get("ALLOW_DEV_ORIGINS")),
        gemini_keys=split_keys(e.get("GEMINI_API_KEYS") or e.get("GEMINI_API_KEY")),
        groq_keys=split_keys(e.get("GROQ_API_KEYS") or e.get("GROQ_API_KEY")),
        openrouter_keys=split_keys(e.get("OPENROUTER_API_KEYS") or e.get("OPENROUTER_API_KEY")),
        gemini_models=_split_list(e.get("GEMINI_MODELS"), Settings().gemini_models),
        groq_models=_split_list(e.get("GROQ_MODELS"), Settings().groq_models),
        openrouter_models=_split_list(e.get("OPENROUTER_MODELS"), Settings().openrouter_models),
        groq_stt_models=_split_list(e.get("GROQ_STT_MODELS"), Settings().groq_stt_models),
        database_url=e.get("DATABASE_URL", ""),
        data_dir=_resolve_data_dir(e),
        storage_bucket=e.get("STORAGE_BUCKET", "") or e.get("HF_BUCKET_NAME", ""),
        jwt_secret=e.get("JWT_SECRET", ""),
        github_client_id=e.get("GITHUB_CLIENT_ID", ""),
        github_client_secret=e.get("GITHUB_CLIENT_SECRET", ""),
        admin_token=e.get("ADMIN_TOKEN", ""),
        user_daily_message_limit=int(e.get("USER_DAILY_MESSAGE_LIMIT", "15")),
        rate_limit_capacity=float(e.get("RATE_LIMIT_CAPACITY", "20")),
        rate_limit_refill_per_sec=float(e.get("RATE_LIMIT_REFILL_PER_SEC", "0.5")),
        max_concurrent_chats=int(e.get("MAX_CONCURRENT_CHATS", "24")),
        cache_max_entries=int(e.get("CACHE_MAX_ENTRIES", "512")),
        cache_ttl_seconds=int(e.get("CACHE_TTL_SECONDS", "600")),
        memory_max_users=int(e.get("MEMORY_MAX_USERS", "500")),
        memory_max_turns=int(e.get("MEMORY_MAX_TURNS", "40")),
        tts_voice=e.get("TTS_VOICE", ""),
        tts_max_chunk_chars=int(e.get("TTS_MAX_CHUNK_CHARS", "600")),
        engine_port=int(e.get("PORT", "7860")),
        upstream_timeout_seconds=float(e.get("UPSTREAM_TIMEOUT_SECONDS", "60")),
    )
