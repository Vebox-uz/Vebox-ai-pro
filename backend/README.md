---
title: VeboxAI Engine
emoji: 🎙️
colorFrom: indigo
colorTo: purple
sdk: gradio
sdk_version: 5.50.0
app_file: app.py
suggested_hardware: zero-a10g
pinned: false
short_description: Voice-first assistant engine by Vebox
---

# VeboxAI Engine (Hugging Face Space)

Inference backend for **VeboxAI** (`ai.vebox.uz`), developed by
[Vebox](https://vebox.uz). The production UI is a separate Cloudflare Pages
app; this Space exposes the engine API (`/api/*`, `/ws`, `/health`, `/ready`)
plus a minimal Gradio console at `/`.

## Runtime notes (2026)

* **Hardware:** free accounts can no longer create `cpu-basic` Gradio Spaces
  (HTTP 402) — select **ZeroGPU** for free personal accounts. The app defines
  an `@spaces.GPU` probe so ZeroGPU's startup check passes while all work runs
  on CPU (`import spaces` is a no-op on other tiers).
* **Secrets** are configured as Space secrets (never in code) — see
  `docs/SETUP.md` for the full checklist.
* Multi-key pools: set `GROQ_API_KEYS="k1,k2,…"`, `GEMINI_API_KEYS="…"`, etc.

## Health probes

* `GET /health` — liveness, zero compute.
* `GET /ready`  — readiness + key availability snapshot, zero heavy compute.

Deployed automatically from `backend/` by `.github/workflows/deploy-hf.yml`.
