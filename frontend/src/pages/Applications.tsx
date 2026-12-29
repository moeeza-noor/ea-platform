import { useState } from "react";
import { useApi, useSession } from "../lib/session";
import { BarList, StackBar } from "../components/charts";
import { Card, Empty, ErrorNote, Loading, PageHeader, SERIES, Stat, StatusBadge, human, pct } from "../components/ui";
import { DiagramExplorer } from "./Analysis";

export function EntityTable({ rows, columns }: { rows: any[]; columns: { key: string; label: string; render?: (e: any) => any }[] }) {
  const { openEntity } = useSession();
  if (!rows.length) return <div className="p-5"><Empty title="None recorded" /></div>;
  return (
    <table className="table-x">
      <thead><tr><th>Name</th>{columns.map((c) => <th key={c.key}>{c.label}</th>)}<th>Status</th></tr></thead>
      <tbody>
        {rows.map((e) => (
          <tr key={e.id} className="cursor-pointer" onClick={() => openEntity(e.id)}>
            <td className="font-medium text-slate-100">{e.name}</td>
            {columns.map((c) => <td key={c.key} className="text-slate-300">{c.render ? c.render(e) : human(e.attributes?.[c.key] ?? e[c.key])}</td>)}
            <td><StatusBadge status={e.status} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ApplicationsPage() {
  const { data, error, loading } = useApi<any>("/dashboards/applications");
  const [filter, setFilter] = useState<{ key: string; value: string } | null>(null);
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  const apps = filter ? data.applications.filter((a: any) => (a.attributes[filter.key] ?? (filter.key === "lifecycle" ? a.lifecycle : null) ?? "unknown") === filter.value || (filter.key === "lifecycle" && (a.lifecycle ?? "unknown") === filter.value)) : data.applications;
  const sel = (key: string) => (value: string) => setFilter({ key, value });

  return (
    <div>
      <PageHeader title="Application Architecture" subtitle="Application portfolio, from the AS-IS repository" />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Applications" value={data.total} />
        <Stat label="Mission critical" value={data.critical.length} />
        <Stat label="Potentially redundant" value={data.redundant.length} tone={data.redundant.length ? "warn" : undefined} />
        <Stat label="Legacy / phasing out" value={data.legacy.length} tone={data.legacy.length ? "warn" : undefined} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
        <Card title="By business domain / category"><BarList data={data.by_category} onSelect={sel("category")} /></Card>
        <Card title="By vendor"><BarList data={data.by_vendor} color={SERIES[1]} onSelect={sel("vendor")} /></Card>
        <Card title="By lifecycle"><BarList data={data.by_lifecycle} color={SERIES[2]} onSelect={sel("lifecycle")} /></Card>
        <Card title="Deployment model"><StackBar data={data.by_deployment} /></Card>
        <Card title="Sourcing"><StackBar data={data.by_sourcing} /></Card>
        <Card title="Business criticality"><StackBar data={data.by_criticality} /></Card>
      </div>
      <Card title="Capabilities with more than one application" className="mt-6">
        {Object.entries<string[]>(data.by_capability).filter(([, a]) => a.length > 1).length === 0 ? <p className="text-sm text-slate-500">No overlapping capability support recorded.</p> : (
          <ul className="grid gap-2 md:grid-cols-2">
            {Object.entries<string[]>(data.by_capability).filter(([, a]) => a.length > 1).map(([cap, a]) => (
              <li key={cap} className="rounded-lg bg-white/[0.03] px-3 py-2 text-sm"><span className="text-slate-100">{cap}</span><span className="text-slate-400"> — {a.join(", ")}</span></li>
            ))}
          </ul>
        )}
      </Card>
      <Card pad={false} className="mt-6" title={filter ? `Applications · ${human(filter.key)}: ${human(filter.value)}` : "All applications"}
        actions={filter && <button className="text-xs text-accent-300" onClick={() => setFilter(null)}>Clear filter</button>}>
        <EntityTable rows={apps} columns={[
          { key: "vendor", label: "Vendor" }, { key: "category", label: "Category" }, { key: "deployment", label: "Deployment" },
          { key: "criticality", label: "Criticality" }, { key: "lifecycle", label: "Lifecycle", render: (e) => human(e.lifecycle) },
          { key: "completeness", label: "Complete", render: (e) => pct(e.completeness) },
        ]} />
      </Card>
      <div className="mt-6"><DiagramExplorer initial="landscape" fixed height={520} /></div>
    </div>
  );
}
