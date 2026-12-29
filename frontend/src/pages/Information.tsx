import { useApi, useSession } from "../lib/session";
import { BarList, StackBar } from "../components/charts";
import { Card, ErrorNote, Loading, PageHeader, SERIES, SeverityBadge, Stat, human } from "../components/ui";
import { EntityTable } from "./Applications";
import { DiagramExplorer } from "./Analysis";

export function InformationPage() {
  const { openEntity } = useSession();
  const { data, error, loading } = useApi<any>("/dashboards/information");
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  const issues = [...data.issues, ...data.silos];
  return (
    <div>
      <PageHeader title="Information Architecture" subtitle="Data entities, systems of record, ownership and flows" />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Data entities" value={data.data_entities.length} />
        <Stat label="Data stores" value={data.data_stores.length} />
        <Stat label="Data flows" value={data.flows} />
        <Stat label="Data issues" value={issues.length} tone={issues.length ? "warn" : undefined} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Data ownership"><StackBar data={{ "Owner assigned": data.ownership.with_owner, "No owner": data.ownership.without_owner }} colors={{ "Owner assigned": SERIES[2], "No owner": SERIES[3] }} /></Card>
        <Card title="Top data producers"><BarList data={data.top_producers.map((p: any) => ({ label: p.name, value: p.count }))} empty="No data flows recorded" /></Card>
        <Card title="Top data consumers"><BarList data={data.top_consumers.map((p: any) => ({ label: p.name, value: p.count }))} color={SERIES[1]} empty="No data flows recorded" /></Card>
      </div>
      <Card pad={false} className="mt-6" title="Data entities">
        <EntityTable rows={data.data_entities} columns={[
          { key: "masters", label: "System of record", render: (e) => e.masters.length ? e.masters.join(", ") : (e.attributes.master_system || "—") },
          { key: "data_owner", label: "Owner" }, { key: "classification", label: "Classification" },
        ]} />
      </Card>
      {issues.length > 0 && (
        <Card title="Data quality & governance issues" className="mt-6">
          <ul className="divide-y divide-white/5">{issues.map((f: any) => (
            <li key={f.id} className="flex items-start gap-3 py-2.5"><SeverityBadge s={f.severity} />
              <div className="flex-1"><div className="text-sm text-slate-100">{f.title}</div><div className="text-xs text-slate-400">{f.explanation}</div>
                <div className="mt-1 flex flex-wrap gap-1">{f.evidence.map((e: any) => <button key={e.id} className="chip border-white/10 text-slate-300 hover:text-white" onClick={() => openEntity(e.id)}>{e.name}</button>)}</div>
              </div><span className="text-[11px] text-slate-500">{human(f.classification)}</span></li>))}
          </ul>
        </Card>
      )}
      <div className="mt-6"><DiagramExplorer initial="information" fixed height={500} /></div>
    </div>
  );
}
