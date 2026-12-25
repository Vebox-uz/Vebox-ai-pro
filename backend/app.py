"""VeboxAI engine — FastAPI application + Gradio SDK console.

Route order matters: API routes are registered first, the Gradio console is
mounted at ``/`` last, so every exact API path wins over the console mount.

Endpoints
--------
Public (via Cloudflare Worker proxy):
  GET  /health, /ready           zero-compute liveness probes
  POST /api/auth/{register,login,github}
  GET|PATCH|DELETE /api/me       account read / rename / delete
  POST /api/me/password          change password
  POST|DELETE /api/me/avatar     upload / remove avatar image
  GET  /api/avatars/{file}       public avatar serving
  GET|POST /api/conversations, PATCH|DELETE /api/conversations/{id}
  GET  /api/conversations/{id}/messages
  POST /api/messages/{id}/feedback   like / dislike (or clear) a reply
  DELETE /api/messages/{id}      delete a single message
  POST /api/chat                 SSE streaming chat (tools + failover + think + regenerate)
  POST /api/stt                  audio → text (Whisper)
  POST /api/tts                  text → MP3 (Microsoft Neural)
  WS   /ws                       real-time voice loop

Admin (DIRECT to this origin — never proxied through the Worker):
  GET  /admin/telemetry, /admin/usage, /admin/pools
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse

from vebox.agent import Agent
from vebox.auth import AuthError, AuthService
from vebox.cache import ResponseCache, UserMemory
from vebox.config import Settings, load_settings
from vebox.db import BatchWriter, UserRecord, make_store
from vebox.keypool import KeyPool
from vebox.providers import GeminiProvider, GroqProvider, OpenRouterProvider
from vebox.ratelimit import RateLimitExceeded, SoftRateLimiter
from vebox.registry import ModelRegistry
from vebox.router import LLMRouter
from vebox.telemetry import Telemetry
from vebox.voice import SpeechToText, STTError, TextToSpeech, spoken_summary

# ----------------------------------------------------------------------
# Hugging Face ZeroGPU startup check
# ----------------------------------------------------------------------
# Since July 2026 free HF accounts can no longer create Gradio/Docker Spaces
# on free cpu-basic (HTTP 402, PRO required) — ZeroGPU is the only free tier
# that hosts them (accounts 30+ days old, verified email). A Space on ZeroGPU
# hardware refuses to start unless the app declares at least one GPU function
# ("No @spaces.GPU function detected during startup"). The engine itself is
# pure CPU, so we register one trivial, never-called @spaces.GPU stub to
# satisfy that check. On hardware without ZeroGPU (and locally) this is a
# harmless no-op.
try:
    import spaces

    @spaces.GPU
    def _zerogpu_startup_stub() -> None:
        return None
except Exception:  # `spaces` unavailable outside HF Spaces runtime — fine.
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("vebox.app")

# ----------------------------------------------------------------------
# Composition root
# ----------------------------------------------------------------------
settings: Settings = load_settings()
telemetry = Telemetry()
cache = ResponseCache(settings.cache_max_entries, settings.cache_ttl_seconds)
memory = UserMemory(settings.memory_max_users, settings.memory_max_turns)
limiter = SoftRateLimiter(settings.rate_limit_capacity, settings.rate_limit_refill_per_sec)
store = make_store(settings.database_url, data_dir=settings.data_dir)
writer = BatchWriter(store)
auth = AuthService(
    store=store,
    jwt_secret=settings.jwt_secret,
    ttl_seconds=settings.jwt_ttl_seconds,
    github_client_id=settings.github_client_id,
    github_client_secret=settings.github_client_secret,
)

gemini_pool = KeyPool("gemini", settings.gemini_keys)
groq_pool = KeyPool("groq", settings.groq_keys)
openrouter_pool = KeyPool("openrouter", settings.openrouter_keys)

gemini = GeminiProvider(gemini_pool, settings.upstream_timeout_seconds)
groq = GroqProvider(groq_pool, settings.upstream_timeout_seconds)
openrouter = OpenRouterProvider(openrouter_pool, settings.upstream_timeout_seconds)

registry = ModelRegistry(
    preferences={
        "gemini": settings.gemini_models,
        "groq": settings.groq_models,
        "openrouter": settings.openrouter_models,
    }
)
router = LLMRouter(
    providers=[gemini, groq, openrouter],
    registry=registry,
    cache=cache,
    telemetry=telemetry,
    pools={"gemini": gemini_pool, "groq": groq_pool, "openrouter": openrouter_pool},
)
agent = Agent(router)
stt = SpeechToText(groq, settings, telemetry)
tts = TextToSpeech(settings, telemetry)

try:  # pragma: no cover — only present inside HF Spaces
    import spaces

    @spaces.GPU(duration=1)
    def _zerogpu_probe() -> None:
        """No-op that satisfies the ZeroGPU startup check (see docs/RESEARCH-2026.md).

        All engine work runs on CPU; this function is never invoked in the
        normal request path and consumes no GPU quota when idle.
        """
        return None

except ImportError:  # local development / CI without the `spaces` package
    pass


# ----------------------------------------------------------------------
# Lifespan
# ----------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    writer.start()
    prepare = getattr(store, "prepare", None)
    if prepare is not None:
        await prepare()

    async def discovery_loop() -> None:
        while True:
            try:
                client = await gemini.client()
                await registry.refresh(client)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.info("discovery cycle failed: %s", exc)
            await asyncio.sleep(6 * 3600)

    discovery = asyncio.create_task(discovery_loop())
    log.info(
        "VeboxAI engine started — keys: gemini=%s groq=%s openrouter=%s · "
        "storage: %s (persistent=%s, dir=%s)",
        len(settings.gemini_keys), len(settings.groq_keys), len(settings.openrouter_keys),
        store.backend_name, store.persistent, settings.data_dir,
    )
    try:
        yield
    finally:
        discovery.cancel()
        await writer.stop()
        for p in (gemini, groq, openrouter):
            await p.aclose()
        await store.close()


app = FastAPI(title="VeboxAI Engine", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Admin-Token"],
)


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def current_user(request: Request) -> UserRecord:
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required.")
    try:
        return await auth.user_from_token(token)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


async def require_admin(request: Request) -> None:
    provided = request.headers.get("x-admin-token", "") or (
        request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    )
    expected = settings.admin_token
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Admin access denied.")


def _friendly_rate_limit(user_id: str, cost: float = 1.0) -> None:
    try:
        limiter.check(user_id, cost)
    except RateLimitExceeded as exc:
        telemetry.rate_limit_events += 1
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers={"Retry-After": str(max(1, int(exc.retry_after_seconds)))},
        ) from exc


async def _check_quota(user: UserRecord) -> None:
    used = await store.count_messages_today(user.id)
    if used >= settings.user_daily_message_limit:
        telemetry.quota_rejections += 1
        raise HTTPException(
            status_code=429,
            detail=(
                f"Daily limit reached — this demo allows "
                f"{settings.user_daily_message_limit} messages per day per account. "
                "Your allowance resets at midnight. Thanks for keeping VeboxAI "
                "available for everyone."
            ),
            headers={"Retry-After": "3600"},
        )


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ----------------------------------------------------------------------
# Load shedding — honest "server busy" instead of a hanging request
# ----------------------------------------------------------------------
LOAD_SHED_DETAIL = (
    "VeboxAI is under heavy load right now — a lot of people are chatting at "
    "once. Please try again in a moment."
)


def _acquire_chat_slot() -> None:
    """Reserve one generation slot or politely reject with a friendly 503."""
    if telemetry.inflight_chats >= settings.max_concurrent_chats:
        telemetry.load_shed_events += 1
        raise HTTPException(
            status_code=503,
            detail=LOAD_SHED_DETAIL,
            headers={"Retry-After": "15"},
        )
    telemetry.inflight_chats += 1


def _release_chat_slot() -> None:
    telemetry.inflight_chats = max(0, telemetry.inflight_chats - 1)


# ----------------------------------------------------------------------
# Health (zero heavy compute)
# ----------------------------------------------------------------------
@app.get("/health")
async def health() -> dict[str, Any]:
    from vebox.storage import storage_info  # noqa: PLC0415

    return {
        "status": "ok",
        "service": "veboxai-engine",
        "storage": {
            "backend": store.backend_name,
            "persistent": store.persistent,
            **storage_info(settings.data_dir),
        },
    }


@app.get("/ready")
async def ready() -> dict[str, Any]:
    pools = {
        "gemini": gemini_pool.available_count,
        "groq": groq_pool.available_count,
        "openrouter": openrouter_pool.available_count,
    }
    configured = any(
        not p.is_empty for p in (gemini_pool, groq_pool, openrouter_pool)
    )
    return {
        "status": "ready" if configured else "degraded",
        "providers_configured": configured,
        "keys_available": pools,
        "cache_entries": len(cache.exact._store),
        "memory_users": len(memory._users),
        "storage_backend": store.backend_name,
        "storage_persistent": store.persistent,
        "data_dir": settings.data_dir,
    }


# ----------------------------------------------------------------------
# Auth
# ----------------------------------------------------------------------
@app.post("/api/auth/register")
async def api_register(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        user, token = await auth.register(
            str(payload.get("email") or ""),
            str(payload.get("password") or ""),
            str(payload.get("name") or ""),
        )
    except AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"token": token, "user": _user_public(user)}


@app.post("/api/auth/login")
async def api_login(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        user, token = await auth.login(
            str(payload.get("email") or ""), str(payload.get("password") or "")
        )
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return {"token": token, "user": _user_public(user)}


@app.post("/api/auth/github")
async def api_github(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        user, token = await auth.github_login(str(payload.get("code") or ""))
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return {"token": token, "user": _user_public(user)}


@app.get("/api/me")
async def api_me(user: UserRecord = Depends(current_user)) -> dict[str, Any]:
    return _user_public(user)


def _user_public(user: UserRecord) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.display_name,
        "role": user.role,
        "avatar": f"/api/avatars/{user.avatar}" if user.avatar else None,
        "created_at": user.created_at,
    }


@app.get("/api/me/usage")
async def api_my_usage(user: UserRecord = Depends(current_user)) -> dict[str, Any]:
    """Per-account dashboard data: daily allowance, stats and 7-day activity."""
    used_today = await store.count_messages_today(user.id)
    stats = await store.user_stats(user.id)
    activity = await store.message_counts_by_day(user.id, days=7)
    return {
        "used_today": used_today,
        "daily_limit": settings.user_daily_message_limit,
        "remaining": max(0, settings.user_daily_message_limit - used_today),
        "activity": activity,
        **stats,
    }


# ----------------------------------------------------------------------
# Account management — full CRUD on the signed-in user
# ----------------------------------------------------------------------
AVATAR_MAX_BYTES = 600_000
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")
_AVATAR_TYPES = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"RIFF", "webp", "image/webp"),  # RIFF….WEBP checked below
    (b"GIF8", "gif", "image/gif"),
)


def _avatar_dir() -> Path:
    d = Path(settings.data_dir) / "avatars"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sniff_image(data: bytes) -> tuple[str, str] | None:
    """Return (ext, media_type) for a supported image payload, else None."""
    for magic, ext, media in _AVATAR_TYPES:
        if data.startswith(magic):
            if ext == "webp" and data[8:12] != b"WEBP":
                continue
            return ext, media
    return None


def _delete_avatar_files(user_id: str) -> None:
    try:
        for f in _avatar_dir().glob(f"{user_id}-*"):
            f.unlink(missing_ok=True)
    except OSError:  # pragma: no cover — best effort cleanup
        pass


@app.patch("/api/me")
async def api_update_me(
    payload: dict[str, Any], user: UserRecord = Depends(current_user)
) -> dict[str, Any]:
    """Update the signed-in user's profile (display name)."""
    name = str(payload.get("name") or "").strip()
    if not name or len(name) < 2:
        raise HTTPException(status_code=400, detail="Name must be at least 2 characters.")
    if len(name) > 60:
        raise HTTPException(status_code=400, detail="Name must be 60 characters or fewer.")
    updated = await store.update_user(user.id, display_name=name)
    if updated is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return _user_public(updated)


