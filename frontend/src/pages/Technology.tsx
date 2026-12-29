import { useApi } from "../lib/session";
import { BarList, StackBar } from "../components/charts";
import { Card, ErrorNote, Loading, PageHeader, SERIES, STATUS_COLOR, Stat, fmtDate, human, fmtDay } from "../components/ui";
import { EntityTable } from "./Applications";
import { DiagramExplorer } from "./Analysis";

const SUPPORT_COLORS: Record<string, string> = {
  supported: STATUS_COLOR.good, end_of_support_soon: STATUS_COLOR.warning, end_of_life: STATUS_COLOR.critical, unknown: "#64748b",
};

export function TechnologyPage() {
  const { data, error, loading } = useApi<any>("/dashboards/technology");
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  return (
    <div>
      <PageHeader title="Technology Architecture" subtitle="Platforms, versions, support status and hosting" />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Technology components" value={data.total} />
        <Stat label="End of life" value={data.end_of_life.length} tone={data.end_of_life.length ? "bad" : undefined} />
        <Stat label="Database engines" value={data.standardization.database_engines} hint="distinct products" />
        <Stat label="Operating systems" value={data.standardization.operating_systems} hint="distinct products" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
        <Card title="Support status"><StackBar data={data.by_support_status} colors={SUPPORT_COLORS} /><p className="mt-3 text-[11px] text-slate-500">From vendor lifecycle data in the knowledge base, or dates recorded on the record.</p></Card>
        <Card title="Application hosting"><StackBar data={data.cloud_vs_on_prem} /></Card>
        <Card title="By vendor"><BarList data={data.by_vendor} color={SERIES[1]} /></Card>
        <Card title="By category"><BarList data={data.by_category} /></Card>
        <Card title="Cloud providers"><BarList data={data.cloud_providers} color={SERIES[2]} empty="No cloud services recorded" /></Card>
      </div>
      <Card pad={false} className="mt-6" title="Technology inventory">
        <EntityTable rows={data.technologies} columns={[
          { key: "entity_type", label: "Type", render: (e) => human(e.entity_type) }, { key: "vendor", label: "Vendor" }, { key: "version", label: "Version" },
          { key: "support_status", label: "Support", render: (e) => <span style={{ color: SUPPORT_COLORS[e.support_status] }}>{human(e.support_status)}</span> },
          { key: "end_of_support", label: "End of support", render: (e) => e.end_of_support ? fmtDay(e.end_of_support) : "—" },
        ]} />
      </Card>
      <div className="mt-6"><DiagramExplorer initial="technology" fixed height={520} /></div>
    </div>
  );
}
