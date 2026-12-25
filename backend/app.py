"""VeboxAI engine — FastAPI application + Gradio SDK console.

Route order matters: API routes are registered first, the Gradio console is
mounted at ``/`` last, so every exact API path wins over the console mount.

Endpoints
--------
Public (via Cloudflare Worker proxy):
  GET  /health, /ready           zero-compute liveness probes
  POST /api/auth/{register,login,github}
  GET  /api/me
  GET|POST /api/conversations, GET|DELETE /api/conversations/{id}
  GET  /api/conversations/{id}/messages
  POST /api/chat                 SSE streaming chat (tools + failover)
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
from contextlib import asynccontextmanager
from typing import Any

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
store = make_store(settings.database_url)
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
        "VeboxAI engine started — keys: gemini=%s groq=%s openrouter=%s",
        len(settings.gemini_keys), len(settings.groq_keys), len(settings.openrouter_keys),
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
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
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


def _friendly_rate_limit(user_id: str) -> None:
    try:
        limiter.check(user_id)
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
                "You've reached today's message allowance — it resets at midnight. "
                "Thanks for keeping VeboxAI snappy for everyone."
            ),
            headers={"Retry-After": "3600"},
        )


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ----------------------------------------------------------------------
# Health (zero heavy compute)
# ----------------------------------------------------------------------
@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "veboxai-engine"}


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
    }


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
) -> list[dict[str, str]]:
    conv = await store.get_conversation(conv_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return await store.get_messages(conv_id, limit=100)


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
# Chat (SSE)
# ----------------------------------------------------------------------
async def _chat_stream(user: UserRecord, text: str, conv_id: str | None, speak: bool):
    """Yield SSE frames for one chat turn."""
    yield _sse("start", {"conversation_id": conv_id or ""})

    if conv_id is None:
        conv = await store.create_conversation(user.id, _title_from(text))
        conv_id = conv.id
    else:
        conv = await store.get_conversation(conv_id)
        if conv is None or conv.user_id != user.id:
            yield _sse("error", {"message": "Conversation not found."})
            return

    mem_key = f"{user.id}:{conv_id}"
    history = memory.get(mem_key)
    if not history:
        history = await store.get_messages(conv_id, limit=settings.memory_max_turns * 2)
        for h in history:
            memory.append(mem_key, h["role"], h["content"])

    from vebox.prompts import build_messages

    messages = build_messages(history, text)
    semantic_key = ResponseCache.semantic_key(text)

    full_parts: list[str] = []
    try:
        # Check if we should run the demo script (when no keys are configured)
        has_keys = any(len(p.pool.keys) > 0 for p in router.providers)
        
        if not has_keys:
            from demo_agent import demo_stream
            async for item in demo_stream():
                if isinstance(item, dict):
                    yield _sse(item["type"], item)
                else:
                    full_parts.append(item)
                    yield _sse("delta", {"text": item})
        else:
            async for item in agent.stream(messages, semantic_key=semantic_key):
                if isinstance(item, dict):
                    yield _sse(item["type"], item)
                else:
                    full_parts.append(item)
                    yield _sse("delta", {"text": item})
    except Exception:  # noqa: BLE001 — never leak internals
        log.exception("chat stream failed")
        yield _sse("error", {"message": "I hit a snag — please try again."})
        return

    full_text = "".join(full_parts).strip()
    memory.append(mem_key, "user", text)
    memory.append(mem_key, "assistant", full_text)
    store.enqueue_message(conv_id, user.id, "user", text)
    store.enqueue_message(conv_id, user.id, "assistant", full_text)
    await store.touch_conversation(conv_id)
    telemetry.record_request("chat")
    telemetry.record_latency(0.0)

    payload: dict[str, Any] = {
        "conversation_id": conv_id,
        "full_text": full_text,
    }

    if speak and full_text:
        summary = await spoken_summary(router, full_text)
        audio = await tts.synthesize(summary)
        if audio:
            import base64

            payload["audio_b64"] = base64.b64encode(audio).decode("ascii")

    yield _sse("done", payload)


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
    if not text:
        raise HTTPException(status_code=400, detail="Message text is required.")
    if len(text) > 8_000:
        raise HTTPException(status_code=400, detail="That message is too long.")
    _friendly_rate_limit(user.id)
    await _check_quota(user)
    conv_id = payload.get("conversation_id") or None
    speak = bool(payload.get("speak"))
    return StreamingResponse(
        _chat_stream(user, text, conv_id, speak),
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
    if not text:
        await ws.send_text(json.dumps({"type": "error", "message": "Empty message."}))
        return
    try:
        _friendly_rate_limit(user.id)
        await _check_quota(user)
    except HTTPException as exc:
        await ws.send_text(
            json.dumps({"type": "error", "message": str(exc.detail)})
        )
        return

    conv_id = msg.get("conversation_id") or None
    speak = bool(msg.get("speak", True))

    if conv_id is None:
        conv = await store.create_conversation(user.id, _title_from(text))
        conv_id = conv.id
    else:
        conv = await store.get_conversation(conv_id)
        if conv is None or conv.user_id != user.id:
            await ws.send_text(json.dumps({"type": "error", "message": "Conversation not found."}))
            return

    await ws.send_text(json.dumps({"type": "start", "conversation_id": conv_id}))

    mem_key = f"{user.id}:{conv_id}"
    history = memory.get(mem_key)
    if not history:
        history = await store.get_messages(conv_id, limit=settings.memory_max_turns * 2)
        for h in history:
            memory.append(mem_key, h["role"], h["content"])

    from vebox.prompts import build_messages

    messages = build_messages(history, text)
    semantic_key = ResponseCache.semantic_key(text)
    full_parts: list[str] = []

    try:
        # Check if we should run the demo script (when no keys are configured)
        has_keys = any(len(p.pool.keys) > 0 for p in router.providers)
        
        if not has_keys:
            from demo_agent import demo_stream
            async for item in demo_stream():
                if isinstance(item, dict):
                    await ws.send_text(json.dumps(item))
                else:
                    full_parts.append(item)
                    await ws.send_text(json.dumps({"type": "delta", "text": item}))
        else:
            async for item in agent.stream(messages, semantic_key=semantic_key):
                if isinstance(item, dict):
                    await ws.send_text(json.dumps(item))
                else:
                    full_parts.append(item)
                    await ws.send_text(json.dumps({"type": "delta", "text": item}))
    except Exception:  # noqa: BLE001
        log.exception("ws chat failed")
        await ws.send_text(
            json.dumps({"type": "error", "message": "I hit a snag — please try again."})
        )
        return

    full_text = "".join(full_parts).strip()
    memory.append(mem_key, "user", text)
    memory.append(mem_key, "assistant", full_text)
    store.enqueue_message(conv_id, user.id, "user", text)
    store.enqueue_message(conv_id, user.id, "assistant", full_text)
    await store.touch_conversation(conv_id)
    telemetry.record_request("chat")

    done: dict[str, Any] = {"conversation_id": conv_id, "full_text": full_text}
    if speak and full_text:
        summary = await spoken_summary(router, full_text)
        audio = await tts.synthesize(summary)
        if audio:
            import base64

            done["audio_b64"] = base64.b64encode(audio).decode("ascii")
    await ws.send_text(json.dumps({"type": "done", **done}))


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
            f"**/health:** `{h['status']}` · **/ready:** `{r['status']}` · "
            f"keys available: `{r['keys_available']}` · "
            f"cache entries: `{r['cache_entries']}` · "
            f"memory users: `{r['memory_users']}`"
        )

    demo.load(_refresh, outputs=health_md)

app = gr.mount_gradio_app(app, demo, path="/")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=settings.engine_port, log_level="info")
