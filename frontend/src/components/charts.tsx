import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Empty, SERIES, human } from "./ui";

/** Horizontal bar list: magnitude by category. Labels and values are text, so the chart doubles as its table view. */
export function BarList({ data, color = SERIES[0], onSelect, max = 10, empty = "No data yet" }: {
  data: Record<string, number> | { label: string; value: number }[]; color?: string; onSelect?: (label: string) => void; max?: number; empty?: string;
}) {
  const rows = (Array.isArray(data) ? data : Object.entries(data).map(([label, value]) => ({ label, value })))
    .filter((r) => r.value > 0).sort((a, b) => b.value - a.value);
  if (!rows.length) return <Empty title={empty} />;
  const shown = rows.slice(0, max);
  const rest = rows.slice(max).reduce((s, r) => s + r.value, 0);
  if (rest) shown.push({ label: "Other", value: rest });
  const top = Math.max(...shown.map((r) => r.value));
  return (
    <ul className="space-y-2">
      {shown.map((r) => (
        <li key={r.label}>
          <button type="button" disabled={!onSelect || r.label === "Other"} onClick={() => onSelect?.(r.label)}
            className="group w-full text-left disabled:cursor-default" title={`${human(r.label)}: ${r.value}`}>
            <div className="mb-1 flex justify-between gap-3 text-xs">
              <span className="truncate text-slate-300 group-enabled:group-hover:text-white">{human(r.label)}</span>
              <span className="tabular-nums text-slate-400">{r.value}</span>
            </div>
            <div className="h-2 rounded-full bg-white/[0.04]">
              <div className="h-2 rounded-[4px] transition-all group-enabled:group-hover:brightness-125" style={{ width: `${(r.value / top) * 100}%`, background: color }} />
            </div>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Part-to-whole as one segmented bar with a legend (identity never carried by colour alone). */
export function StackBar({ data, colors }: { data: Record<string, number>; colors?: Record<string, string> }) {
  const entries = Object.entries(data).filter(([, v]) => v > 0);
  const total = entries.reduce((s, [, v]) => s + v, 0);
  if (!total) return <Empty title="No data yet" />;
  return (
    <div>
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded-[4px]">
        {entries.map(([k, v], i) => (
          <div key={k} title={`${human(k)}: ${v} (${Math.round((v / total) * 100)}%)`} style={{ width: `${(v / total) * 100}%`, background: colors?.[k] ?? SERIES[i % SERIES.length] }} />
        ))}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs">
        {entries.map(([k, v], i) => (
          <li key={k} className="flex items-center gap-1.5 text-slate-300">
            <span className="h-2.5 w-2.5 rounded-sm" style={{ background: colors?.[k] ?? SERIES[i % SERIES.length] }} />
            {human(k)} <span className="tabular-nums text-slate-500">{v}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Cumulative discovery progress over time (two series, legend + end labels, hover tooltip). */
export function TrendChart({ data }: { data: { date: string; captured: number; verified: number }[] }) {
  if (data.length < 2) return <Empty title="Progress appears after activity on more than one day">Captured and verified records are tracked daily.</Empty>;
  return (
    <div>
      <div className="mb-2 flex gap-4 text-xs text-slate-300">
        <span className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: SERIES[0] }} />Captured</span>
        <span className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: SERIES[2] }} />Verified</span>
      </div>
      <div className="h-52">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 6, right: 16, bottom: 0, left: -18 }}>
            <CartesianGrid stroke="rgba(255,255,255,0.05)" vertical={false} />
            <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 11 }} axisLine={false} tickLine={false} />
            <YAxis allowDecimals={false} tick={{ fill: "#94a3b8", fontSize: 11 }} axisLine={false} tickLine={false} />
            <Tooltip contentStyle={{ background: "#0b1736", border: "1px solid rgba(255,255,255,.1)", borderRadius: 8, fontSize: 12 }}
              labelStyle={{ color: "#e2e8f0" }} cursor={{ stroke: "rgba(255,255,255,.2)" }} />
            <Line type="monotone" dataKey="captured" name="Captured" stroke={SERIES[0]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
            <Line type="monotone" dataKey="verified" name="Verified" stroke={SERIES[2]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
