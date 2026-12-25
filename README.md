# VeboxAI — Voice-First Production System

**VeboxAI** is the voice-first assistant by [Vebox](https://vebox.uz), serving
`vebox.uz` / `ai.vebox.uz`. Speak naturally in any language (including
code-switching), get concise spoken answers, and keep the full transcript in
chat — with ChatGPT-grade UX, dark & light modes, and PWA installability.

> Everything in this repository — code, comments, docs, templates, commits — is
> written in clean, idiomatic English.

## System at a glance

```
Browser PWA (React+Vite+TS)
   │  https://ai.vebox.uz
   ▼
Cloudflare Worker (thin)  ── CORS lock · auth forwarding · soft rate limit
   │  /api/* + /ws/*            ✗ /admin/* refused (admin goes direct)
   ▼
Inference Engine (HF Space · FastAPI + Gradio · Python 3.12)
   ├─ keypool: comma-separated multi-key rotation + health scoring + cooldown
   ├─ router: Gemini → Groq → OpenRouter, invisible cross-provider failover
   ├─ cache: bounded TTL/LRU exact + semantic response cache
   ├─ memory: bounded per-user RAM context (instant voice turns)
   ├─ voice: Whisper STT → agent/tools → spoken summary → edge-tts ≥7.3.1
   └─ telemetry → /admin (React charts, polled directly — zero Worker quota)
   ▼
Neon PostgreSQL (auth · conversations · batched messages · usage)
```

Full diagram & boundaries: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Repository layout

| Path | What it is |
|---|---|
| `backend/` | Inference engine (Hugging Face Space root): providers, key rotation, router, voice pipeline, tools, auth, admin API — **40 pytest tests** |
| `worker/` | Cloudflare Worker: thin WS/API proxy — **7 node:test tests** |
| `frontend/` | Cloudflare Pages app: React + Vite + TypeScript + PWA + admin charts |
| `db/` | Neon PostgreSQL schema (`schema.sql`) |
| `docs/` | Research findings (cited, 2026), architecture, setup, verification |
| `.github/` | CI + auto-deploy workflows, issue/PR templates |

## Quick start (local)

```bash
# 1) Engine
python -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements-dev.txt
export ALLOW_DEV_ORIGINS=true JWT_SECRET=dev ADMIN_TOKEN=dev-admin
(cd backend && python app.py)          # → http://127.0.0.1:7860

# 2) UI (separate terminal — proxies /api + /ws to the engine)
cd frontend && npm ci && npm run dev   # → http://localhost:5173
```

No provider keys? The app still boots: chats answer with a friendly fallback,
and every smoke test in `docs/VERIFICATION.md` still passes.

## Quality gates

```bash
cd backend  && ruff check . && pytest -q     # 40 passed
cd worker   && npm run typecheck && npm test # 7 passed
cd frontend && npm run typecheck && npm run build
```

All three run in CI on every push ([`.github/workflows/ci.yml`](.github/workflows/ci.yml));
`main` pushes also auto-deploy the engine (HF), the proxy (Worker), and the UI (Pages).

## Documentation

* [`docs/RESEARCH-2026.md`](docs/RESEARCH-2026.md) — verified 2026 findings: provider
  free-tier limits, HF Spaces/ZeroGPU realities, Cloudflare & Neon quotas,
  edge-tts 403 fix chain (all cited).
* [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — blueprint, file tree, hard rules.
* [`docs/SETUP.md`](docs/SETUP.md) — secrets & environment checklist.
* [`docs/VERIFICATION.md`](docs/VERIFICATION.md) — smoke tests & acceptance plan.

## Hard rules encoded in this repo

1. **CORS lock** to `https://ai.vebox.uz` (+ explicitly enabled dev origins).
2. **Admin never rides the Worker** — telemetry polling preserves the
   100k-requests/day edge budget.
3. **Secrets only in env/Secrets managers** — `.env.example` documents names, never values.
4. **Identity lock** — user-facing copy says only *VeboxAI, by Vebox*; no
   provider/quota/infra details anywhere in UI, ToS, or replies.
5. **Invisible failover** — key/provider switches happen below the API surface.
6. **Quota-smart persistence** — batched/debounced writes, bounded RAM caches.

---

by [**Vebox**](https://vebox.uz) · [Terms](frontend/src/pages/TermsPage.tsx)
