import { useCallback, useEffect, useState } from "react";
import { adminFetch, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import { CachePie, ErrorsChart, TokensChart, ToolsChart } from "../admin/Charts";
import { LogoLockup } from "../components/Logo";
import Footer from "../components/Footer";

interface PoolKey {
  fingerprint: string;
  score: number;
  successes: number;
  failures: number;
  cooldown_remaining: number;
  last_error: string | null;
}

interface Telemetry {
  uptime_seconds: number;
  requests_total: number;
  chat_requests: number;
  stt_requests: number;
  tts_requests: number;
  ws_connections: number;
  providers: Record<
    string,
    { requests: number; failovers: number; errors: number; tokens_in: number; tokens_out: number }
  >;
  errors_by_status: Record<string, number>;
  tools: Record<string, { calls: number; errors: number; avg_ms: number }>;
  cache: { hit?: number; miss?: number; hit_ratio: number };
  rate_limit_events: number;
  quota_rejections: number;
  latency_ms: { samples: number; p50: number; p95: number };
  pools: Record<string, { name: string; total: number; available: number; keys: PoolKey[] }>;
  recent_events: { ts: number; kind: string; detail: string }[];
}

const TOKEN_KEY = "vebox.admin.token";

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="stat-card">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {hint && <div className="hint">{hint}</div>}
    </div>
  );
}

