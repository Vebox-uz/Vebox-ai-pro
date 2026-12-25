# VeboxAI — System Architecture

VeboxAI (`vebox.uz` / `ai.vebox.uz`) is a voice-first production assistant built as four
independently deployable parts plus a shared database. Everything is written in English.

```
                       ┌─────────────────────────────────────────────────────┐
                       │                Browser (PWA)                        │
                       │   React + Vite + TS  ·  dark/light ·  voice-first   │
                       └───────────────┬───────────────────────┬─────────────┘
                                       │  https://ai.vebox.uz  │  direct (admin only)
                                       ▼                       │
                       ┌───────────────────────────────┐       │
                       │  Cloudflare Worker (thin)      │       │
                       │  · CORS lock → ai.vebox.uz     │       │
                       │  · auth header forwarding      │       │
                       │  · soft in-memory rate limit   │       │
                       │  · /api/* + /ws/* proxy        │       │
                       │  · NEVER serves /admin/*       │       │
                       └───────────────┬───────────────┘       │
                                       │                       │
                                       ▼                       ▼
                       ┌─────────────────────────────────────────────────────┐
                       │  Inference Engine (HF Space / Docker / VPS)         │
                       │  FastAPI + Gradio SDK · Python 3.12                 │
                       │                                                     │
                       │  keypool ──► router ──► providers                   │
                       │   (round-    (cross-    · Gemini                    │
                       │    robin,     provider  · Groq (chat + Whisper)     │
                       │    cooldown)  failover) · OpenRouter (:free)        │
                       │                                                     │
                       │  cache (TTL/LRU exact+semantic)                     │
                       │  memory (bounded per-user RAM context)              │
                       │  voice: STT → agent/tools → spoken summary → edge-tts│
                       │  tools: web search · time · math · units            │
                       │  telemetry → /admin (direct, never via Worker)      │
                       └───────┬───────────────────────────────┬─────────────┘
                               │ batched/debounced writes       │ admin reads
                               ▼                               ▼
                       ┌───────────────────┐         ┌──────────────────────┐
                       │ Neon PostgreSQL   │         │ Admin dashboard      │
                       │ auth · convos ·   │         │ (React charts,       │
                       │ messages · usage  │         │  direct to engine)   │
                       └───────────────────┘         └──────────────────────┘
```

## Repository file tree

