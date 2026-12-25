# VeboxAI Edge Proxy (Cloudflare Worker) — legacy standalone

> **Recommended path:** the unified deployment in `frontend/` — one
> `wrangler deploy` (`cd frontend && npm install && npm run deploy`) creates a
> single Worker that serves the SPA **and** proxies the engine. No dashboard
> setup, no GitHub Actions. See `frontend/wrangler.toml` and `docs/SETUP.md` §3+4.
>
> This folder keeps a separate, API-only Worker (typechecked + unit-tested in
> CI). Deploy it manually only if you want the proxy decoupled from the client.

A deliberately **thin** reverse proxy in front of the VeboxAI inference engine.

## What it does

| Responsibility | Detail |
|---|---|
| CORS lock | Only `https://ai.vebox.uz` (+ `ALLOWED_ORIGINS` var) may call the API |
| API proxy | `/api/*` → engine, `Authorization` header forwarded, SSE streamed |
| Realtime | `/ws/*` → engine WebSocket, frames piped both ways (Upgrade = 1 request, messages free on the Free plan) |
| Soft rate limit | Per-IP token bucket with a friendly `Retry-After` (no hard aborts) |
| **Admin refusal** | `/admin/*` returns 404 here — the dashboard talks to the engine directly, preserving the 100k requests/day Worker budget |

## What it never does

- Parse, transform, or buffer payloads (CPU stays ~0 ms against the 10 ms/invocation Free limit).
- Serve admin/analytics traffic.
- Hold secrets — configuration is `BACKEND_ORIGIN`, `ALLOWED_ORIGINS`, `RATE_LIMIT_PER_MIN`.

## Commands

```bash
npm install
npm run typecheck   # tsc --noEmit
npm test            # unit tests for the pure proxy helpers
npm run dev         # wrangler dev (local)
npm run deploy      # wrangler deploy (run `npx wrangler login` once; manual, no CI)
```

## Environment variables

| Name | Required | Example |
|---|---|---|
| `BACKEND_ORIGIN` | yes | `https://ahmadjon09-vebox-ai-demo.hf.space` (already set in `wrangler.toml`) |
| `ALLOWED_ORIGINS` | no | `https://ai.vebox.uz,https://vebox.uz` |
| `RATE_LIMIT_PER_MIN` | no | `60` |

Set them in `wrangler.toml` `[vars]` or with `wrangler var put NAME value`.

See `docs/ARCHITECTURE.md` for the system diagram and `docs/SETUP.md` for the
full secrets checklist.
