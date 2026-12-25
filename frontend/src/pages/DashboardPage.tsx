import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useAuth } from "../lib/auth";
import { ApiError, listConversations, myUsage, type Conversation, type UsageInfo } from "../lib/api";
import UserAvatar from "../components/UserAvatar";
import { LogoLockup } from "../components/Logo";

/**
 * Personal account dashboard — every account gets its own multi-widget
 * overview: today's allowance, totals, ratings given, a 7-day activity chart
 * and recent conversations. Distinct from the admin console.
 */

function StatCard({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="stat-card">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {hint && <div className="hint">{hint}</div>}
    </div>
  );
}

function LimitRing({ used, limit }: { used: number; limit: number }) {
  const pct = limit > 0 ? Math.min(1, used / limit) : 0;
  const r = 46;
  const c = 2 * Math.PI * r;
  const danger = pct >= 1;
  const warn = !danger && pct >= 0.75;
  return (
    <div className="limit-ring-wrap">
      <svg width="120" height="120" viewBox="0 0 120 120" role="img" aria-label={`${used} of ${limit} used today`}>
        <circle cx="60" cy="60" r={r} fill="none" stroke="var(--border)" strokeWidth="10" />
        <circle
          cx="60"
          cy="60"
          r={r}
          fill="none"
          stroke={danger ? "var(--danger)" : warn ? "var(--warn)" : "var(--accent)"}
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - pct)}
          transform="rotate(-90 60 60)"
          style={{ transition: "stroke-dashoffset 0.5s ease" }}
        />
        <text x="60" y="55" textAnchor="middle" className="limit-ring-num">
          {Math.max(0, limit - used)}
        </text>
        <text x="60" y="74" textAnchor="middle" className="limit-ring-sub">
          left today
        </text>
      </svg>
    </div>
  );
}

export default function DashboardPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [usage, setUsage] = useState<UsageInfo | null>(null);
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [u, c] = await Promise.all([myUsage(), listConversations()]);
      setUsage(u);
      setConvs(c.slice(0, 6));
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't load your dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!user) {
      navigate("/login", { replace: true });
      return;
    }
    void load();
  }, [user, navigate, load]);

  if (!user) return null;

  const chartData =
    usage?.activity.map((d) => ({
      ...d,
      day: new Date(d.date + "T00:00:00").toLocaleDateString(undefined, { weekday: "short" }),
    })) ?? [];

  const memberSince = usage?.member_since
    ? new Date(usage.member_since * 1000).toLocaleDateString(undefined, {
        year: "numeric",
        month: "long",
        day: "numeric",
      })
    : null;

  return (
    <div className="settings-page">
      <header className="settings-topbar">
        <button className="icon-btn" onClick={() => navigate("/")} aria-label="Back to chat" title="Back to chat">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M19 12H5m7-7-7 7 7 7" />
          </svg>
        </button>
        <LogoLockup size={24} />
        <span className="spacer" />
        <button className="icon-btn avatar-btn" onClick={() => navigate("/settings")} title="Account settings" aria-label="Account settings">
          <UserAvatar user={user} size={28} />
        </button>
      </header>

      <div className="admin-page dash-page">
        <div className="dash-head">
          <UserAvatar user={user} size={54} />
          <div>
            <h1>{user.name}'s dashboard</h1>
            <p className="admin-sub">
              Your usage, limits and activity at a glance{memberSince ? ` · member since ${memberSince}` : ""}.
            </p>
          </div>
          <span className="spacer" />
          <button className="btn" onClick={() => void load()} disabled={loading}>
            {loading ? <span className="spinner" /> : "Refresh"}
          </button>
        </div>

        {error && <div className="settings-notice err">{error}</div>}

        {usage && (
          <>
            <div className="dash-grid">
              <div className="stat-card limit-card">
                <div className="label">Daily allowance</div>
                <LimitRing used={usage.used_today} limit={usage.daily_limit} />
                <div className="hint">
                  {usage.used_today} of {usage.daily_limit} requests used today — resets at midnight.
                </div>
              </div>
              <div className="dash-stats">
                <StatCard label="Conversations" value={usage.conversations} hint="Chats in your history" />
                <StatCard label="Messages" value={usage.messages_total} hint="Everything you've exchanged" />
                <StatCard
                  label="Ratings given"
                  value={usage.feedback_up + usage.feedback_down}
                  hint={`${usage.feedback_up} liked · ${usage.feedback_down} disliked`}
                />
                <StatCard
                  label="Daily limit"
                  value={usage.daily_limit}
                  hint="Messages per day on this demo"
                />
              </div>
            </div>

            <div className="chart-card dash-chart">
              <h3>Your requests — last 7 days</h3>
              <div style={{ width: "100%", height: 220 }}>
                <ResponsiveContainer>
                  <BarChart data={chartData} margin={{ top: 4, right: 8, left: -18, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border-soft)" vertical={false} />
                    <XAxis dataKey="day" tick={{ fontSize: 12, fill: "var(--text-faint)" }} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "var(--text-faint)" }} axisLine={false} tickLine={false} />
                    <Tooltip
                      cursor={{ fill: "var(--bg-hover)" }}
                      contentStyle={{
                        background: "var(--bg-elevated)",
                        border: "1px solid var(--border)",
                        borderRadius: 8,
                        fontSize: 12,
                        color: "var(--text)",
                      }}
                      formatter={(v: number) => [`${v} requests`, ""]}
                    />
                    <Bar dataKey="count" fill="var(--accent)" radius={[5, 5, 0, 0]} maxBarSize={38} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="chart-card">
              <h3>Recent conversations</h3>
              {convs.length === 0 ? (
                <p className="settings-meta">No conversations yet — start one from the chat.</p>
              ) : (
                <div className="dash-convs">
                  {convs.map((c) => (
                    <button key={c.id} className="dash-conv" onClick={() => navigate("/")}>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                        <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                      </svg>
                      <span className="title">{c.title}</span>
                      <span className="dash-conv-date">
                        {new Date(c.updated_at * 1000).toLocaleDateString()}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