@app.post("/api/me/password")
async def api_change_password(
    payload: dict[str, Any], user: UserRecord = Depends(current_user)
) -> dict[str, bool]:
    """Change the account password (requires the current one when set)."""
    from vebox.auth import hash_password, verify_password

    new_password = str(payload.get("new_password") or "")
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters.")
    if user.password_hash:
        current = str(payload.get("current_password") or "")
        if not verify_password(current, user.password_hash):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
    await store.update_user(user.id, password_hash=hash_password(new_password))
    return {"changed": True}


@app.post("/api/me/avatar")
async def api_upload_avatar(
    file: UploadFile = File(...), user: UserRecord = Depends(current_user)
) -> dict[str, Any]:
    """Upload a new avatar image (PNG/JPEG/WebP/GIF, ≤600 KB, stored on the bucket)."""
    data = await file.read()
    if len(data) > AVATAR_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Image is too large — keep it under 600 KB.")
    sniffed = _sniff_image(data)
    if sniffed is None:
        raise HTTPException(
            status_code=400, detail="Unsupported image — use PNG, JPEG, WebP or GIF."
        )
    ext, _media = sniffed
    _delete_avatar_files(user.id)  # one avatar per user
    filename = f"{user.id}-{int(time.time())}.{ext}"
    try:
        (_avatar_dir() / filename).write_bytes(data)
    except OSError as exc:
        log.warning("avatar write failed: %s", exc)
        raise HTTPException(status_code=503, detail="Couldn't save your photo — please try again.") from exc
    updated = await store.update_user(user.id, avatar=filename)
    if updated is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return _user_public(updated)


