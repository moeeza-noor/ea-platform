import { useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Graph } from "../components/Graph";
import { Card, Empty, ErrorNote, Loading, PageHeader, Progress, StatusBadge, Tabs, human, pct } from "../components/ui";

const TIME_COLORS: Record<string, string> = { invest: "text-emerald-300", tolerate: "text-sky-300", migrate: "text-amber-300", eliminate: "text-rose-300" };

export function AnalysisPage() {
  const [tab, setTab] = useState("diagrams");
  return (
    <div>
      <PageHeader title="Architecture Analysis" subtitle="Interactive views, portfolio assessment and change over time — computed from the repository" />
      <div className="mb-5"><Tabs value={tab} onChange={setTab} tabs={[
        { key: "diagrams", label: "Diagram explorer" }, { key: "time", label: "TIME assessment" },
        { key: "completeness", label: "Completeness" }, { key: "compare", label: "Compare baselines" },
      ]} /></div>
      {tab === "diagrams" && <DiagramExplorer />}
      {tab === "time" && <TimeAssessment />}
      {tab === "completeness" && <Completeness />}
      {tab === "compare" && <CompareTab />}
    </div>
  );
}

export function DiagramExplorer({ initial = "landscape", fixed, height = 600 }: { initial?: string; fixed?: boolean; height?: number }) {
  const [view, setView] = useState(initial);
  const [state, setState] = useState("as_is");
  const [unverified, setUnverified] = useState(true);
  const [focus, setFocus] = useState("");
  const { data: ents } = useApi<any[]>(fixed ? null : "/entities");
  const { data, error, loading } = useApi<any>(`/diagrams/${view}`, { state, include_unverified: unverified, focus: focus || undefined, depth: 2 });
  return (
    <Card pad={false}>
      <div className="flex flex-wrap items-center gap-3 border-b border-white/[0.06] px-4 py-3">
        {!fixed && (
          <select className="input !w-60 !py-1.5 text-xs" value={view} onChange={(e) => setView(e.target.value)} aria-label="View">
            {(data?.views ?? [{ key: view, label: view }]).map((v: any) => <option key={v.key} value={v.key}>{v.label}</option>)}
          </select>
        )}
        <Tabs value={state} onChange={setState} tabs={[{ key: "as_is", label: "AS-IS" }, { key: "to_be", label: "TO-BE" }]} />
        <label className="flex items-center gap-1.5 text-xs text-slate-300"><input type="checkbox" checked={unverified} onChange={(e) => setUnverified(e.target.checked)} />Include unverified</label>
        {!fixed && (
          <select className="input !w-56 !py-1.5 text-xs" value={focus} onChange={(e) => setFocus(e.target.value)} aria-label="Focus">
            <option value="">Whole landscape</option>
            {ents?.map((e) => <option key={e.id} value={e.id}>Focus: {e.name}</option>)}
          </select>
        )}
        <span className="ml-auto text-xs text-slate-500">{data ? `${data.nodes.length} elements · ${data.edges.length} relationships` : ""}</span>
      </div>
      <ErrorNote error={error} />
      {loading && !data ? <Loading /> : data?.nodes.length ? <Graph data={data} height={height} /> : (
        <div className="p-6"><Empty title="Nothing to draw for this view yet">Capture the relevant records through the Architecture Agent or an import.{state === "to_be" ? " TO-BE views show target-state objectives, initiatives and planned applications." : ""}</Empty></div>
      )}
    </Card>
  );
}

