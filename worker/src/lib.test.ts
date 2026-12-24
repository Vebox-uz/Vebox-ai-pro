/**
 * Unit tests for the pure proxy helpers — run with `npm test`
 * (tsc + `node --test`), no Cloudflare runtime required.
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  RateLimiter,
  corsHeaders,
  filterHeaders,
  isAdminPath,
  isOriginAllowed,
  parseOrigins,
} from "./lib.js";

test("parseOrigins trims, strips trailing slashes, falls back to defaults", () => {
  const parsed = parseOrigins(" https://ai.vebox.uz/ , https://vebox.uz ", ["https://fallback"]);
  assert.deepEqual([...parsed].sort(), ["https://ai.vebox.uz", "https://vebox.uz"]);
  const fallback = parseOrigins(undefined, ["https://fallback"]);
  assert.ok(fallback.has("https://fallback"));
});

test("CORS lock rejects foreign origins", () => {
  const allowed = parseOrigins("https://ai.vebox.uz", ["https://ai.vebox.uz"]);
  assert.ok(isOriginAllowed("https://ai.vebox.uz", allowed));
  assert.ok(!isOriginAllowed("https://evil.example", allowed));
  assert.ok(!isOriginAllowed(null, allowed));
});

test("corsHeaders echo exactly one origin, never wildcard", () => {
  const headers = corsHeaders("https://ai.vebox.uz");
  assert.equal(headers["Access-Control-Allow-Origin"], "https://ai.vebox.uz");
  assert.ok(!JSON.stringify(headers).includes("*"));
});

test("admin paths are detected in every shape", () => {
  assert.ok(isAdminPath("/admin"));
  assert.ok(isAdminPath("/admin/telemetry"));
  assert.ok(!isAdminPath("/api/chat"));
  assert.ok(!isAdminPath("/administrator"));
});

test("filterHeaders drops hop-by-hop headers, keeps authorization", () => {
  const input = new Headers({
    Authorization: "Bearer token",
    Connection: "keep-alive",
    Host: "ai.vebox.uz",
    "Content-Type": "application/json",
  });
  const out = filterHeaders(input);
  assert.equal(out.get("Authorization"), "Bearer token");
  assert.equal(out.get("Content-Type"), "application/json");
  assert.equal(out.get("Connection"), null);
  assert.equal(out.get("Host"), null);
});

test("rate limiter allows a burst then blocks with Retry-After", () => {
  const rl = new RateLimiter(3, 0); // no refill
  const now = 1_000;
  assert.ok(rl.take("ip", now).allowed);
  assert.ok(rl.take("ip", now).allowed);
  assert.ok(rl.take("ip", now).allowed);
  const blocked = rl.take("ip", now);
  assert.ok(!blocked.allowed);
  assert.ok(blocked.retryAfter >= 1);
});

test("rate limiter refills over time and isolates keys", () => {
  const rl = new RateLimiter(1, 1 / 1_000); // 1 token per second
  assert.ok(rl.take("a", 0).allowed);
  assert.ok(!rl.take("a", 500).allowed);
  assert.ok(rl.take("b", 500).allowed); // other key unaffected
  assert.ok(rl.take("a", 1_600).allowed); // refilled after ~1s
});
