import { useApi, useSession } from "../lib/session";
import { BarList } from "../components/charts";
import { Card, Empty, ErrorNote, Loading, PageHeader, SERIES, Stat, StatusBadge, human } from "../components/ui";
import { DiagramExplorer } from "./Analysis";

const CX: Record<string, string> = { high: "text-rose-300", medium: "text-amber-300", low: "text-slate-300" };

export function IntegrationPage() {
  const { openEntity } = useSession();
  const { data, error, loading } = useApi<any>("/dashboards/integration");
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  return (
    <div>
      <PageHeader title="Integration Architecture" subtitle="Interfaces, protocols, platforms and integration complexity" />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Integrations" value={data.total} />
        <Stat label="Integration platforms" value={data.platforms.length} />
        <Stat label="APIs / interfaces" value={data.apis.length} />
        <Stat label="High-complexity nodes" value={data.complexity.filter((c: any) => c.complexity === "high").length} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="By protocol"><BarList data={data.by_protocol} /></Card>
        <Card title="By frequency"><BarList data={data.by_frequency} color={SERIES[1]} /></Card>
        <Card title="Integration complexity by system">
          {!data.complexity.length ? <Empty title="No integrations recorded" /> : (
            <ul className="space-y-1.5 text-sm">{data.complexity.slice(0, 10).map((c: any) => (
              <li key={c.id} className="flex items-center justify-between gap-2">
                <button className="truncate text-slate-200 hover:text-white" onClick={() => openEntity(c.id)}>{c.name}</button>
                <span className="text-xs text-slate-400">{c.interfaces} links · <span className={CX[c.complexity]}>{c.complexity}</span></span>
              </li>))}
            </ul>
          )}
        </Card>
      </div>
      <Card pad={false} className="mt-6" title="Integration inventory">
        {!data.integrations.length ? <div className="p-5"><Empty title="No integrations captured">Try “Salesforce sends customer data to SAP every night via REST API”.</Empty></div> : (
          <table className="table-x">
            <thead><tr><th>Source</th><th>Type</th><th>Target</th><th>Protocol</th><th>Frequency</th><th>Data</th><th>Status</th></tr></thead>
            <tbody>{data.integrations.map((r: any) => (
              <tr key={r.id}><td className="text-slate-100">{r.source}</td><td className="text-slate-400">{human(r.type)}</td><td className="text-slate-100">{r.target}</td>
                <td>{human(r.protocol)}</td><td>{human(r.frequency)}</td><td className="text-slate-400">{human(r.data)}</td><td><StatusBadge status={r.status} /></td></tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      <div className="mt-6"><DiagramExplorer initial="integration" fixed height={520} /></div>
    </div>
  );
}
