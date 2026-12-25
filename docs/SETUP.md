# VeboxAI — Deployment & Secrets Checklist

Everything secret lives in GitHub Secrets / HF Space secrets / Cloudflare vars —
never in code (`.env` is git-ignored; `.env.example` lists names only).

## 0. One-time: accounts

| Service | Purpose | Create at |
|---|---|---|
| Hugging Face | Inference engine Space (Gradio SDK) | huggingface.co |
| Cloudflare | ONE Worker = client page + edge proxy (manual `wrangler deploy`) | dash.cloudflare.com |
| Neon | PostgreSQL (auth, conversations, usage) | neon.com |
| Google AI Studio | Gemini API keys | aistudio.google.com |
| Groq | Chat + Whisper STT keys | console.groq.com |
| OpenRouter | Free-model keys (optional 3rd provider) | openrouter.ai |
| GitHub OAuth App | "Continue with GitHub" sign-in | github.com/settings/developers |

## 1. GitHub repository settings

**Settings → Secrets and variables → Actions**

The only workflow that deploys anything is `deploy-hf.yml` (the engine → the
HF Space). The client + edge proxy are deployed **manually** by you with
`wrangler` (see §3) — no Cloudflare tokens are needed in GitHub Actions.

| Secret | Value |
|---|---|
| `HF_TOKEN` | HF token with **write** scope (fine-grained, scoped to the Space) |

| Variable | Value |
|---|---|
| `HF_SPACE` | `ahmadjon09-vebox-ai-demo` (the Space repo id) |

**GitHub OAuth app:** set the callback URL to `https://ai.vebox.uz/login`
(and `http://localhost:5173/login` for dev).

## 2. Hugging Face Space

1. Create a Space → SDK **Gradio** → hardware **ZeroGPU** (free accounts;
   `cpu-basic` now returns HTTP 402 without a paid plan — since July 2026 HF
   only hosts Gradio/Docker Spaces on free accounts via ZeroGPU, which needs
   a verified account older than 30 days).

   > The engine declares one trivial `@spaces.GPU` stub in `app.py` — a
   > ZeroGPU Space refuses to start with *"No @spaces.GPU function detected
   > during startup"* without it. The stub is never called; the engine itself
   > is pure CPU. The deploy workflow never calls `repos create` when the
   > Space already exists (that endpoint returns 402 even for existing
   > Spaces) — it just uploads.
2. Add **secrets** (Space settings → Variables and secrets):

| Secret | Notes |
|---|---|
| `GEMINI_API_KEYS` | comma-separated: `k1,k2,k3` |
| `GROQ_API_KEYS` | comma-separated |
| `OPENROUTER_API_KEYS` | comma-separated (optional) |
| `DATABASE_URL` | Neon pooled connection string (`postgresql://…?sslmode=require`) |
| `JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ADMIN_TOKEN` | long random string for the admin dashboard |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | OAuth app credentials |
| `ALLOWED_ORIGINS` | `https://ai.vebox.uz,https://vebox.uz` |

3. Push to `main` — `deploy-hf.yml` mirrors `backend/` and waits for `/health`.

### 2b. Storage Bucket (persistent `/data` mount)

HF Spaces have an ephemeral filesystem — without a bucket, everything the
engine stores in RAM is lost on restart/sleep/rebuild. Attach a bucket so the
engine can persist data across restarts:

1. Space settings → **Storage Bucket** → toggle on → **Create new bucket**
   (e.g. `vebox-ai-demo-storage`).
2. **Mount path:** `/data` · **Access mode:** Read & Write (as in the screenshot).
3. **Bucket visibility: Private** for real user data. The screenshot shows
   *Public* — a public bucket's files are downloadable by anyone who knows
   the URL, and `vebox-data.json` contains emails, password hashes and chat
   history. Public is only acceptable for a throwaway demo.
4. Add the secret `DATA_DIR=/data` (Space settings → Variables and secrets).
   It is auto-detected when `/data` exists, but setting it explicitly makes
   the mount obvious in the Space config.

How the engine uses it (`backend/vebox/storage.py` + `FileStore` in
`backend/vebox/db.py`):