```
.
├── README.md
├── LICENSE
├── .env.example
├── .gitignore
├── docs/
│   ├── RESEARCH-2026.md          # cited 2026 findings (research-before-coding)
│   ├── ARCHITECTURE.md           # this file
│   ├── SETUP.md                  # secrets & environment checklist
│   └── VERIFICATION.md           # smoke tests & acceptance plan
├── backend/                      # inference engine (Hugging Face Space root)
│   ├── README.md                 # Space YAML front matter (sdk: gradio)
│   ├── app.py                    # FastAPI + Gradio, /health, /ready, /ws, /api, /admin
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── vebox/
│   │   ├── config.py             # env parsing incl. comma-separated key lists
│   │   ├── keypool.py            # multi-key rotation: round-robin + health + cooldown
│   │   ├── router.py             # ordered cross-provider failover (invisible to users)
│   │   ├── registry.py           # dynamic model registry with discovery/fallback
│   │   ├── cache.py              # TTL/LRU exact + semantic response cache
│   │   ├── memory.py             # bounded per-user RAM context cache (LRU eviction)
│   │   ├── prompts.py            # concise system prompt: identity lock + injection defense
│   │   ├── agent.py              # tool-loop agent (uniform JSON tool protocol)
│   │   ├── db.py                 # Neon layer: batched writes, debounce, soft quotas
│   │   ├── auth.py               # email/password (scrypt) + GitHub OAuth + HS256 JWT
│   │   ├── ratelimit.py          # friendly token-bucket soft limiting
│   │   ├── telemetry.py          # in-RAM metrics for the admin panel
│   │   ├── providers/
│   │   │   ├── base.py           # Provider ABC, ProviderError, shared httpx client
│   │   │   ├── gemini.py         # Google Generative Language API
│   │   │   ├── groq.py           # OpenAI-compatible chat + Whisper STT
│   │   │   └── openrouter.py     # OpenAI-compatible :free models
│   │   ├── voice/
│   │   │   ├── stt.py            # audio → text (Groq Whisper, key rotation)
│   │   │   ├── tts.py            # edge-tts ≥7.3.1, chunking + jittered 403 backoff
│   │   │   └── summarize.py      # long answer → concise spoken summary
│   │   └── tools/
│   │       ├── registry.py       # tool registration + JSON schemas
│   │       ├── websearch.py      # DuckDuckGo (speakable short facts, no HTML dumps)
│   │       ├── timeutil.py       # time/timezone helpers
│   │       ├── mathutil.py       # safe arithmetic
│   │       └── units.py          # unit conversions
│   └── tests/                    # pytest: keypool, router, cache, memory, auth, tools
├── worker/                       # Cloudflare Worker (thin WS/API proxy)
│   ├── src/index.ts
│   ├── wrangler.toml
│   ├── package.json / tsconfig.json
│   └── README.md
├── frontend/                     # React + Vite + TS + PWA, deployed as ONE Cloudflare Worker (assets = page)
│   ├── index.html / vite.config.ts / tsconfig.json / package.json
│   ├── wrangler.toml            # ONE Worker: serves ./dist (page) + proxies API
│   ├── proxy.mjs                # edge proxy → https://ahmadjon09-vebox-ai-demo.hf.space
│   ├── public/                   # manifest, service worker, icons, og image
│   └── src/
│       ├── main.tsx / App.tsx
│       ├── styles/theme.css      # dark & light design tokens
│       ├── lib/                  # api (SSE), ws (voice loop), auth, store
│       ├── components/           # Sidebar, MessageList, Composer, VoiceOrb, Logo…
│       ├── pages/                # Chat, Login, Terms, Admin
│       └── admin/                # React charts (tokens, tools, cache, key health)
├── db/
│   ├── schema.sql                # Neon schema (auth, conversations, usage, quotas)
│   └── README.md
└── .github/
    ├── workflows/
    │   ├── ci.yml                # lint + typecheck + tests for all three targets
    │   └── deploy-hf.yml         # hub-sync backend/ → HF Space + health check
    │                             # (client/worker deploy is manual: cd frontend && npm run deploy)
    ├── ISSUE_TEMPLATE/           # bug report + feature request (English)
    └── PULL_REQUEST_TEMPLATE.md
```

## Domain boundaries (hard rules)

1. **CORS lock:** only `https://ai.vebox.uz` (plus explicitly enabled local dev origins)
   may call the engine or the Worker.
2. **Worker stays thin:** the single frontend Worker serves the SPA and proxies
   chat + auth + STT/TTS + admin telemetry to the engine (all same-origin; no
   build-time URLs needed). Rate limiting stays at the engine.
3. **No secrets in code:** keys live only in GitHub Secrets / HF Space secrets / Cloudflare
   secrets / `.env` (git-ignored). `.env.example` documents names only.
4. **Identity lock:** user-facing text identifies the assistant only as **VeboxAI,
   developed by Vebox** (`https://vebox.uz`). Provider, quota, and infrastructure details
   never appear in UI, ToS, or replies.
5. **Invisible failover:** provider/key switches happen below the API surface; users see a
   continuous conversation, never an upstream error string.
6. **Quota-smart persistence:** batch + debounce DB writes; never write per token; keep
   active-user context in bounded RAM with clean eviction.

## Request lifecycle (one voice turn)

1. Browser records audio → `POST /api/stt` (via Worker) → Groq Whisper (key pool) → text.
2. `WS /ws` (or SSE `/api/chat`) carries `{type:"chat", text}` to the engine.
3. Engine resolves conversation context from the bounded RAM cache (falling back to Neon).
4. `agent` runs the uniform tool loop: model may emit `TOOL:{json}` for web/time/math/units;
   results are re-fed as untrusted data.
5. `router` answers through `cache → provider pool (Gemini → Groq → OpenRouter)` with
   cross-provider failover on 429/5xx/timeouts; telemetry records every hop.
6. Full text streams to the chat; `summarize` condenses it; `tts` synthesizes Microsoft
   Neural speech (chunked, retried) → audio frames pushed over the same WS.
7. The message is appended to the batched writer; Neon receives a debounced flush.
