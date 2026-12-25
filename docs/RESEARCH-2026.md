# VeboxAI — Verified Research Findings (December 2026)

All findings below were verified against live sources in December 2026 before any
implementation work. Citations use the format `[id](url)`.

---

## 1. Provider model discovery & free-tier quotas

### Google Gemini API (free tier)
- Free models on the API: `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3-flash-preview`,
  `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, plus open `gemma-4-*` models [1](https://www.aifreeapi.com/en/posts/google-gemini-api-free-tier).
- `gemini-2.5-pro` and `gemini-2.5-flash` are deprecated; since **2026-12-01** calls to them
  auto-route to `gemini-3.8-flash` and `gemini-3.5-flash-lite` respectively [4](https://leanopstech.com/blog/gemini-api-free-tier-limits/).
- Free limits are measured **per project** (not per key) in RPM / TPM / RPD; daily quotas reset
  at midnight Pacific. Google no longer publishes the numbers centrally — they are shown in the
  AI Studio rate-limit console. Reported values: ~5 RPM / 20 RPD on Flash-class models and
  ~15 RPM / 500 RPD on Flash-Lite [1](https://www.aifreeapi.com/en/posts/google-gemini-api-free-tier) [3](https://dev.to/hassann/gemini-api-free-tier-in-2026-limits-models-and-when-you-get-billed-4081).
- Hitting a limit returns HTTP `429` immediately; there is no billing fallback on free tier [3](https://dev.to/hassann/gemini-api-free-tier-in-2026-limits-models-and-when-you-get-billed-4081).

### Groq (free plan)
- Active free chat models: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` [1](https://klymentiev.com/blog/groq-pricing).
- **All Llama chat models were shut down for free/developer accounts on 2026-08-16**
  (`llama-3.3-70b-versatile`, `llama-3.1-8b-instant`); `qwen/qwen3.6-27b` was retired 2026-09-14 [3](https://luciqa.com/blog/groq-free-tier-rate-limits/).
- STT: `whisper-large-v3` and `whisper-large-v3-turbo` remain free; audio capped at
  1,800 audio-seconds/hour and 7,200/day after the 2026-12-14 limit change [1](https://klymentiev.com/blog/groq-pricing).
- Free-tier request limits were **reduced effective 2026-12-14 to 10 RPM / 100 RPD**
  (previously 30 RPM / 1,000 RPD); `retry-after` appears only on 429 [1](https://klymentiev.com/blog/groq-pricing) [3](https://luciqa.com/blog/groq-free-tier-rate-limits/).
- Consequence: multi-key rotation + cross-provider failover is mandatory, and per-key
  cooldown must respect `Retry-After`.

### OpenRouter (free models)
- Model IDs ending in `:free` cost $0/token; the router `openrouter/free` is also free [1](https://byoklist.com/guides/openrouter-free-models).
- Free-plan limits: **20 requests/min**, and **50 requests/day** until the account has
  purchased $10 of credits lifetime (then 1,000/day). Daily count resets at 00:00 UTC [3](https://openrouter.ai/collections/free-models).
- Free lineup rotates often (Dec 2026: Nemotron 3.5 family, Gemma 4, GLM 5.3, Particle-1, …) [1](https://byoklist.com/guides/openrouter-free-models).
- `429` responses carry `X-RateLimit-*` headers; a negative balance blocks free models with `402` [1](https://byoklist.com/guides/openrouter-free-models).

### Design consequences
- A dynamic model registry with automatic discovery (`/models` endpoints) plus ordered
  fallback lists is required — hard-coded model IDs rot within months (see Llama shutdown).
- Key pools must parse comma-separated env vars, round-robin, score health, and cool down
  on `429` / quota / `5xx` with exponential backoff.

---

## 2. Hugging Face Spaces: CPU/Gradio/ZeroGPU pitfalls (2026 reality)

- **Gradio/Docker compute Spaces now require a paid plan.** On free accounts, creating,
  duplicating, or moving a Gradio Space to `cpu-basic` fails with **HTTP 402**; static
  Spaces remain free [4](https://github.com/huggingface/huggingface_hub/blob/main/docs/source/en/guides/manage-spaces.md) [1](https://dev.to/ikers/building-a-rag-app-in-python-and-auto-deploying-it-to-hugging-face-spaces-with-github-actions-ghk).
- Free personal accounts in good standing can host up to **two ZeroGPU Spaces**; ZeroGPU
  refuses to start an app that exposes **no `@spaces.GPU` function** ("No @spaces.GPU function
  detected during startup") [4](https://github.com/pratikkmane/dsci515-neural-option-pricing/pull/11).
- Fix pattern: `import spaces` (installed in the Gradio SDK base image on every tier;
  the decorator is a transparent no-op off-ZeroGPU) and define a real or unused
  `@spaces.GPU`-decorated function so startup succeeds while all work stays on CPU
  [5](https://github.com/huggingface/skills/blob/main/skills/huggingface-zerogpu/SKILL.md).
- ZeroGPU specifics: model loading must happen **outside** `@spaces.GPU`; decorated functions
  run in a separate process (arguments must be picklable); Python version must be pinned
  [5](https://github.com/huggingface/skills/blob/main/skills/huggingface-zerogpu/SKILL.md).
- Zombie/stuck-port failures (`address already in use`) come from a previous process holding
  the port; mitigation: single-process launch, `reuse_port`, and a `/health` endpoint that
  does zero heavy compute so orchestrators can probe cheaply. OOM on 16 GB CPU hosts comes
  from unbounded in-process caches — all RAM caches in this repo are bounded with LRU
  eviction and explicit byte/entry budgets.
- **Deploy automation:** official `huggingface/hub-sync` GitHub Action mirrors a
  subdirectory of the GitHub repo into the Space (`HF_TOKEN` secret, supports
  `subdirectory: backend`) [1](https://huggingface.co/docs/hub/en/spaces-github-actions) [2](https://huggingface.co/docs/hub/en/repositories-github-actions).

**Architecture consequence:** the engine is host-agnostic. It runs on a ZeroGPU Gradio Space
(via `app.py`), in Docker, or on any VPS — same code path, `/health` + `/ready` included.

---

## 3. Edge & database quota preservation

### Cloudflare Workers (Free plan)
- **100,000 requests/day** per account (reset 00:00 UTC, shared across all Workers;
  exceeding returns Error 1027). **10 ms CPU time per invocation**; 50 subrequests/request;
  128 MB memory [1](https://developers.cloudflare.com/workers/platform/pricing/) [2](https://developers.cloudflare.com/workers/platform/limits/).
- **WebSocket economics:** the initial Upgrade request counts as one request; messages routed
  through the Worker do **not** count as requests (incoming WS messages count at 20:1 only
  for Durable Object billing) [1](https://developers.cloudflare.com/workers/platform/pricing/).
- **Static assets are free and unlimited** [2](https://developers.cloudflare.com/workers/platform/limits/).
- Duration (wall-clock) is free on the Free plan; only CPU time is metered — waiting on
  `fetch()` does not consume CPU budget [2](https://developers.cloudflare.com/workers/platform/limits/).

**Design consequence:** the Worker stays a *thin* proxy (CORS, auth header forwarding,
soft in-memory rate limiting, streaming passthrough). Admin telemetry/polling is served by
the backend **directly** and is never routed through the Worker. Chat streaming rides the
free WebSocket path instead of burning HTTP request quota.

### Neon PostgreSQL (Free plan)
- 100 projects, 10 branches/project, **100 CU-hours compute/project/month**,
  **1 GB storage/project** (20 GB account-wide), **5 GB egress/project/month**,
  autoscale up to 2 CU (≈8 GB RAM), **scale-to-zero after 5 minutes idle**
  (cold start in a few hundred ms) [1](https://neon.com/docs/introduction/plans).
- Hitting CU-hours or egress suspends compute (HTTP 402 style failures); hitting 1 GB fails
  writes only; no data is ever deleted [1](https://neon.com/docs/introduction/plans).

**Design consequence:** persistence layer uses **batched, debounced writes** (no per-token
DB writes), compact message rows, RAM-resident per-user working memory for active turns,
and connection pooling tolerant of scale-to-zero cold starts (lazy connect + retry).

---

## 4. Voice & audio stack (`edge-tts`)

- Since **October 2026** the legacy synthesis WebSocket (`speech.platform.bing.com/edge/v1`)
  answers **403** in many regions; Microsoft Edge 155 synthesizes through
  `api.msedgeservices.com` with a `Sec-MS-GEC` **v2** token [1](https://github.com/rany2/edge-tts/issues/490).
- `edge-tts` **7.3.0** (2026-10-13) added the v2 token; **7.3.1** fixed locale-dependent
  `Date`-header parsing — pin `edge-tts>=7.3.1`, and remember that a long-running process
  must be **restarted** after upgrade (modules are imported once) [3](https://dev.to/jonasfilhodev/my-tts-library-satisfied-the-version-range-but-the-endpoint-required-a-new-token-35mn).
- The token is valid inside a rolling **5-minute window** derived from the local clock;
  clocks must be NTP-synced, and the library's skew retry reads the server `Date` header [1](https://github.com/rany2/edge-tts/issues/490).
- Handshake-level 403s raise `WSServerHandshakeError` (not `ClientResponseError`), so the
  legacy skew-retry path may not fire — applications need their own **jittered backoff retry**
  around synthesis, and should **chunk long text into sentences** to bound the blast radius
  of a mid-stream failure [1](https://github.com/rany2/edge-tts/issues/490).
- The voice-list endpoint stays on the legacy host; only the WSS URL moved [1](https://github.com/rany2/edge-tts/issues/490).

**Design consequence:** the TTS wrapper pins `edge-tts>=7.3.1`, synthesizes per-sentence
chunks with jittered exponential backoff on 403/handshake errors, degrades gracefully to
text-only replies, and never surfaces provider internals to end users.

---

## Quota math (why multi-provider pooling is required)

Rough single-key daily ceiling if one provider were used alone (free tier, Dec 2026):

| Provider | Chat limit (free) | Effective ceiling |
|---|---|---|
| Gemini Flash | ~5 RPM / 20 RPD | ~20 chats/day |
| Gemini Flash-Lite | ~15 RPM / 500 RPD | ~500 chats/day |
| Groq | 10 RPM / 100 RPD | ~100 chats/day |
| OpenRouter `:free` | 20 RPM / 50 RPD (1,000 with $10 lifetime credits) | 50–1,000 chats/day |

With `N` independent keys per provider plus cross-provider failover, capacity multiplies
roughly by `N` per provider and the router keeps serving while any pool member is healthy —
which is exactly what `vebox.keypool` + `vebox.router` implement.