| Priority | Backend | Survives restart? |
|---|---|---|
| 1 | Neon Postgres (`DATABASE_URL`) | ✅ |
| 2 | Bucket file store (`<DATA_DIR>/vebox-data.json`, atomic tmp+fsync+rename, debounced 5 s flush) | ✅ |
| 3 | In-memory store (dev/tests, or bucket not writable) | ❌ |

Verify after deploy: `GET /health` returns
`storage: {backend: "file", persistent: true, data_dir: "/data", …}` and
`/ready` returns `storage_backend` / `storage_persistent`. The Gradio console
at `/` shows the same line. Secrets (provider keys, `JWT_SECRET`) are never
written to the bucket — only application data.

Local development uses the same code path with `./data` (git-ignored):
`DATA_DIR=./data` when running the engine outside HF.

## 3+4. Cloudflare: client + edge proxy — ONE command, zero dashboard setup

The client (React SPA) and the edge proxy are a **single Cloudflare Worker**
(`frontend/wrangler.toml` + `frontend/proxy.mjs`). The Worker:

- serves the built SPA (`./dist`) via Workers Assets, with SPA fallback to
  `index.html` for client-side routes (this *is* the "page"), and
- reverse-proxies `/api/*`, `/ws/*` (WebSocket streaming!), `/admin/*`,
  `/health`, `/ready` to the engine at
  `https://ahmadjon09-vebox-ai-demo.hf.space` (server-to-server, so engine
  CORS never blocks the browser; CORS headers are re-added at the edge).

You need **nothing configured in the Cloudflare dashboard** — `wrangler deploy`
auto-creates the Worker and wires the asset serving. `BACKEND_ORIGIN`,
`ALLOWED_ORIGINS` and `RATE_LIMIT_PER_MIN` are already set in
`frontend/wrangler.toml`.

```bash
cd frontend
npm install
npm run cf:login     # one-time browser login; account is auto-detected
npm run deploy       # = npm run build && wrangler deploy  → creates Worker + page
```

That's it — the app is live at `https://vebox-ai-demo.<your-subdomain>.workers.dev`
(`workers_dev = true`, no custom domain needed for the demo).

Optional, only if you want the custom domain `ai.vebox.uz` (zone on Cloudflare):
add to `frontend/wrangler.toml`:

```toml
[[routes]]
pattern = "ai.vebox.uz"
custom_domain = true
```

and add `https://ai.vebox.uz` to `ALLOWED_ORIGINS` (already there by default).

> The legacy standalone proxy in `worker/` still works if you ever prefer a
> separate Worker, but the unified `frontend/` deploy above replaces both the
> old `deploy-worker.yml` and `deploy-frontend.yml` GitHub workflows, which
> have been removed — client deployment is fully manual by design.

## 5. Neon database

**Storage split:** with `DATABASE_URL` set, *accounts* (email, GitHub id, password hash, role, avatar filename) live in Neon Postgres, while *chats, messages, feedback, usage and avatar images* live in `DATA_DIR` (`/data` = HF Storage Bucket). Without `DATABASE_URL` everything is in `DATA_DIR`. Nothing to do: the engine applies `backend/vebox/schema.sql` automatically on its first Postgres connect (idempotent, `IF NOT EXISTS`). Manual alternative: `psql "$DATABASE_URL" -f backend/vebox/schema.sql`.

Free-plan guardrails the app already respects: 100 CU-hours/month,
1 GB/project, 5 GB egress, scale-to-zero after 5 min (lazy reconnects).

## 6. Local development

```bash
# Engine
python -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements-dev.txt
export ALLOW_DEV_ORIGINS=true JWT_SECRET=dev-secret ADMIN_TOKEN=dev-admin
cd backend && python app.py            # http://127.0.0.1:7860

# Frontend (new terminal) — proxies /api + /ws to the engine
cd frontend && npm ci && npm run dev   # http://localhost:5173
```

## 7. Rotating a provider key

1. Add the new key to the comma list (`GROQ_API_KEYS="old,new"`).
2. Save the secret — the Space restarts automatically.
3. The old key keeps serving until its cooldown expires, then drop it.

Keys are never displayed anywhere: the admin dashboard only shows a
fingerprint like `…ab12 (len 40)`.
