import { Check, ShieldCheck, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useSession } from "../lib/session";
import { ErrorNote, fmtDate, human } from "../components/ui";

const DECISION_STYLE: Record<string, string> = {
  applied_as_draft: "text-amber-200", pending: "text-sky-200", applied: "text-emerald-300", rejected: "text-rose-300", failed: "text-rose-300",
};
const DECISION_LABEL: Record<string, string> = {
  applied_as_draft: "draft · unverified", pending: "awaiting approval", applied: "approved", rejected: "rejected", failed: "failed",
};

/** A change proposal with per-operation approve / reject (human-in-the-loop). */
export function ProposalCard({ id, data, compact, onDecided }: { id?: string; data?: any; compact?: boolean; onDecided?: () => void }) {
  const { can, openEntity } = useSession();
  const [p, setP] = useState<any>(data ?? null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(!compact);

  useEffect(() => {
    if (data) setP(data);
    else if (id) api.get(`/proposals/${id}`).then(setP).catch((e) => setError(e.message));
  }, [id, data]);

  if (error) return <ErrorNote error={error} />;
  if (!p) return null;
  const open = p.operations.filter((o: any) => o.decision === "pending" || o.decision === "applied_as_draft");

  async function decide(body: any) {
    setBusy(true);
    setError(null);
    try {
      setP(await api.post(`/proposals/${p.id}/decide`, body));
      onDecided?.();
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  const entityId = (o: any) => o.result?.entity_id || o.entity_id;
  return (
    <div className="rounded-xl border border-white/10 bg-ink-900/60">
      <div className="border-b border-white/[0.06] px-3.5 py-2.5">
        <div className="flex items-start gap-2">
          <ShieldCheck size={15} className="mt-0.5 shrink-0 text-accent-300" />
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium text-slate-100" title={p.title}>{p.title}</div>
            <div className="text-[11px] text-slate-500">{human(p.origin)} · {fmtDate(p.created_at)} · {human(p.status)} · {p.operations.length} changes</div>
          </div>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5 pl-6">
          {open.length > 0 && can("repo.approve") && (
            <>
              <button className="btn-ok !py-1 text-xs" disabled={busy} onClick={() => decide({ all: "approve" })}><Check size={13} />Approve all ({open.length})</button>
              <button className="btn-danger !py-1 text-xs" disabled={busy} onClick={() => decide({ all: "reject" })}><X size={13} />Reject all</button>
            </>
          )}
          {compact && <button className="ml-auto text-xs text-slate-400 hover:text-white" onClick={() => setExpanded(!expanded)}>{expanded ? "Hide changes" : "Review changes"}</button>}
        </div>
      </div>
      {expanded && (
        <ul className="divide-y divide-white/[0.04]">
          {p.operations.map((o: any) => (
            <li key={o.id} className="flex items-center gap-2 px-3.5 py-2 text-xs">
              <button className="min-w-0 flex-1 truncate text-left text-slate-200 hover:text-white disabled:cursor-default" disabled={!entityId(o)}
                onClick={() => entityId(o) && openEntity(entityId(o))} title={o.label}>
                {o.label || human(o.kind)}
                {o.requires_approval && <span className="ml-2 text-[10px] uppercase tracking-wide text-sky-300">needs approval</span>}
              </button>
              <span className={`shrink-0 ${DECISION_STYLE[o.decision] ?? "text-slate-400"}`}>{DECISION_LABEL[o.decision] ?? o.decision}</span>
              {(o.decision === "pending" || o.decision === "applied_as_draft") && can("repo.approve") && (
                <span className="flex shrink-0 gap-1">
                  <button className="rounded p-1 text-emerald-300 hover:bg-emerald-400/10" disabled={busy} onClick={() => decide({ decisions: { [o.id]: "approve" } })} aria-label="Approve" title={o.decision === "pending" ? "Approve and apply" : "Verify"}><Check size={13} /></button>
                  <button className="rounded p-1 text-rose-300 hover:bg-rose-400/10" disabled={busy} onClick={() => decide({ decisions: { [o.id]: "reject" } })} aria-label="Reject" title="Reject"><X size={13} /></button>
                </span>
              )}
              {o.error && <span className="text-rose-300" title={o.error}>!</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