export default function AdminPage() {
  const { user, signOut } = useAuth();
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) ?? "");
  const [draft, setDraft] = useState("");
  const [data, setData] = useState<Telemetry | null>(null);
  const [error, setError] = useState("");
  const [lastFetch, setLastFetch] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const snap = await adminFetch<Telemetry>("/admin/telemetry", token);
      setData(snap);
      setError("");
      setLastFetch(Date.now());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load telemetry.");
    }
  }, [token]);

  // Poll every 10 s. The admin console is same-origin by default: the Worker
  // (prod) / Vite (dev) forwards /admin/* to the engine, so nothing needs to be
  // configured at build time. Set VITE_ADMIN_BACKEND_URL to hit the engine
  // origin directly instead and skip the edge entirely.
  useEffect(() => {
    if (!token || !user || user.role !== "admin") return;
    void load();
    const id = window.setInterval(() => void load(), 10_000);
    return () => window.clearInterval(id);
  }, [token, user, load]);

  if (!user || user.role !== "admin") {
    return (
      <div className="admin-gate">
        <LogoLockup />
        <h2 style={{ margin: "14px 0 6px" }}>Admins only</h2>
        <p style={{ color: "var(--text-dim)", fontSize: "0.9rem" }}>
          Sign in with an administrator account to view system telemetry.
        </p>
        <a className="btn primary" href="/login">
          Sign in
        </a>
      </div>
    );
  }

  if (!token) {
    return (
      <div className="admin-gate">
        <LogoLockup />
        <h2 style={{ margin: "14px 0 6px" }}>Admin token</h2>
        <p style={{ color: "var(--text-dim)", fontSize: "0.9rem", marginBottom: 14 }}>
          Enter the engine's <code>ADMIN_TOKEN</code> (kept in this tab only).
        </p>
        <div className="field">
          <input
            type="password"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="ADMIN_TOKEN"
            autoFocus
          />
        </div>
        <button
          className="btn primary block"
          onClick={() => {
            sessionStorage.setItem(TOKEN_KEY, draft.trim());
            setToken(draft.trim());
          }}
          disabled={!draft.trim()}
        >
          Unlock dashboard
        </button>
        <p className="auth-switch">
          <a href="/">← Back to chat</a>
        </p>
      </div>
    );
  }

  const providers = data ? Object.entries(data.providers) : [];
  const toolRows = data
    ? Object.entries(data.tools).map(([name, v]) => ({ name, ...v }))
    : [];
  const errorRows = data
    ? Object.entries(data.errors_by_status).map(([status, count]) => ({ status, count }))
    : [];
  const cacheHits = data?.cache.hit ?? 0;
  const cacheMisses = data?.cache.miss ?? 0;
  const tokenTotal = providers.reduce((sum, [, v]) => sum + v.tokens_in + v.tokens_out, 0);

  return (
    <div className="main-column">
      <header className="topbar">
        <a href="/" className="icon-btn" aria-label="Back to chat">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M19 12H5M11 18l-6-6 6-6" />
          </svg>
        </a>
        <span className="topbar-title">
          <LogoLockup size={22} />
        </span>
        <span className="topbar-sub">admin telemetry</span>
        <span className="spacer" />
        <button className="btn ghost" style={{ padding: "6px 12px", fontSize: "0.8rem" }} onClick={load}>
          Refresh
        </button>
        <button
          className="btn ghost"
          style={{ padding: "6px 12px", fontSize: "0.8rem" }}
          onClick={() => {
            sessionStorage.removeItem(TOKEN_KEY);
            signOut();
          }}
        >
          Sign out
        </button>
      </header>

      <div className="page-scroll">
        <div className="admin-page">
          <h1>System telemetry</h1>
          <p className="admin-sub">
            Served directly by the engine — this page never touches the edge proxy.
            {lastFetch ? ` Updated ${new Date(lastFetch).toLocaleTimeString()}.` : ""}
          </p>

          {error && <div className="form-error">{error}</div>}

          {!data ? (
            <div style={{ display: "grid", placeItems: "center", height: 240 }}>
              <span className="spinner" />
            </div>
          ) : (
            <>
              <div className="stat-grid">
                <Stat label="Requests" value={data.requests_total} hint={`${data.chat_requests} chat turns`} />
                <Stat
                  label="Voice"
                  value={data.stt_requests + data.tts_requests}
                  hint={`${data.stt_requests} STT · ${data.tts_requests} TTS`}
                />
                <Stat
                  label="Cache hit ratio"
                  value={`${Math.round(data.cache.hit_ratio * 100)}%`}
                  hint={`${cacheHits} hits / ${cacheHits + cacheMisses} lookups`}
                />
                <Stat label="Latency p50" value={`${data.latency_ms.p50} ms`} hint={`p95 ${data.latency_ms.p95} ms`} />
                <Stat
                  label="Tokens (total)"
                  value={tokenTotal.toLocaleString()}
                  hint={`${data.ws_connections} live sockets`}
                />
                <Stat
                  label="Soft limits"
                  value={data.rate_limit_events}
                  hint={`${data.quota_rejections} daily-quota notices`}
                />
              </div>

              <div className="chart-grid">
                <div className="chart-card">
                  <h3>Tokens per provider</h3>
                  <TokensChart
                    data={providers.map(([provider, v]) => ({
                      provider,
                      tokens_in: v.tokens_in,
                      tokens_out: v.tokens_out,
                    }))}
                  />
                </div>

                <div className="chart-card">
                  <h3>Tool calls</h3>
                  <ToolsChart data={toolRows} />
                </div>

                <div className="chart-card">
                  <h3>Cache hit ratio</h3>
                  <CachePie hits={cacheHits} misses={cacheMisses} />
                </div>

                <div className="chart-card">
                  <h3>Errors by status</h3>
                  <ErrorsChart data={errorRows} />
                </div>

                <div className="chart-card" style={{ gridColumn: "span 2" }}>
                  <h3>Key pool health</h3>
                  <div style={{ overflowX: "auto" }}>
                    <table className="pool-table">
                      <thead>
                        <tr>
                          <th>Provider</th>
                          <th>Keys</th>
                          <th>Available</th>
                          <th>Key</th>
                          <th>Score</th>
                          <th>OK</th>
                          <th>Fail</th>
                          <th>Cooldown</th>
                          <th>Last error</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.values(data.pools).map((pool) =>
                          pool.keys.length === 0 ? (
                            <tr key={pool.name}>
                              <td>{pool.name}</td>
                              <td colSpan={8} style={{ color: "var(--text-faint)" }}>
                                no keys configured
                              </td>
                            </tr>
                          ) : (
                            pool.keys.map((k) => (
                              <tr key={`${pool.name}-${k.fingerprint}`}>
                                <td>{pool.name}</td>
                                <td>{pool.total}</td>
                                <td>
                                  <span className={`badge ${pool.available > 0 ? "ok" : "err"}`}>
                                    {pool.available}
                                  </span>
                                </td>
                                <td style={{ fontFamily: "var(--font-mono)" }}>{k.fingerprint}</td>
                                <td>{k.score.toFixed(2)}</td>
                                <td>{k.successes}</td>
                                <td>{k.failures}</td>
                                <td>
                                  {k.cooldown_remaining > 0 ? (
                                    <span className="badge warn">{k.cooldown_remaining}s</span>
                                  ) : (
                                    <span className="badge ok">ready</span>
                                  )}
                                </td>
                                <td style={{ maxWidth: 240, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                  {k.last_error ?? "—"}
                                </td>
                              </tr>
                            ))
                          ),
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="chart-card" style={{ gridColumn: "span 2" }}>
                  <h3>Recent events</h3>
                  <div style={{ maxHeight: 200, overflowY: "auto", fontSize: "0.8rem" }}>
                    {data.recent_events.length === 0 ? (
                      <span style={{ color: "var(--text-faint)" }}>No notable events.</span>
                    ) : (
                      [...data.recent_events].reverse().map((ev, i) => (
                        <div key={i} style={{ padding: "5px 0", borderBottom: "1px solid var(--border-soft)" }}>
                          <strong style={{ color: "var(--accent-strong)" }}>{ev.kind}</strong>{" "}
                          <span style={{ color: "var(--text-dim)" }}>{ev.detail}</span>{" "}
                          <small style={{ color: "var(--text-faint)" }}>
                            {new Date(ev.ts * 1000).toLocaleTimeString()}
                          </small>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
        <Footer />
      </div>
    </div>
  );
}
