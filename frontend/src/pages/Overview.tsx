import { ArrowRight, MessageSquareText } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { BarList, StackBar, TrendChart } from "../components/charts";
import { Card, ClassBadge, Empty, ErrorNote, Loading, PageHeader, Progress, SERIES, SeverityBadge, Stat, human, pct } from "../components/ui";
import { useApi, useSession } from "../lib/session";

const STATUS_COLORS: Record<string, string> = {
  verified: SERIES[2], proposed: SERIES[0], pending_validation: SERIES[3], rejected: SERIES[7], superseded: SERIES[6],
};

export function OverviewPage() {
  const { session } = useSession();
  const { data, error, loading } = useApi<any>("/dashboards/overview");
  const { data: disc } = useApi<any>("/dashboards/discovery");
  const nav = useNavigate();
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  const c = data.counts;
  const empty = c.total_records === 0;

  return (
    <div>
      <PageHeader title="Executive Overview" subtitle={`${session?.current_workspace?.name}${data.industry ? ` · ${human(data.industry)}` : ""} — generated from the architecture repository`}
        actions={<Link to="/agent" className="btn-primary"><MessageSquareText size={15} />Talk to the architect</Link>} />

      {empty ? (
        <Card>
          <Empty title="Your repository is empty">
            Start a discovery conversation with the Architecture Agent, or import an application inventory spreadsheet. Every chart on this page is computed from the records you capture.
            <div className="mt-4"><Link to="/agent" className="btn-primary inline-flex">Start discovery <ArrowRight size={14} /></Link></div>
          </Empty>
        </Card>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4 xl:grid-cols-6">
            <Stat label="Business capabilities" value={c.business_capabilities} />
            <Stat label="Applications" value={c.applications} />
            <Stat label="Technology components" value={c.technology_components} />
            <Stat label="Integrations" value={c.integrations} />
            <Stat label="Data entities" value={c.data_entities} />
            <Stat label="Strategic objectives" value={c.objectives} />
            <Stat label="Open gaps" value={c.open_gaps} tone={c.open_gaps ? "warn" : undefined} />
            <Stat label="High risks" value={c.risks} tone={c.risks ? "bad" : undefined} />
            <Stat label="Modernisation opportunities" value={c.modernization_opportunities} />
            <Stat label="Initiatives" value={c.initiatives} />
            <Stat label="Awaiting validation" value={c.unverified} hint={<Link to="/governance" className="text-accent-300 hover:underline">Review</Link>} tone={c.unverified ? "warn" : undefined} />
            <Stat label="Open agent questions" value={data.pending_questions} hint={<Link to="/agent" className="text-accent-300 hover:underline">Answer</Link>} />
          </div>

          <div className="mt-6 grid gap-6 xl:grid-cols-3">
            <Card title="Architecture completeness" className="xl:col-span-1">
              <div className="mb-4 flex items-end gap-3">
                <span className="text-4xl font-semibold tabular-nums text-white">{pct(data.completeness.overall)}</span>
                <span className="pb-1.5 text-xs text-slate-400">records present + key attributes captured</span>
              </div>
              <ul className="space-y-3">
                {Object.entries<any>(data.completeness.domains).map(([d, v]) => (
                  <li key={d}>
                    <div className="mb-1 flex justify-between text-xs"><span className="capitalize text-slate-300">{d}</span><span className="tabular-nums text-slate-400">{pct(v.score)} · {v.records} records</span></div>
                    <Progress value={v.score} />
                  </li>
                ))}
              </ul>
            </Card>
            <Card title="Record verification status">
              <StackBar data={data.status_breakdown} colors={STATUS_COLORS} />
              <p className="mt-4 text-xs text-slate-400">Records proposed by agents remain unverified until a person confirms them. Reports label unverified information.</p>
              <div className="mt-5"><div className="label mb-2">AS-IS records by domain</div><BarList data={data.domain_breakdown} color={SERIES[0]} /></div>
            </Card>
            <Card title="Discovery progress">
              <TrendChart data={disc?.series ?? []} />
              {disc && <p className="mt-3 text-xs text-slate-400">{disc.missing_attributes} key attributes still missing across {disc.captured} records.</p>}
            </Card>
          </div>

          <Card title="Top findings" className="mt-6" actions={<Link to="/gaps" className="text-xs text-accent-300 hover:underline">All findings →</Link>}>
            {data.top_findings.length === 0 ? <Empty title="No findings yet">Findings appear as the repository grows.</Empty> : (
              <ul className="divide-y divide-white/5">
                {data.top_findings.map((f: any) => (
                  <li key={f.id} className="flex cursor-pointer items-start gap-3 py-3 hover:bg-white/[0.02]" onClick={() => nav("/gaps")}>
                    <SeverityBadge s={f.severity} />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium text-slate-100">{f.title}</div>
                      <div className="mt-0.5 line-clamp-2 text-xs text-slate-400">{f.explanation}</div>
                    </div>
                    <ClassBadge c={f.classification} />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
