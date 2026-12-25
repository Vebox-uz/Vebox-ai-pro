/**
 * VeboxAI edge proxy — a single Cloudflare Worker that BOTH serves the built
 * React SPA (via Workers Assets, ./dist) AND reverse-proxies the API/WebSocket
 * traffic to the inference engine (the Hugging Face Space).
 *
 * Deployed with one command from this folder (`npm run deploy` -> build +
 * `wrangler deploy`). `wrangler deploy` auto-creates the Worker and wires up
 * the asset serving, so no manual dashboard setup is needed. Log in once with
 * `wrangler login`; the account is auto-detected (no account_id required).
 *
 * Why a Worker (not a Pages Function): the app uses /ws WebSocket streaming for
 * real-time voice, which Workers proxy natively. The same Worker also serves
 * the static client, so this is the "worker + page in one" deployment.
 *
 * The engine's CORS middleware only allows its configured origins, so we strip
 * the browser Origin/Host headers before forwarding (server-to-server call) and
 * re-add CORS headers on the way back. Admin telemetry (/admin/*) is proxied
 * too, so the admin dashboard works same-origin without extra configuration.
 */

const PROXY_PREFIXES = ["/api", "/ws", "/admin", "/health", "/ready"];

// Soft per-IP rate limit (token bucket, per isolate) — honours the
// RATE_LIMIT_PER_MIN var so one script can't burn the whole daily budget.
const buckets = new Map();

function rateLimited(ip, perMinute) {
  const now = Date.now();
  const windowMs = 60_000;
  let b = buckets.get(ip);
  if (!b || now - b.start > windowMs) {
    b = { start: now, count: 0 };
    buckets.set(ip, b);
    // Opportunistic cleanup so the map can't grow unbounded.
    if (buckets.size > 5000) {
      for (const [k, v] of buckets) {
        if (now - v.start > windowMs) buckets.delete(k);
      }
    }
  }
  b.count += 1;
  return b.count > perMinute;
}

function parseOrigins(raw) {
  return (raw || "https://ai.vebox.uz,https://vebox.uz")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function corsHeaders(origin, allowed) {
  if (!allowed) return {};
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Credentials": "true",
    "Access-Control-Allow-Headers": "Authorization, Content-Type, X-Admin-Token",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS, DELETE",
  };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const allowed = parseOrigins(env.ALLOWED_ORIGINS);
    const origin = request.headers.get("Origin");
    // Same-origin requests (the SPA served by this very Worker — whether on
    // *.workers.dev, a pages.dev preview or a custom domain) are ALWAYS
    // allowed. This keeps the "deploy with zero configuration" promise: the
    // ALLOWED_ORIGINS allowlist only governs *cross-origin* callers.
    const isSameOrigin = !!origin && origin === url.origin;
    const isAllowed = isSameOrigin || (!!origin && allowed.includes(origin));

    const isProxyPath = PROXY_PREFIXES.some(
      (p) => url.pathname === p || url.pathname.startsWith(p + "/"),
    );

    if (isProxyPath) {
      if (origin && !isAllowed) {
        return new Response("Forbidden by CORS policy", { status: 403 });
      }

      // Friendly per-IP soft limit on API traffic (health probes excluded).
      const perMinute = parseInt(env.RATE_LIMIT_PER_MIN || "60", 10);
      const ip = request.headers.get("CF-Connecting-IP") || "unknown";
      if (
        url.pathname !== "/health" &&
        url.pathname !== "/ready" &&
        rateLimited(ip, perMinute)
      ) {
        return new Response(
          JSON.stringify({
            detail:
              "You're sending requests very quickly — a lot of people are chatting right now. Please wait a few seconds.",
          }),
          {
            status: 429,
            headers: {
              "Content-Type": "application/json",
              "Retry-After": "10",
              ...corsHeaders(origin, isAllowed),
            },
          },
        );
      }
      // Answer CORS preflight directly so the browser gets the headers.
      if (request.method === "OPTIONS") {
        return new Response(null, { status: 204, headers: corsHeaders(origin, isAllowed) });
      }

      // Reverse-proxy to the engine. For HTTP calls we strip browser-only
      // headers so the engine treats this as a trusted server-to-server request
      // (no CORS block). WebSocket upgrades must pass their handshake headers
      // through untouched, so we keep Origin for them (the engine's /ws does
      // its own origin check).
      const target = new URL(url.pathname + url.search, env.BACKEND_ORIGIN);
      const isUpgrade = (request.headers.get("Upgrade") || "").toLowerCase() === "websocket";
      const fwd = new Headers(request.headers);
      fwd.delete("host");
      // Location hints for the model (date/place context). Always overwritten or
      // removed here, so a client cannot spoof them through its own headers.
      const cf = request.cf || {};
      for (const [name, value] of [
        ["X-Client-Country", cf.country],
        ["X-Client-City", cf.city],
        ["X-Client-Timezone", cf.timezone],
      ]) {
        if (value) fwd.set(name, encodeURIComponent(String(value)));
        else fwd.delete(name);
      }
      if (!isUpgrade) {
        fwd.delete("origin");
        fwd.delete("referer");
        fwd.delete("cookie");
      }

      const init = { method: request.method, headers: fwd, redirect: "follow" };
      const hasBody = request.method !== "GET" && request.method !== "HEAD";
      if (hasBody && !isUpgrade) {
        init.body = request.body;
        init.duplex = "half"; // stream the request body (Workers requirement)
      }

      const upstream = await fetch(target.toString(), init);
      // WebSocket upgrade: hand the engine's socket straight back to the client.
      if (isUpgrade && upstream.webSocket) {
        return new Response(null, { status: 101, webSocket: upstream.webSocket });
      }
      const headers = new Headers(upstream.headers);
      for (const [k, v] of Object.entries(corsHeaders(origin, isAllowed))) {
        headers.set(k, v);
      }
      return new Response(upstream.body, {
        status: upstream.status,
        statusText: upstream.statusText,
        headers,
      });
    }

    // Not an API path: serve the SPA (static assets + SPA fallback to index.html).
    return env.ASSETS.fetch(request);
  },
};
