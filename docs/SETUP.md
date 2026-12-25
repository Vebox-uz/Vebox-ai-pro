# VeboxAI — Deployment & Secrets Checklist

Everything secret lives in GitHub Secrets / HF Space secrets / Cloudflare vars —
never in code (`.env` is git-ignored; `.env.example` lists names only).

## 0. One-time: accounts

| Service | Purpose | Create at |
|---|---|---|
| Hugging Face | Inference engine Space (Gradio SDK) | huggingface.co |
| Cloudflare | Worker (edge proxy) + Pages (frontend) | dash.cloudflare.com |
| Neon | PostgreSQL (auth, conversations, usage) | neon.com |
| Google AI Studio | Gemini API keys | aistudio.google.com |
| Groq | Chat + Whisper STT keys | console.groq.com |
| OpenRouter | Free-model keys (optional 3rd provider) | openrouter.ai |
| GitHub OAuth App | "Continue with GitHub" sign-in | github.com/settings/developers |

## 1. GitHub repository settings

**Settings → Secrets and variables → Actions**

| Secret | Value |
|---|---|
| `HF_TOKEN` | HF token with **write** scope (fine-grained, scoped to the Space) |
| `CLOUDFLARE_API_TOKEN` | Token with `Cloudflare Pages: Edit` + `Workers Scripts: Edit` |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account id |

| Variable | Value |
|---|---|
| `HF_SPACE` | `<hf-username>/vebox-ai-engine` (the Space repo id) |
| `VITE_ADMIN_BACKEND_URL` | `https://<hf-username>-vebox-ai-engine.hf.space` |
| `VITE_GITHUB_CLIENT_ID` | GitHub OAuth app client id |

**GitHub OAuth app:** set the callback URL to `https://ai.vebox.uz/login`
(and `http://localhost:5173/login` for dev).

## 2. Hugging Face Space

1. Create a Space → SDK **Gradio** → hardware **ZeroGPU** (free accounts;
   `cpu-basic` now returns HTTP 402 without a paid plan).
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

## 3. Cloudflare Worker

```bash
cd worker
npx wrangler var put BACKEND_ORIGIN https://<hf-username>-vebox-ai-engine.hf.space
npx wrangler deploy
```

Enable routes `ai.vebox.uz/api/*` and `ai.vebox.uz/ws/*` in `wrangler.toml`
once the `vebox.uz` zone is on Cloudflare. **Do not route `/admin/*`.**

## 4. Cloudflare Pages (frontend)

```bash
cd frontend
npm ci && npm run build
npx wrangler pages deploy dist --project-name=vebox-ai
```

Bind the project to the custom domain `ai.vebox.uz`. All API traffic uses
**relative URLs** (`/api/*`, `/ws`) — the Worker routes above carry it.

## 5. Neon database

Run `db/schema.sql` in the Neon SQL editor (or `psql "$DATABASE_URL" -f db/schema.sql`).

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
