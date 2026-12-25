# VeboxAI — Verification Plan & Results

Concrete smoke tests for every hard requirement. Status reflects the automated
runs in this repository's CI (`ci.yml`).

---

## 1. Automated test suite

| Check | Command | Result |
|---|---|---|
| Backend unit tests (40) | `cd backend && pytest -q` | ✅ 40 passed |
| Backend lint | `cd backend && ruff check .` | ✅ All checks passed |
| Worker typecheck | `cd worker && npm run typecheck` | ✅ clean |
| Worker unit tests (7) | `cd worker && npm test` | ✅ 7/7 passed |
| Frontend typecheck | `cd frontend && npm run typecheck` | ✅ clean |
| Frontend production build | `cd frontend && npm run build` | ✅ built in ~3 s |

Covered behaviours (highlights):

* **Key rotation** — round-robin, cooldown on 429/quota/5xx, `Retry-After`
  honoured, exponential backoff bounded, fingerprints never leak key material
  (`tests/test_keypool.py`).
* **WebSocket/API failover** — 429 on provider 1 → silent switch to provider 2;
  model-level fallback within a provider; friendly message on total outage;
  cache short-circuits the second identical request (`tests/test_router.py`).
* **RAM bounds** — LRU eviction at cap, TTL expiry, per-user memory eviction of
  idle users, turn trimming (`tests/test_cache_memory.py`).
* **Auth** — scrypt hash round-trip, JWT tamper/expiry rejection, uniform
  login errors, input validation (`tests/test_auth.py`).
* **Agent/tools** — `TOOL:` protocol parsing, safe arithmetic (no `eval`),
  unit/time tools, TTS sentence chunking, friendly rate-limit wording
  (`tests/test_agent_tools_voice.py`).
* **Edge proxy** — CORS lock (foreign origin rejected, no `*` echo), admin path
  refusal, hop-by-hop header stripping, per-IP limiter burst + refill
  (`worker/src/lib.test.ts`).

## 2. Application boot smoke test (TestClient)

```
/health                     → 200 {"status":"ok"}
/ready                      → 200 (keys_available snapshot, zero heavy compute)
OPTIONS /api/chat           → 204 with Access-Control-Allow-Origin: https://ai.vebox.uz
OPTIONS from evil.example   → 403, no ACAO header            (CORS lock)
POST /api/auth/register     → 200 token
GET  /api/me                → 200 user
POST /api/chat (no token)   → 401                            (auth gate)
GET  /admin/telemetry       → 403 without token, 200 with it
CRUD /api/conversations     → 200 throughout
GET  /                      → 200 (Gradio console mounted, API routes win)
```

## 3. CORS lock (browser)

1. Serve the frontend from `ai.vebox.uz` (or `localhost:5173` in dev).
2. Console: `fetch('https://<space>/health', {headers:{Origin:'https://evil.example'}})`
   → response must lack `access-control-allow-origin`.
3. Repeat with `Origin: https://ai.vebox.uz` → header present and exact.

## 4. WebSocket failover

1. Set `GROQ_API_KEYS="invalid"` and valid `GEMINI_API_KEYS`.
2. Open the app, send a chat message.
3. Expected: answer arrives (Gemini), admin → Recent events shows
   `provider_error` then `failover_ok`; user sees no error.
4. Remove **all** keys → next message returns the friendly fallback line
   (no provider names, no status codes).

## 5. RAM / zombie-port checks (engine host)

```bash
curl -s <engine>/ready | python3 -m json.tool   # cache_entries ≤ 512, memory_users ≤ 500
ss -ltnp | grep 7860                            # exactly ONE listener after restarts
docker stats --no-stream                        # steady RSS after 1k messages
```

* All caches are hard-bounded in code (`TTLLRUCache.max_entries`,
  `UserMemory.max_users/max_turns`, telemetry deques) — growth cannot OOM the host.
* Restart safety: `uvicorn` binds once; a stale process holding :7860 is the
  classic `address already in use` cause — stop previous containers/processes
  before restart (CI deploys are single-replica).

## 6. PWA installability

1. `cd frontend && npm run deploy` (build + `wrangler deploy`; creates the Worker that serves the SPA and proxies the engine).
2. Chrome DevTools → Application → Manifest: no errors, icons 192/512/maskable
   resolve, `display: standalone`.
3. Service worker reaches **activated**; Lighthouse PWA checks pass
   (installable, no console errors).
4. Airplane mode → reload → shell loads from cache; API calls fail gracefully
   with a toast.

## 7. Auth & quota limits

1. Register two accounts; confirm password < 8 chars is rejected.
2. Set `USER_DAILY_MESSAGE_LIMIT=3`, send 4 messages → 4th returns a polite
   429 with `Retry-After` (no crash, no provider leakage).
3. Burst 30 messages quickly → soft limiter responds with the friendly
   "send a little slower" message instead of an abort.
4. Admin dashboard: `rate_limit_events` / `quota_rejections` counters increase.

## 8. Voice loop

1. Hold the mic → speak → release → transcript appears in the composer and
   sends; orb shows listening → thinking → speaking.
2. Reply plays as Microsoft Neural speech; full text remains in chat.
3. Kill network mid-TTS → chat text still delivered; audio degrades silently.

## 9. Worker quota preservation (admin = direct)

1. Open `/admin`, watch Network: telemetry polls hit
   `VITE_ADMIN_BACKEND_URL` **directly**, never `/api/admin`.
2. `wrangler tail` while browsing the admin page → zero worker invocations.
3. Chat traffic appears as `/api/*` + one `/ws` upgrade per session.

## 10. Quota math sanity (free tier, Dec 2026)

Per docs/RESEARCH-2026.md: Groq 10 RPM/100 RPD · Gemini ≈5 RPM/20 RPD (Flash)
or ≈15/500 (Flash-Lite) · OpenRouter 20 RPM/50–1000 RPD per key.
With N keys per provider the router multiplies daily capacity ≈ N× per provider
and keeps serving while any pool member is healthy — verify in admin:
`pools.<provider>.available` stays > 0 under a friends-cohort load test.
