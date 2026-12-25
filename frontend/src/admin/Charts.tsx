import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const PALETTE = ["#5b8cff", "#9b6bff", "#38d9c0", "#fbbf24", "#ff6b7a", "#4ade80"];

const tooltipStyle = {
  background: "var(--bg-elevated)",
  border: "1px solid var(--border)",
  borderRadius: 10,
  color: "var(--text)",
  fontSize: 12,
};

/** Total + per-provider token usage. */
export function TokensChart({
  data,
}: {
  data: { provider: string; tokens_in: number; tokens_out: number }[];
}) {
  const rows = data.map((d) => ({
    name: d.provider,
    input: d.tokens_in,
    output: d.tokens_out,
  }));
  if (rows.length === 0) return <Empty label="No token usage yet" />;
  return (
    <ResponsiveContainer width="100%" height={230}>
      <BarChart data={rows} margin={{ top: 4, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border-soft)" />
        <XAxis dataKey="name" stroke="var(--text-faint)" fontSize={11} />
        <YAxis stroke="var(--text-faint)" fontSize={11} />
        <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "var(--accent-soft)" }} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        <Bar dataKey="input" name="Input tokens" fill={PALETTE[0]} radius={[4, 4, 0, 0]} />
        <Bar dataKey="output" name="Output tokens" fill={PALETTE[1]} radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Tool call frequency + error share. */
export function ToolsChart({
  data,
}: {
  data: { name: string; calls: number; errors: number; avg_ms: number }[];
}) {
  const rows = data.map((d) => ({ name: d.name, calls: d.calls, errors: d.errors }));
  if (rows.length === 0) return <Empty label="No tool calls yet" />;
  return (
    <ResponsiveContainer width="100%" height={230}>
      <BarChart data={rows} margin={{ top: 4, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border-soft)" />
        <XAxis dataKey="name" stroke="var(--text-faint)" fontSize={11} />
        <YAxis stroke="var(--text-faint)" fontSize={11} allowDecimals={false} />
        <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "var(--accent-soft)" }} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        <Bar dataKey="calls" name="Calls" fill={PALETTE[2]} radius={[4, 4, 0, 0]} />
        <Bar dataKey="errors" name="Errors" fill={PALETTE[4]} radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Cache hit vs miss ratio. */
export function CachePie({ hits, misses }: { hits: number; misses: number }) {
  const data = [
    { name: "Hits", value: hits },
    { name: "Misses", value: misses },
  ];
  if (hits + misses === 0) return <Empty label="No cache activity yet" />;
  return (
    <ResponsiveContainer width="100%" height={230}>
      <PieChart>
        <Pie
          data={data}
          dataKey="value"
          nameKey="name"
          innerRadius={54}
          outerRadius={84}
          paddingAngle={3}
        >
          <Cell fill={PALETTE[2]} />
          <Cell fill={PALETTE[1]} />
        </Pie>
        <Tooltip contentStyle={tooltipStyle} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
      </PieChart>
    </ResponsiveContainer>
  );
}

/** Errors grouped by HTTP status. */
export function ErrorsChart({ data }: { data: { status: string; count: number }[] }) {
  if (data.length === 0) return <Empty label="No errors — everything healthy" />;
  return (
    <ResponsiveContainer width="100%" height={230}>
      <BarChart data={data} margin={{ top: 4, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border-soft)" />
        <XAxis dataKey="status" stroke="var(--text-faint)" fontSize={11} />
        <YAxis stroke="var(--text-faint)" fontSize={11} allowDecimals={false} />
        <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "var(--accent-soft)" }} />
        <Bar dataKey="count" name="Errors" fill={PALETTE[4]} radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

function Empty({ label }: { label: string }) {
  return (
    <div
      style={{
        height: 230,
        display: "grid",
        placeItems: "center",
        color: "var(--text-faint)",
        fontSize: "0.82rem",
      }}
    >
      {label}
    </div>
  );
}
