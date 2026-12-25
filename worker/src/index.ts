/**
 * VeboxAI edge proxy — a deliberately THIN Cloudflare Worker.
 *
 * Responsibilities (docs/ARCHITECTURE.md):
 *  1. CORS lock to https://ai.vebox.uz (plus explicitly configured origins).
 *  2. Reverse-proxy /api/* and /ws/* to the inference engine, forwarding the
 *     Authorization header and streaming bodies (SSE + WebSocket) untouched.
 *  3. Soft per-isolate rate limiting with a friendly Retry-After.
 *  4. REFUSE /admin/* — admin telemetry is served directly by the engine so
 *     dashboard polling never consumes Worker request quota (100k/day Free).
 *
 * Free-plan budget notes: WebSocket upgrades cost one request; routed messages
 * are free. Static assets are free and unlimited. CPU stays trivial because
 * this Worker only routes — never parses payloads.
 */

import {
  RateLimiter,
  corsHeaders,
  errorBody,
  filterHeaders,
  isAdminPath,
  isOriginAllowed,
  parseOrigins,
} from "./lib";

export interface Env {
  /** Engine origin, e.g. https://ahmadjon09-vebox-ai-demo.hf.space (no trailing slash). */
  BACKEND_ORIGIN: string;
  /** Comma-separated allowlist; defaults to ai.vebox.uz + vebox.uz. */
  ALLOWED_ORIGINS?: string;
  /** Soft API budget per IP per minute (default 60). */
  RATE_LIMIT_PER_MIN?: string;
}

const DEFAULT_ORIGINS = ["https://ai.vebox.uz", "https://vebox.uz"];

let limiterInstance: RateLimiter | null = null;
let limiterCapacity = -1;

function configuredLimiter(env: Env): RateLimiter {
  const perMin = Number(env.RATE_LIMIT_PER_MIN ?? "60") || 60;
  // capacity = one minute of burst; refill = perMin tokens per minute.
  if (limiterInstance === null || limiterCapacity !== perMin) {
    limiterInstance = new RateLimiter(perMin, perMin / 60_000);
    limiterCapacity = perMin;
  }
  return limiterInstance;
}

