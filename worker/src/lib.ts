/**
 * Pure helpers for the VeboxAI edge proxy — no Cloudflare globals here so the
 * logic is unit-testable with plain `node --test`.
 */

/** Hop-by-hop headers that must never be forwarded through a proxy. */
export const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailers",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
]);

export function parseOrigins(raw: string | undefined, fallback: string[]): Set<string> {
  const list = (raw ?? "")
    .split(",")
    .map((s) => s.trim().replace(/\/$/, ""))
    .filter(Boolean);
  return new Set(list.length > 0 ? list : fallback);
}

export function isOriginAllowed(origin: string | null, allowed: Set<string>): boolean {
  if (!origin) return false; // non-browser clients are gated by auth, not CORS
  return allowed.has(origin.replace(/\/$/, ""));
}

/**
 * CORS headers for an allowed origin. The lock is strict: exactly one origin
 * value is echoed back, never a reflected "*" wildcard.
 */
export function corsHeaders(origin: string | null): Record<string, string> {
  const headers: Record<string, string> = {
    "Access-Control-Allow-Origin": origin ?? "",
    "Access-Control-Allow-Credentials": "true",
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Authorization, Content-Type, X-Admin-Token",
    "Access-Control-Expose-Headers": "Retry-After",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
  return headers;
}

/**
 * Admin traffic must NEVER ride the Worker (see docs/ARCHITECTURE.md §2):
 * telemetry polling would burn the 100k/day request budget. The admin page
 * talks to the engine origin directly.
 */
export function isAdminPath(pathname: string): boolean {
  return pathname === "/admin" || pathname.startsWith("/admin/");
}

/** Strip hop-by-hop headers before forwarding. */
export function filterHeaders(headers: Headers): Headers {
  const out = new Headers();
  headers.forEach((value, key) => {
    if (!HOP_BY_HOP.has(key.toLowerCase())) out.set(key, value);
  });
  return out;
}

// ----------------------------------------------------------------------
// Soft per-isolate rate limiting (token bucket)
// ----------------------------------------------------------------------
export interface Bucket {
  tokens: number;
  updatedAt: number;
}

export class RateLimiter {
  private buckets = new Map<string, Bucket>();

  constructor(
    private readonly capacity: number,
    private readonly refillPerMs: number,
    private readonly maxEntries = 10_000,
  ) {}

  /** Consume one token; returns seconds until the next token (0 = allowed). */
  take(key: string, now: number, cost = 1): { allowed: boolean; retryAfter: number } {
    let bucket = this.buckets.get(key);
    if (!bucket) {
      bucket = { tokens: this.capacity, updatedAt: now };
      if (this.buckets.size >= this.maxEntries) this.evict(now);
      this.buckets.set(key, bucket);
    } else {
      const elapsed = now - bucket.updatedAt;
      bucket.tokens = Math.min(this.capacity, bucket.tokens + elapsed * this.refillPerMs);
      bucket.updatedAt = now;
    }
    if (bucket.tokens >= cost) {
      bucket.tokens -= cost;
      return { allowed: true, retryAfter: 0 };
    }
    const deficit = cost - bucket.tokens;
    return { allowed: false, retryAfter: Math.max(1, Math.ceil(deficit / this.refillPerMs / 1000)) };
  }

  private evict(now: number): void {
    // Drop ~half of the least-recently-touched buckets.
    const entries = [...this.buckets.entries()].sort((a, b) => a[1].updatedAt - b[1].updatedAt);
    for (let i = 0; i < entries.length / 2; i++) this.buckets.delete(entries[i][0]);
  }

  get size(): number {
    return this.buckets.size;
  }
}

/** Friendly JSON body used for every Worker-generated error. */
export function errorBody(message: string, retryAfter?: number): string {
  return JSON.stringify({
    error: message,
    ...(retryAfter ? { retry_after_seconds: retryAfter } : {}),
  });
}