function TimeAssessment() {
  const { can, openEntity, bump } = useSession();
  const { data, error, loading, reload } = useApi<any>("/analysis/portfolio");
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data?.time.length) return <Empty title="No applications captured yet" />;
  async function accept(id: string, value: string) {
    await api.patch(`/entities/${id}`, { attributes: { time_classification: value } });
    reload();
    bump();
  }
  return (
    <Card pad={false} title="Gartner TIME — suggested classification" actions={<span className="text-xs text-slate-500">Suggestions are rule-based; a person confirms the classification.</span>}>
      <table className="table-x">
        <thead><tr><th>Application</th><th>Status</th><th>Current</th><th>Suggested</th><th>Rationale</th><th /></tr></thead>
        <tbody>
          {data.time.map((r: any) => (
            <tr key={r.id}>
              <td><button className="text-slate-100 hover:text-accent-300" onClick={() => openEntity(r.id)}>{r.name}</button></td>
              <td><StatusBadge status={r.status} /></td>
              <td className={TIME_COLORS[r.current] ?? "text-slate-500"}>{r.current ? human(r.current) : "—"}</td>
              <td className={TIME_COLORS[r.suggested] ?? "text-slate-500"}>{r.suggested ? human(r.suggested) : "—"}</td>
              <td className="max-w-md text-xs text-slate-400">{r.rationale}</td>
              <td className="text-right">
                {r.suggested && r.suggested !== r.current && can("repo.write") && <button className="btn-ghost !py-1 text-xs" onClick={() => accept(r.id, r.suggested)}>Accept</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function Completeness() {
  const { openEntity } = useSession();
  const { data, error, loading } = useApi<any>("/dashboards/discovery");
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  return (
    <div className="grid gap-6 xl:grid-cols-3">
      <Card title="By domain">
        <ul className="space-y-3">
          {Object.entries<any>(data.completeness.domains).map(([d, v]) => (
            <li key={d}><div className="mb-1 flex justify-between text-xs"><span className="capitalize text-slate-300">{d}</span><span className="text-slate-400">{pct(v.score)}</span></div><Progress value={v.score} /></li>
          ))}
        </ul>
        <div className="mt-5 grid grid-cols-2 gap-3 text-center text-xs">
          <div className="rounded-lg bg-white/[0.03] p-3"><div className="text-xl font-semibold text-white">{data.verified}</div>verified</div>
          <div className="rounded-lg bg-white/[0.03] p-3"><div className="text-xl font-semibold text-amber-300">{data.proposed}</div>awaiting validation</div>
        </div>
      </Card>
      <Card title={`Missing key attributes (${data.missing_attributes})`} className="xl:col-span-2" pad={false}>
        {!data.missing.length ? <div className="p-5"><Empty title="All key attributes captured" /></div> : (
          <table className="table-x">
            <thead><tr><th>Record</th><th>Type</th><th>Missing</th></tr></thead>
            <tbody>{data.missing.slice(0, 100).map((m: any, i: number) => (
              <tr key={i}><td><button className="text-slate-100 hover:text-accent-300" onClick={() => openEntity(m.entity_id)}>{m.entity}</button></td><td className="text-slate-400">{human(m.type)}</td><td className="text-slate-300">{m.label}</td></tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

function CompareTab() {
  const { data } = useApi<any[]>("/snapshots");
  return <SnapshotCompare snapshots={data ?? []} />;
}

export function SnapshotCompare({ snapshots }: { snapshots: any[] }) {
  const { openEntity } = useSession();
  const [base, setBase] = useState("");
  const [target, setTarget] = useState("current");
  const { data, error } = useApi<any>(base ? "/snapshots/compare" : null, { base, target });
  return (
    <Card title="Compare architecture over time">
      {!snapshots.length ? <Empty title="Capture a baseline first">Baselines are captured in Governance → Baselines. Comparing shows records added, removed and changed since then.</Empty> : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
            <select className="input !w-56" value={base} onChange={(e) => setBase(e.target.value)} aria-label="Base">
              <option value="">Select baseline…</option>
              {snapshots.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select>
            <span className="text-slate-500">→</span>
            <select className="input !w-56" value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Target">
              <option value="current">Current repository</option>
              {snapshots.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select>
          </div>
          <ErrorNote error={error} />
          {data && (
            <div className="grid gap-4 md:grid-cols-3">
              <DiffList title={`Added (${data.added.length})`} tone="text-emerald-300" items={data.added.map((e: any) => ({ id: e.id, name: e.name, detail: human(e.entity_type) }))} onOpen={openEntity} />
              <DiffList title={`Removed (${data.removed.length})`} tone="text-rose-300" items={data.removed.map((e: any) => ({ id: e.id, name: e.name, detail: human(e.entity_type) }))} />
              <DiffList title={`Changed (${data.changed.length})`} tone="text-amber-300" onOpen={openEntity}
                items={data.changed.map((c: any) => ({ id: c.id, name: c.name, detail: [...Object.entries(c.fields), ...Object.entries(c.attributes)].map(([k, v]: any) => `${human(k)}: ${v[0] ?? "—"} → ${v[1] ?? "—"}`).join("; ") }))} />
              <p className="text-xs text-slate-500 md:col-span-3">Relationships: +{data.relationships_added} / −{data.relationships_removed}</p>
            </div>
          )}
        </>
      )}
    </Card>
  );
}

function DiffList({ title, tone, items, onOpen }: { title: string; tone: string; items: { id: string; name: string; detail: string }[]; onOpen?: (id: string) => void }) {
  return (
    <div>
      <div className={`label mb-2 ${tone}`}>{title}</div>
      <ul className="max-h-80 space-y-1.5 overflow-y-auto text-xs">
        {items.map((i) => (
          <li key={i.id}><button className="text-left text-slate-200 hover:text-white disabled:cursor-default" disabled={!onOpen} onClick={() => onOpen?.(i.id)}>{i.name}</button><div className="text-slate-500">{i.detail}</div></li>
        ))}
        {!items.length && <li className="text-slate-500">None</li>}
      </ul>
    </div>
  );
}