function withCors(response: Response, origin: string | null): Response {
  const headers = new Headers(response.headers);
  for (const [k, v] of Object.entries(corsHeaders(origin))) headers.set(k, v);
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

function json(status: number, body: string, extra?: Record<string, string>): Response {
  return new Response(body, {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...extra },
  });
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin");
    const allowed = parseOrigins(env.ALLOWED_ORIGINS, DEFAULT_ORIGINS);

    // ------------------------------------------------------------------
    // 0. Local health probe (never leaves the edge).
    // ------------------------------------------------------------------
    if (url.pathname === "/worker-health") {
      return json(200, JSON.stringify({ status: "ok", service: "veboxai-proxy" }));
    }

    // ------------------------------------------------------------------
    // 1. CORS preflight — answered here so preflights never reach the
    //    backend (saves Worker-to-origin round trips).
    // ------------------------------------------------------------------
    if (request.method === "OPTIONS") {
      if (!isOriginAllowed(origin, allowed)) {
        return new Response(null, { status: 403 });
      }
      return new Response(null, { status: 204, headers: corsHeaders(origin) });
    }

    // Non-preflight from a disallowed browser origin: refuse outright.
    if (origin && !isOriginAllowed(origin, allowed)) {
      return json(403, errorBody("This origin is not allowed to use the VeboxAI API."));
    }

    // ------------------------------------------------------------------
    // 2. Admin traffic is blocked here on purpose — it must go direct.
    // ------------------------------------------------------------------
    if (isAdminPath(url.pathname) || url.pathname.startsWith("/api/admin")) {
      return json(
        404,
        errorBody("Admin endpoints are not proxied; connect to the engine origin directly."),
      );
    }

    // ------------------------------------------------------------------
    // 3. Only /api/* and /ws/* are proxied; everything else (static Pages
    //    assets, marketing routes) is handled by Cloudflare Pages itself.
    // ------------------------------------------------------------------
    const proxiable =
      url.pathname.startsWith("/api/") || url.pathname === "/ws" || url.pathname.startsWith("/ws/");
    if (!proxiable) {
      return json(404, errorBody("Not found."));
    }

    // ------------------------------------------------------------------
    // 4. Soft rate limit (friendly, per-IP, per-isolate best effort).
    // ------------------------------------------------------------------
    const ip = request.headers.get("CF-Connecting-IP") ?? "unknown";
    const rl = configuredLimiter(env);
    const verdict = rl.take(ip, Date.now());
    if (!verdict.allowed) {
      return withCors(
        json(
          429,
          errorBody(
            "You're sending requests a little faster than the assistant can keep up. Please pause briefly and try again.",
            verdict.retryAfter,
          ),
          { "Retry-After": String(verdict.retryAfter) },
        ),
        origin,
      );
    }

    // ------------------------------------------------------------------
    // 5. Forward to the engine. Bodies stream through untouched — SSE and
    //    WebSocket frames are never buffered (CPU stays ~0 ms on Free).
    // ------------------------------------------------------------------
    if (!env.BACKEND_ORIGIN) {
      return json(500, errorBody("Proxy is not configured."));
    }
    const target = `${env.BACKEND_ORIGIN.replace(/\/$/, "")}${url.pathname}${url.search}`;
    const forwarded = new Request(target, {
      method: request.method,
      headers: filterHeaders(request.headers),
      body: request.body,
      redirect: "manual",
      // @ts-expect-error duplex is required by undici/workerd for streaming bodies
      duplex: "half",
    });

    let upstream: Response;
    try {
      upstream = await fetch(forwarded);
    } catch {
      return withCors(json(502, errorBody("The assistant is waking up — please retry shortly.")), origin);
    }

    // WebSocket upgrade: bridge client <-> engine, passing frames both ways.
    if (upstream.status === 101 && upstream.webSocket) {
      return bridgeWebSocket(request, upstream, origin, allowed);
    }

    return withCors(upstream, origin);
  },
} satisfies ExportedHandler<Env>;

// ----------------------------------------------------------------------
// WebSocket bridging (chat streaming + voice loop ride this free path:
// the Upgrade costs one Worker request; subsequent messages cost nothing).
// ----------------------------------------------------------------------
function bridgeWebSocket(
  clientRequest: Request,
  upstream: Response,
  origin: string | null,
  allowed: Set<string>,
): Response {
  // Validate the WS origin against the CORS lock too.
  const wsOrigin = clientRequest.headers.get("Origin");
  if (wsOrigin && !isOriginAllowed(wsOrigin, allowed)) {
    return json(403, errorBody("This origin is not allowed to use the VeboxAI API."));
  }

  const engineSocket = upstream.webSocket;
  if (!engineSocket) {
    return json(502, errorBody("Realtime channel unavailable — please retry shortly."));
  }
  engineSocket.accept();

  const pair = new WebSocketPair();
  const clientSocket = pair[0];
  const serverSide = pair[1];
  serverSide.accept();

  const pipe = (from: WebSocket, to: WebSocket) => {
    from.addEventListener("message", (event: MessageEvent) => {
      try {
        to.send(event.data as string | ArrayBuffer);
      } catch {
        /* peer closed — close handled below */
      }
    });
    from.addEventListener("close", () => {
      try {
        to.close();
      } catch {
        /* already closed */
      }
    });
    from.addEventListener("error", () => {
      try {
        to.close(1011, "upstream error");
      } catch {
        /* already closed */
      }
    });
  };

  pipe(serverSide, engineSocket);
  pipe(engineSocket, serverSide);

  const headers = corsHeaders(origin);
  return new Response(null, {
    status: 101,
    webSocket: clientSocket,
    headers,
  });
}
