import { Check, Undo2, X } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Card, Empty, ErrorNote, Loading, PageHeader, StatusBadge, human } from "../components/ui";

const PHASES = [
  { key: "phase_1", label: "Phase 1 · short term", hint: "Quick wins and urgent risk reduction" },
  { key: "phase_2", label: "Phase 2 · medium term", hint: "Consolidation and modernisation" },
  { key: "phase_3", label: "Phase 3 · long term", hint: "Target-state transformation" },
];
const PRIO: Record<string, string> = { high: "text-rose-300", medium: "text-amber-300", low: "text-slate-300" };

export function RoadmapPage() {
  const { can, openEntity, bump } = useSession();
  const { data, error, loading, reload } = useApi<any>("/roadmap");
  const [err, setErr] = useState<string | null>(null);

  async function approval(id: string, value: string) {
    setErr(null);
    try { await api.post(`/roadmap/${id}/approval`, { approval: value }); reload(); bump(); } catch (e: any) { setErr(e.message); }
  }
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  const inits = data.initiatives as any[];
  const unphased = inits.filter((i) => !PHASES.some((p) => p.key === i.attributes.phase));

  return (
    <div>
      <PageHeader title="Transformation Roadmap" subtitle="Initiatives linked to objectives and gaps · nothing is final until approved" />
      <ErrorNote error={err} />
      {!inits.length ? (
        <Card><Empty title="No initiatives yet">Draft a roadmap from Gap Analysis, or describe planned changes to the Architecture Agent (e.g. “we plan to replace Siebel with Salesforce next year”).</Empty></Card>
      ) : (
        <div className="grid gap-5 xl:grid-cols-3">
          {[...PHASES, ...(unphased.length ? [{ key: "none", label: "Unscheduled", hint: "No phase assigned" }] : [])].map((p) => {
            const items = p.key === "none" ? unphased : inits.filter((i) => i.attributes.phase === p.key);
            return (
              <div key={p.key}>
                <div className="mb-3"><div className="text-sm font-semibold text-white">{p.label}</div><div className="text-xs text-slate-500">{p.hint} · {items.length} initiatives</div></div>
                <div className="space-y-3">
                  {items.map((i) => {
                    const a = i.attributes;
                    return (
                      <div key={i.id} className={`card p-4 ${a.approval === "approved" ? "border-emerald-400/30" : ""}`}>
                        <div className="flex items-start justify-between gap-2">
                          <button className="text-left text-sm font-medium text-slate-100 hover:text-accent-300" onClick={() => openEntity(i.id)}>{i.name}</button>
                          <StatusBadge status={i.status} />
                        </div>
                        {a.current_problem && <p className="mt-1.5 text-xs text-slate-400"><span className="text-slate-500">Problem: </span>{a.current_problem}</p>}
                        {a.justification && <p className="mt-1 text-xs text-slate-400"><span className="text-slate-500">Justification: </span>{a.justification}</p>}
                        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-400">
                          {a.priority && <span>Priority <span className={PRIO[a.priority]}>{a.priority}</span></span>}
                          {a.complexity && <span>Complexity {a.complexity}</span>}
                          {a.horizon && <span>{human(a.horizon)}</span>}
                          {a.category && <span>{human(a.category)}</span>}
                          {a.responsible && <span>Owner: {a.responsible}</span>}
                        </div>
                        {i.links.length > 0 && (
                          <div className="mt-2 flex flex-wrap gap-1">{i.links.map((l: any) => (
                            <button key={l.id + l.type} className="chip border-violet-300/25 text-violet-200 hover:text-white" onClick={() => openEntity(l.id)}>{human(l.type)}: {l.name}</button>
                          ))}</div>
                        )}
                        <div className="mt-3 flex items-center justify-between border-t border-white/5 pt-2.5">
                          <span className={`text-xs ${a.approval === "approved" ? "text-emerald-300" : a.approval === "rejected" ? "text-rose-300" : "text-amber-200"}`}>{human(a.approval || "draft")}</span>
                          {can("roadmap.approve") && (
                            <div className="flex gap-1">
                              {a.approval !== "approved" && <button className="btn-ok !px-2 !py-0.5 text-[11px]" onClick={() => approval(i.id, "approved")}><Check size={12} />Approve</button>}
                              {a.approval !== "rejected" && <button className="btn-danger !px-2 !py-0.5 text-[11px]" onClick={() => approval(i.id, "rejected")}><X size={12} />Reject</button>}
                              {a.approval && a.approval !== "draft" && <button className="btn-ghost !px-2 !py-0.5 text-[11px]" onClick={() => approval(i.id, "draft")}><Undo2 size={12} />Draft</button>}
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                  {!items.length && <p className="rounded-lg border border-dashed border-white/10 p-4 text-center text-xs text-slate-500">No initiatives in this phase.</p>}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {data.objectives.length > 0 && (
        <Card title="Strategic objectives" className="mt-6">
          <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {data.objectives.map((o: any) => {
              const n = inits.filter((i) => i.links.some((l: any) => l.id === o.id)).length;
              return <li key={o.id}><button className="w-full rounded-lg bg-white/[0.03] px-3 py-2 text-left hover:bg-white/[0.06]" onClick={() => openEntity(o.id)}>
                <div className="text-sm text-slate-100">{o.name}</div><div className={`text-[11px] ${n ? "text-slate-400" : "text-amber-300"}`}>{n ? `${n} initiatives address this` : "No initiative addresses this yet"}</div></button></li>;
            })}
          </ul>
        </Card>
      )}
    </div>
  );
}
