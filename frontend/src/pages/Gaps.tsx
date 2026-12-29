import { Check, Map, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Card, ClassBadge, Empty, ErrorNote, Loading, PageHeader, SeverityBadge, Stat, human, pct } from "../components/ui";

const CLASSES = ["confirmed_gap", "potential_gap", "ai_recommendation", "benchmark_observation", "missing_information"];

export function GapsPage() {
  const { can, openEntity, bump } = useSession();
  const nav = useNavigate();
  const { data, error, loading, reload } = useApi<any>("/analysis/findings");
  const [cls, setCls] = useState("");
  const [domain, setDomain] = useState("");
  const [sev, setSev] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const rows = useMemo(() => (data?.findings ?? []).filter((f: any) => (!cls || f.classification === cls) && (!domain || f.domain === domain) && (!sev || f.severity === sev)), [data, cls, domain, sev]);
  const domains = [...new Set<string>((data?.findings ?? []).map((f: any) => f.domain))];

  async function decide(id: string, decision: string) {
    setErr(null);
    try { await api.post("/analysis/findings/promote", { finding_id: id, decision }); reload(); bump(); } catch (e: any) { setErr(e.message); }
  }
  async function generate() {
    setErr(null);
    try {
      const ids = rows.filter((f: any) => f.validation_status !== "dismissed").map((f: any) => f.id);
      const r = await api.post<any>("/roadmap/generate", { finding_ids: ids });
      setMsg(r.proposal ? `Drafted ${r.proposal.operations.filter((o: any) => o.kind === "create_entity").length} initiatives as TO-BE proposals. Review and approve them in the roadmap.` : r.message);
      bump();
    } catch (e: any) { setErr(e.message); }
  }

  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  const count = (c: string) => (data?.findings ?? []).filter((f: any) => f.classification === c).length;

  return (
    <div>
      <PageHeader title="Gap Analysis" subtitle="Evidence-based findings — each one cites the records it is derived from"
        actions={can("analysis.run") && <button className="btn-primary" onClick={generate} disabled={!rows.length}><Map size={15} />Draft roadmap from {cls || domain || sev ? "filtered" : "all"} findings</button>} />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        {CLASSES.map((c) => <button key={c} className="text-left" onClick={() => setCls(cls === c ? "" : c)}><Stat label={human(c)} value={count(c)} hint={cls === c ? "filter active" : undefined} /></button>)}
      </div>
      {msg && <div className="mt-4 flex items-center justify-between rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-sm text-slate-200">{msg}<button className="text-accent-300" onClick={() => nav("/roadmap")}>Open roadmap →</button></div>}
      <div className="mt-4"><ErrorNote error={err} /></div>
      <Card pad={false} className="mt-4">
        <div className="flex flex-wrap items-center gap-2 border-b border-white/[0.06] px-4 py-3">
          <select className="input !w-48 !py-1.5 text-xs" value={cls} onChange={(e) => setCls(e.target.value)} aria-label="Classification"><option value="">All classifications</option>{CLASSES.map((c) => <option key={c} value={c}>{human(c)}</option>)}</select>
          <select className="input !w-40 !py-1.5 text-xs" value={domain} onChange={(e) => setDomain(e.target.value)} aria-label="Domain"><option value="">All domains</option>{domains.map((d) => <option key={d} value={d}>{human(d)}</option>)}</select>
          <select className="input !w-36 !py-1.5 text-xs" value={sev} onChange={(e) => setSev(e.target.value)} aria-label="Severity"><option value="">Any severity</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select>
          <span className="ml-auto text-xs text-slate-500">{rows.length} findings</span>
        </div>
        {!rows.length ? <div className="p-6"><Empty title="No findings">Findings are recomputed whenever the repository changes.</Empty></div> : (
          <ul className="divide-y divide-white/5">
            {rows.map((f: any) => (
              <li key={f.id} className="px-4 py-3.5">
                <div className="flex flex-wrap items-start gap-2">
                  <SeverityBadge s={f.severity} />
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-medium text-slate-100">{f.title}</div>
                    <p className="mt-0.5 text-xs text-slate-400">{f.explanation}</p>
                    {f.recommendation && <p className="mt-1 text-xs text-slate-300"><span className="text-slate-500">Recommendation: </span>{f.recommendation}</p>}
                    <div className="mt-1.5 flex flex-wrap items-center gap-1">
                      {(f.evidence.length > 0 || f.objective) && <span className="text-[11px] text-slate-500">{f.evidence.length ? "Evidence:" : "Related:"}</span>}
                      {f.evidence.map((e: any) => (
                        <button key={e.id} className={`chip text-slate-300 hover:text-white ${e.status === "verified" ? "border-white/15" : "border-dashed border-white/20"}`} onClick={() => openEntity(e.id)} title={e.status}>{e.name}</button>
                      ))}
                      {f.objective && <span className="chip border-violet-300/30 text-violet-200">Objective: {f.objective.name}</span>}
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1.5">
                    <ClassBadge c={f.classification} />
                    <span className="text-[11px] text-slate-500">{human(f.domain)} · confidence {pct(f.confidence)}</span>
                    <span className={`text-[11px] ${f.validation_status === "validated" ? "text-emerald-300" : f.validation_status === "dismissed" ? "text-rose-300" : "text-slate-500"}`}>{human(f.validation_status)}</span>
                    {can("analysis.run") && (
                      <div className="flex gap-1">
                        <button className="btn-ok !px-2 !py-0.5 text-[11px]" onClick={() => decide(f.id, "validate")}><Check size={12} />Validate</button>
                        <button className="btn-danger !px-2 !py-0.5 text-[11px]" onClick={() => decide(f.id, "dismiss")}><X size={12} />Dismiss</button>
                      </div>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