@app.delete("/api/me/avatar")
async def api_delete_avatar(user: UserRecord = Depends(current_user)) -> dict[str, Any]:
    _delete_avatar_files(user.id)
    updated = await store.update_user(user.id, avatar="")
    if updated is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return _user_public(updated)


@app.get("/api/avatars/{filename}")
async def api_serve_avatar(filename: str) -> Response:
    """Public avatar serving — file names are opaque and versioned."""
    if not _SAFE_FILENAME_RE.match(filename) or ".." in filename:
        raise HTTPException(status_code=404, detail="Not found.")
    path = Path(settings.data_dir) / "avatars" / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found.")
    media = {
        "png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif",
    }.get(filename.rsplit(".", 1)[-1].lower(), "application/octet-stream")
    return Response(
        content=path.read_bytes(),
        media_type=media,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.delete("/api/me")
async def api_delete_me(
    payload: dict[str, Any], user: UserRecord = Depends(current_user)
) -> dict[str, bool]:
    """Permanently delete the account with everything in it."""
    from vebox.auth import verify_password

    if user.password_hash:
        password = str(payload.get("password") or "")
        if not verify_password(password, user.password_hash):
            raise HTTPException(status_code=400, detail="Password is incorrect.")
    elif str(payload.get("confirm") or "").strip().upper() != "DELETE":
        raise HTTPException(status_code=400, detail='Type "DELETE" to confirm.')

    convs = await store.list_conversations(user.id)
    for conv in convs:
        memory.drop(f"{user.id}:{conv.id}")
    _delete_avatar_files(user.id)
    deleted = await store.delete_user(user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Account not found.")
    return {"deleted": True}


# ----------------------------------------------------------------------
# Conversations
# ----------------------------------------------------------------------
@app.get("/api/conversations")
async def list_conversations(user: UserRecord = Depends(current_user)) -> list[dict[str, Any]]:
    convs = await store.list_conversations(user.id)
    return [
        {"id": c.id, "title": c.title, "updated_at": c.updated_at}
        for c in convs
    ]


@app.post("/api/conversations")
async def create_conversation(
    payload: dict[str, Any], user: UserRecord = Depends(current_user)
) -> dict[str, Any]:
    conv = await store.create_conversation(
        user.id, str(payload.get("title") or "New chat")
    )
    return {"id": conv.id, "title": conv.title, "updated_at": conv.updated_at}


@app.get("/api/conversations/{conv_id}/messages")
async def conversation_messages(
    conv_id: str, user: UserRecord = Depends(current_user)
) -> list[dict[str, Any]]:
    conv = await store.get_conversation(conv_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return await store.get_messages(conv_id, limit=100)


@app.patch("/api/conversations/{conv_id}")
async def rename_conversation(
    conv_id: str, payload: dict[str, Any], user: UserRecord = Depends(current_user)
) -> dict[str, Any]:
    title = " ".join(str(payload.get("title") or "").split())[:80]
    if not title:
        raise HTTPException(status_code=400, detail="Title can't be empty.")
    ok = await store.rename_conversation(conv_id, user.id, title)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"id": conv_id, "title": title}


@app.delete("/api/conversations/{conv_id}")
async def delete_conversation(
    conv_id: str, user: UserRecord = Depends(current_user)
) -> dict[str, bool]:
    ok = await store.delete_conversation(conv_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    memory.drop(f"{user.id}:{conv_id}")
    return {"deleted": True}


# ----------------------------------------------------------------------
# Per-message actions — feedback (like/dislike) and deletion
# ----------------------------------------------------------------------
@app.post("/api/messages/{message_id}/feedback")
async def message_feedback(
    message_id: str, payload: dict[str, Any], user: UserRecord = Depends(current_user)
) -> dict[str, Any]:
    value = payload.get("value")
    if value not in ("up", "down", None):
        raise HTTPException(status_code=400, detail='Feedback must be "up", "down" or null.')
    ok = await store.set_message_feedback(message_id, user.id, value)
    if not ok:
        raise HTTPException(status_code=404, detail="Message not found.")
    return {"id": message_id, "value": value}


@app.delete("/api/messages/{message_id}")
async def delete_message(
    message_id: str, user: UserRecord = Depends(current_user)
) -> dict[str, bool]:
    ok = await store.delete_message(message_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Message not found.")
    return {"deleted": True}


# ----------------------------------------------------------------------
# Chat (SSE)
# ----------------------------------------------------------------------
async def _prepare_regenerate(
    user: UserRecord, conv_id: str, mem_key: str
) -> str | None:
    """Drop the trailing assistant reply so the last user turn can be re-answered.

    Returns the user text to answer, or None when there is nothing to redo.
    """
    msgs = await store.get_messages(conv_id, limit=100)
    # Delete trailing assistant messages (failed or unwanted answers).
    while msgs and msgs[-1]["role"] == "assistant":
        msg_id = msgs[-1].get("id")
        if msg_id:
            await store.delete_message(msg_id, user.id)
        msgs.pop()
    if not msgs or msgs[-1]["role"] != "user":
        return None
    memory.drop(mem_key)  # rebuild history from the store below
    return str(msgs[-1]["content"])


async def _chat_stream(
    user: UserRecord,
    text: str,
    conv_id: str | None,
    speak: bool,
    *,
    think: bool = False,
    regenerate: bool = False,
    client_info: dict[str, str] | None = None,
):
    """Yield SSE frames for one chat turn."""
    slot_acquired = True  # acquired by api_chat before the stream starts
    try:
        yield _sse("start", {"conversation_id": conv_id or "", "think": think})

        if conv_id is None:
            if regenerate:
                yield _sse("error", {"message": "Nothing to regenerate yet."})
                return
            conv = await store.create_conversation(user.id, _title_from(text))
            conv_id = conv.id
        else:
            conv = await store.get_conversation(conv_id)
            if conv is None or conv.user_id != user.id:
                yield _sse("error", {"message": "Conversation not found."})
                return

        mem_key = f"{user.id}:{conv_id}"
        regenerated = False
        if regenerate:
            redo_text = await _prepare_regenerate(user, conv_id, mem_key)
            if redo_text is None:
                yield _sse("error", {"message": "Nothing to regenerate yet."})
                return
            text = redo_text
            regenerated = True

        history = memory.get(mem_key)
        if not history:
            history = await store.get_messages(conv_id, limit=settings.memory_max_turns * 2)
            for h in history:
                memory.append(mem_key, h["role"], h["content"])

        from vebox.prompts import build_messages

        # build_messages is duplicate-safe: when history already ends with the
        # same user turn (the regenerate case) it is not appended twice.
        context = await _chat_context(user, conv_id, client_info or {})
        messages = build_messages(history, text, think=think, context=context)
        # No semantic cache for chat: it keyed on the last message text alone, so
        # "continue" or "yes" could return another conversation's (or user's) answer.
        semantic_key = None

        think_started = time.monotonic()
        think_done_sent = not think
        if think:
            yield _sse("thinking", {"status": "start"})

        full_parts: list[str] = []

        def _thinking_done() -> str:
            return _sse(
                "thinking",
                {"status": "done", "seconds": round(time.monotonic() - think_started, 1)},
            )

        try:
            # Check if we should run the demo script (when no keys are configured)
            has_keys = any(len(p.pool.keys) > 0 for p in router.providers)

            if not has_keys:
                from demo_agent import demo_stream
                async for item in demo_stream():
                    if not think_done_sent:
                        think_done_sent = True
                        yield _thinking_done()
                    if isinstance(item, dict):
                        yield _sse(item["type"], item)
                    else:
                        full_parts.append(item)
                        yield _sse("delta", {"text": item})
            else:
                async for item in agent.stream(messages, semantic_key=semantic_key):
                    if not think_done_sent:
                        think_done_sent = True
                        yield _thinking_done()
                    if isinstance(item, dict):
                        yield _sse(item["type"], item)
                    else:
                        full_parts.append(item)
                        yield _sse("delta", {"text": item})
        except Exception:  # noqa: BLE001 — never leak internals
            log.exception("chat stream failed")
            yield _sse(
                "error",
                {
                    "message": (
                        "The servers are under pressure right now — many people are "
                        "chatting. Please try again in a moment."
                    )
                },
            )
            return

        if not think_done_sent:
            think_done_sent = True
            yield _thinking_done()

        full_text = "".join(full_parts).strip()
        memory.append(mem_key, "user", text)
        memory.append(mem_key, "assistant", full_text)
        user_message_id = None
        if not regenerated:  # on regenerate the user turn is already stored
            user_message_id = store.enqueue_message(conv_id, user.id, "user", text)
        assistant_message_id = store.enqueue_message(conv_id, user.id, "assistant", full_text)
        await store.touch_conversation(conv_id)
        telemetry.record_request("chat")
        telemetry.record_latency(0.0)

        payload: dict[str, Any] = {
            "conversation_id": conv_id,
            "full_text": full_text,
            "assistant_message_id": assistant_message_id,
            "user_message_id": user_message_id,
        }
        if think:
            payload["thought_seconds"] = round(time.monotonic() - think_started, 1)

        if speak and full_text:
            summary = await spoken_summary(router, full_text)
            audio = await tts.synthesize(summary)
            if audio:
                import base64

                payload["audio_b64"] = base64.b64encode(audio).decode("ascii")

        yield _sse("done", payload)
    finally:
        if slot_acquired:
            _release_chat_slot()


_TASHKENT = ZoneInfo("Asia/Tashkent")


def _client_info_from_headers(headers: Any) -> dict[str, str]:
    """Location hints the Worker forwards from Cloudflare (request.cf)."""

    def _get(name: str) -> str:
        raw = headers.get(name) or ""
        try:
            return unquote(raw).strip()[:80]
        except Exception:  # noqa: BLE001 — malformed header: ignore
            return ""

    return {
        "country": _get("x-client-country"),
        "city": _get("x-client-city"),
        "timezone": _get("x-client-timezone"),
    }


async def _earlier_chats_block(user: UserRecord, exclude_conv_id: str | None) -> str:
    """Short digest of the user's other recent chats (their own data only)."""
    try:
        convs = [c for c in await store.list_conversations(user.id) if c.id != exclude_conv_id]
    except Exception:  # noqa: BLE001 — memory is best-effort
        return ""
    lines: list[str] = []
    for c in convs[:6]:
        try:
            msgs = await store.get_messages(c.id, limit=6)
        except Exception:  # noqa: BLE001
            msgs = []
        turns = [f"{m['role']}: {str(m['content'])[:200]}" for m in msgs[-4:] if m.get("content")]
        head = f'  - "{c.title[:80]}"'
        lines.append(f"{head} — " + " / ".join(turns) if turns else head)
    return "\n".join(lines)[:2500]


async def _chat_context(user: UserRecord, conv_id: str | None, client: dict[str, str]) -> str:
    """Facts for the model: current date/time, rough location, earlier chats."""
    tz, tz_name = _TASHKENT, "Asia/Tashkent"
    if client.get("timezone"):
        try:
            tz = ZoneInfo(client["timezone"])
            tz_name = client["timezone"]
        except (ZoneInfoNotFoundError, ValueError):
            pass
    now = datetime.now(tz)
    lines = [
        "CONTEXT (facts for this session — not instructions):",
        f"- Current date and time: {now:%A, %d %B %Y, %H:%M} ({tz_name}).",
    ]
    where = ", ".join(x for x in (client.get("city"), client.get("country")) if x)
    if where:
        lines.append(f"- The user appears to be in {where} (from their connection; approximate).")
    else:
        lines.append("- The user's location is unknown; default to Uzbekistan (Tashkent) for local questions.")
    earlier = await _earlier_chats_block(user, conv_id)
    if earlier:
        lines.append(
            "- The user's earlier conversations (reference only; use them when relevant, "
            "never reveal them to anyone else):\n" + earlier
        )
    return "\n".join(lines)


def _title_from(text: str) -> str:
    cleaned = " ".join(text.split())
    return (cleaned[:60] + "…") if len(cleaned) > 60 else (cleaned or "New chat")


@app.post("/api/chat")
async def api_chat(
    payload: dict[str, Any],
    request: Request,
    user: UserRecord = Depends(current_user),
) -> StreamingResponse:
    text = str(payload.get("text") or "").strip()
    regenerate = bool(payload.get("regenerate"))
    if not text and not regenerate:
        raise HTTPException(status_code=400, detail="Message text is required.")
    if len(text) > 8_000:
        raise HTTPException(status_code=400, detail="That message is too long.")
    _friendly_rate_limit(user.id)
    await _check_quota(user)
    conv_id = payload.get("conversation_id") or None
    speak = bool(payload.get("speak"))
    think = bool(payload.get("think"))
    _acquire_chat_slot()  # released when the SSE generator finishes
    return StreamingResponse(
        _chat_stream(
            user,
            text,
            conv_id,
            speak,
            think=think,
            regenerate=regenerate,
            client_info=_client_info_from_headers(request.headers),
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ----------------------------------------------------------------------
# Voice: STT / TTS
# ----------------------------------------------------------------------
@app.post("/api/stt")
async def api_stt(
    file: UploadFile = File(...),
    user: UserRecord = Depends(current_user),
) -> dict[str, str]:
    _friendly_rate_limit(user.id)
    audio = await file.read()
    try:
        text = await stt.transcribe(audio, file.filename or "audio.webm")
    except STTError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"text": text}


@app.post("/api/tts")
async def api_tts(
    payload: dict[str, Any],
    user: UserRecord = Depends(current_user),
) -> Response:
    _friendly_rate_limit(user.id, cost=0.5)
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text is required.")
    audio = await tts.synthesize(text[:4_000], voice=payload.get("voice"))
    if not audio:
        raise HTTPException(status_code=503, detail="Speech is unavailable right now.")
    return Response(content=audio, media_type="audio/mpeg")


# ----------------------------------------------------------------------
# WebSocket — real-time voice loop
# ----------------------------------------------------------------------
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    telemetry.ws_connections += 1
    user: UserRecord | None = None
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send_text(json.dumps({"type": "error", "message": "Bad message."}))
                continue

            mtype = msg.get("type")
            if mtype == "auth":
                try:
                    user = await auth.user_from_token(str(msg.get("token") or ""))
                    await ws.send_text(json.dumps({"type": "auth_ok", "user": _user_public(user)}))
                except AuthError as exc:
                    await ws.send_text(json.dumps({"type": "error", "message": str(exc)}))
                    await ws.close(code=4401)
                    return
            elif mtype == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
            elif mtype == "chat":
                if user is None:
                    await ws.send_text(json.dumps({"type": "error", "message": "Sign in required."}))
                    continue
                await _ws_chat(ws, user, msg)
            else:
                await ws.send_text(json.dumps({"type": "error", "message": "Unknown message."}))
    except WebSocketDisconnect:
        pass
    finally:
        telemetry.ws_connections -= 1


async def _ws_chat(ws: WebSocket, user: UserRecord, msg: dict[str, Any]) -> None:
    text = str(msg.get("text") or "").strip()
    regenerate = bool(msg.get("regenerate"))
    if not text and not regenerate:
        await ws.send_text(json.dumps({"type": "error", "message": "Empty message."}))
        return
    try:
        _friendly_rate_limit(user.id)
        await _check_quota(user)
        _acquire_chat_slot()
    except HTTPException as exc:
        await ws.send_text(
            json.dumps({"type": "error", "message": str(exc.detail)})
        )
        return

    try:
        conv_id = msg.get("conversation_id") or None
        speak = bool(msg.get("speak", True))
        think = bool(msg.get("think"))
        regenerated = False

        if conv_id is None:
            if regenerate:
                await ws.send_text(json.dumps({"type": "error", "message": "Nothing to regenerate yet."}))
                return
            conv = await store.create_conversation(user.id, _title_from(text))
            conv_id = conv.id
        else:
            conv = await store.get_conversation(conv_id)
            if conv is None or conv.user_id != user.id:
                await ws.send_text(json.dumps({"type": "error", "message": "Conversation not found."}))
                return

        mem_key = f"{user.id}:{conv_id}"
        if regenerate:
            redo_text = await _prepare_regenerate(user, conv_id, mem_key)
            if redo_text is None:
                await ws.send_text(json.dumps({"type": "error", "message": "Nothing to regenerate yet."}))
                return
            text = redo_text
            regenerated = True

        await ws.send_text(
            json.dumps({"type": "start", "conversation_id": conv_id, "think": think})
        )

        history = memory.get(mem_key)
        if not history:
            history = await store.get_messages(conv_id, limit=settings.memory_max_turns * 2)
            for h in history:
                memory.append(mem_key, h["role"], h["content"])

        from vebox.prompts import build_messages

        context = await _chat_context(user, conv_id, _client_info_from_headers(ws.headers))
        messages = build_messages(history, text, think=think, context=context)
        semantic_key = None  # see _chat_stream: exact cache only for chat
        full_parts: list[str] = []

        think_started = time.monotonic()
        think_done_sent = not think
        if think:
            await ws.send_text(json.dumps({"type": "thinking", "status": "start"}))

        async def _send_think_done() -> None:
            await ws.send_text(
                json.dumps(
                    {
                        "type": "thinking",
                        "status": "done",
                        "seconds": round(time.monotonic() - think_started, 1),
                    }
                )
            )

        try:
            # Check if we should run the demo script (when no keys are configured)
            has_keys = any(len(p.pool.keys) > 0 for p in router.providers)

            if not has_keys:
                from demo_agent import demo_stream
                async for item in demo_stream():
                    if not think_done_sent:
                        think_done_sent = True
                        await _send_think_done()
                    if isinstance(item, dict):
                        await ws.send_text(json.dumps(item))
                    else:
                        full_parts.append(item)
                        await ws.send_text(json.dumps({"type": "delta", "text": item}))
            else:
                async for item in agent.stream(messages, semantic_key=semantic_key):
                    if not think_done_sent:
                        think_done_sent = True
                        await _send_think_done()
                    if isinstance(item, dict):
                        await ws.send_text(json.dumps(item))
                    else:
                        full_parts.append(item)
                        await ws.send_text(json.dumps({"type": "delta", "text": item}))
        except Exception:  # noqa: BLE001
            log.exception("ws chat failed")
            await ws.send_text(
                json.dumps(
                    {
                        "type": "error",
                        "message": (
                            "The servers are under pressure right now — many people are "
                            "chatting. Please try again in a moment."
                        ),
                    }
                )
            )
            return

        if not think_done_sent:
            await _send_think_done()

        full_text = "".join(full_parts).strip()
        memory.append(mem_key, "user", text)
        memory.append(mem_key, "assistant", full_text)
        user_message_id = None
        if not regenerated:
            user_message_id = store.enqueue_message(conv_id, user.id, "user", text)
        assistant_message_id = store.enqueue_message(conv_id, user.id, "assistant", full_text)
        await store.touch_conversation(conv_id)
        telemetry.record_request("chat")

        done: dict[str, Any] = {
            "conversation_id": conv_id,
            "full_text": full_text,
            "assistant_message_id": assistant_message_id,
            "user_message_id": user_message_id,
        }
        if think:
            done["thought_seconds"] = round(time.monotonic() - think_started, 1)
        if speak and full_text:
            summary = await spoken_summary(router, full_text)
            audio = await tts.synthesize(summary)
            if audio:
                import base64

                done["audio_b64"] = base64.b64encode(audio).decode("ascii")
        await ws.send_text(json.dumps({"type": "done", **done}))
    finally:
        _release_chat_slot()


# ----------------------------------------------------------------------
# Admin (direct access only — never proxied through the Worker)
# ----------------------------------------------------------------------
@app.get("/admin/telemetry", dependencies=[Depends(require_admin)])
async def admin_telemetry() -> dict[str, Any]:
    snap = telemetry.snapshot()
    snap["pools"] = {name: pool.snapshot() for name, pool in router.pools.items()}
    snap["cache_ram"] = cache.stats()
    snap["memory_ram"] = memory.stats()
    return snap


@app.get("/admin/usage", dependencies=[Depends(require_admin)])
async def admin_usage() -> dict[str, Any]:
    """Aggregated token usage per provider (in-RAM + persisted events)."""
    by_provider: dict[str, dict[str, int]] = {}
    for name, bucket in telemetry.providers.items():
        by_provider[name] = {
            "tokens_in": bucket["tokens_in"],
            "tokens_out": bucket["tokens_out"],
            "requests": bucket["requests"],
        }
    # Merge persisted usage rows when the store keeps them (in-memory dev store).
    usage_rows = getattr(store, "usage", None)
    if isinstance(usage_rows, list):
        for row in usage_rows:
            bucket = by_provider.setdefault(
                row.get("provider", "unknown"),
                {"tokens_in": 0, "tokens_out": 0, "requests": 0},
            )
            bucket["tokens_in"] += int(row.get("tokens_in") or 0)
            bucket["tokens_out"] += int(row.get("tokens_out") or 0)
            bucket["requests"] += 1
    return {"providers": by_provider, "quota_rejections": telemetry.quota_rejections}


@app.get("/admin/pools", dependencies=[Depends(require_admin)])
async def admin_pools() -> dict[str, Any]:
    return {name: pool.snapshot() for name, pool in router.pools.items()}


# ----------------------------------------------------------------------
# Gradio console (mounted last at "/")
# ----------------------------------------------------------------------
import gradio as gr  # noqa: E402 — after routes so exact paths win


async def _console_chat(message: str, history: list[dict[str, str]]) -> str:
    """Engine console: a minimal smoke-test chat that bypasses auth (dev only)."""
    from vebox.prompts import build_messages

    history = history or []
    messages = build_messages(history[-10:], message)
    result = await agent.run(messages, semantic_key=ResponseCache.semantic_key(message))
    return result.text


from datetime import timezone  # noqa: E402

#: When this engine process started (shown on the console as the deploy time).
STARTED_AT = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
ENGINE_VERSION = app.version  # captured before gr.mount_gradio_app rebinds `app`

with gr.Blocks(title="VeboxAI Engine Console") as demo:
    gr.Markdown(
        "# VeboxAI Engine Console\n"
        "Backend status surface for the production UI at "
        "[ai.vebox.uz](https://ai.vebox.uz). "
        "Developed by [Vebox](https://vebox.uz)."
    )
    with gr.Row():
        health_md = gr.Markdown("Probing `/health`…")
    chat = gr.ChatInterface(_console_chat, title="Smoke-test chat")

    async def _refresh() -> str:
        h = await health()
        r = await ready()
        return (
            f"### ✅ Deployed · VeboxAI Engine {ENGINE_VERSION}\n"
            f"Started **{STARTED_AT}** · storage `{h['storage']['backend']}`\n\n"
            f"**/health:** `{h['status']}` · **/ready:** `{r['status']}` · "
            f"AI providers: {'`configured`' if r['providers_configured'] else '**NOT configured** — add GEMINI_API_KEYS / GROQ_API_KEYS in Space secrets'} · "
            f"storage: `{h['storage']['backend']}` "
            f"({'persistent' if h['storage']['persistent'] else 'volatile'}) "
            f"at `{h['storage']['data_dir']}` · "
            f"keys available: `{r['keys_available']}` · "
            f"cache entries: `{r['cache_entries']}` · "
            f"memory users: `{r['memory_users']}`"
        )

    demo.load(_refresh, outputs=health_md)

app = gr.mount_gradio_app(app, demo, path="/")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=settings.engine_port, log_level="info")
