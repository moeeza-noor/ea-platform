import { useState } from "react";
import { useApi, useSession } from "../lib/session";
import { Card, Empty, ErrorNote, Loading, PageHeader, StatusBadge, Tabs, human } from "../components/ui";
import { DiagramExplorer } from "./Analysis";

export function BusinessPage() {
  const { openEntity } = useSession();
  const [state, setState] = useState("as_is");
  const { data, error, loading } = useApi<any>("/dashboards/capabilities", { state });
  const { data: objectives } = useApi<any[]>("/entities", { entity_type: "objective" });
  const { data: units } = useApi<any[]>("/entities", { domain: "business" });
  if (error) return <ErrorNote error={error} />;

  const others = (units ?? []).filter((e) => !["business_capability", "objective"].includes(e.entity_type));
  return (
    <div>
      <PageHeader title="Business Architecture" subtitle={data ? `Capability map · reference model: ${data.framework}` : "Capability map"}
        actions={<Tabs value={state} onChange={setState} tabs={[{ key: "as_is", label: "AS-IS" }, { key: "to_be", label: "TO-BE" }]} />} />
      {loading && !data ? <Loading /> : data && (
        <>
          <Card title="Business capability map" actions={<span className="text-xs text-slate-500">Cell shows supporting applications · dashed = unverified</span>}>
            {!data.tree.length ? <Empty title="No capabilities captured yet">Capabilities are inferred when you mention applications (e.g. “Salesforce for CRM”) or can be added in the repository.</Empty> : (
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                {data.tree.map((l1: any) => (
                  <div key={l1.id ?? "other"} className="rounded-xl border border-white/10 bg-white/[0.02] p-3">
                    <button className="mb-2 text-left text-sm font-semibold text-white hover:text-accent-300 disabled:cursor-default" disabled={!l1.id} onClick={() => l1.id && openEntity(l1.id)}>{l1.name}</button>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {l1.children.map((c: any) => {
                        const n = c.applications.length;
                        const tone = n === 0 ? "border-rose-400/30 bg-rose-400/[0.06]" : n > 1 ? "border-amber-300/30 bg-amber-300/[0.06]" : "border-emerald-400/25 bg-emerald-400/[0.05]";
                        return (
                          <button key={c.id} onClick={() => openEntity(c.id)} className={`rounded-lg border px-2.5 py-2 text-left transition hover:brightness-125 ${tone} ${c.status !== "verified" ? "border-dashed" : ""}`}>
                            <div className="text-xs font-medium text-slate-100">{c.name}</div>
                            <div className="mt-1 text-[11px] text-slate-400">{n === 0 ? "No supporting application" : c.applications.map((a: any) => a.name).join(", ")}</div>
                          </button>
                        );
                      })}
                      {!l1.children.length && <p className="text-xs text-slate-500">No level-2 capabilities captured.</p>}
                    </div>
                  </div>
                ))}
              </div>
            )}
            <div className="mt-4 flex flex-wrap gap-4 text-[11px] text-slate-400">
              <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded border border-emerald-400/40 bg-emerald-400/10" />One application</span>
              <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded border border-amber-300/40 bg-amber-300/10" />Several applications (possible redundancy)</span>
              <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded border border-rose-400/40 bg-rose-400/10" />No application (possible gap)</span>
            </div>
          </Card>

          <div className="mt-6 grid gap-6 xl:grid-cols-3">
            <Card title={`Reference capabilities not yet captured · ${data.framework}`} className="xl:col-span-2">
              {!data.reference_not_captured.length ? <p className="text-sm text-slate-400">All reference capabilities are represented.</p> : (
                <>
                  <p className="mb-3 text-xs text-slate-500">Benchmark only — these are typical for the industry and are not assumed to exist in your organisation.</p>
                  <div className="grid gap-3 md:grid-cols-2">
                    {data.reference_not_captured.map((r: any) => (
                      <div key={r.l1}><div className="text-xs font-medium text-slate-300">{r.l1}</div><div className="mt-1 flex flex-wrap gap-1">{r.not_captured.map((n: string) => <span key={n} className="chip border-white/10 text-slate-400">{n}</span>)}</div></div>
                    ))}
                  </div>
                </>
              )}
            </Card>
            <Card title="Strategic objectives">
              {!objectives?.length ? <p className="text-sm text-slate-500">Mention goals such as “we want to move to the cloud” to capture TO-BE objectives.</p> : (
                <ul className="space-y-2">{objectives.map((o) => (
                  <li key={o.id}><button className="w-full rounded-lg bg-white/[0.03] px-3 py-2 text-left hover:bg-white/[0.06]" onClick={() => openEntity(o.id)}>
                    <div className="flex items-center justify-between gap-2"><span className="text-sm text-slate-100">{o.name}</span><StatusBadge status={o.status} /></div>
                    {o.attributes.theme && <div className="mt-0.5 text-[11px] text-slate-500">{human(o.attributes.theme)}</div>}
                  </button></li>))}
                </ul>
              )}
            </Card>
          </div>
          {others.length > 0 && (
            <Card title="Organisation, processes, stakeholders & regulations" className="mt-6" pad={false}>
              <table className="table-x"><thead><tr><th>Name</th><th>Type</th><th>Status</th></tr></thead>
                <tbody>{others.map((e) => <tr key={e.id} className="cursor-pointer" onClick={() => openEntity(e.id)}><td className="text-slate-100">{e.name}</td><td className="text-slate-400">{human(e.entity_type)}</td><td><StatusBadge status={e.status} /></td></tr>)}</tbody>
              </table>
            </Card>
          )}
          <div className="mt-6"><DiagramExplorer initial="app_capability" fixed height={460} /></div>
        </>
      )}
    </div>
  );
}
