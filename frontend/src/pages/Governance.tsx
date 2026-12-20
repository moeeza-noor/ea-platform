import { Camera } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Card, Empty, ErrorNote, Loading, PageHeader, Tabs, fmtDate, human } from "../components/ui";
import { ProposalCard } from "./proposals";
import { SnapshotCompare } from "./Analysis";

export function GovernancePage() {
  const { can, bump } = useSession();
  const [tab, setTab] = useState("queue");
  return (
    <div>
      <PageHeader title="Governance" subtitle="Approval workflows, audit trail and architecture baselines" />
      <div className="mb-5">
        <Tabs value={tab} onChange={setTab} tabs={[
          { key: "queue", label: "Approval queue" }, { key: "history", label: "Decided proposals" },
          ...(can("audit.read") ? [{ key: "audit", label: "Audit log" }] : []), { key: "snapshots", label: "Baselines" },
        ]} />
      </div>
      {tab === "queue" && <Queue status="open" onChange={bump} />}
      {tab === "history" && <Queue status="" onChange={bump} decided />}
      {tab === "audit" && <AuditLog />}
      {tab === "snapshots" && <Snapshots />}
    </div>
  );
}

function Queue({ status, decided, onChange }: { status: string; decided?: boolean; onChange: () => void }) {
  const { data, error, loading, reload } = useApi<any[]>("/proposals", { status, limit: 200 });
  if (error) return <ErrorNote error={error} />;
  if (loading && !data) return <Loading />;
  const rows = (data ?? []).filter((p) => !decided || !["pending", "partially_approved"].includes(p.status));
  if (!rows.length) return <Empty title={decided ? "No decided proposals yet" : "Nothing awaiting review"}>Agent conversations, imports and document uploads create proposals. New records are applied as unverified drafts; changes to verified records wait here for approval.</Empty>;
  return <div className="space-y-3">{rows.map((p) => <ProposalCard key={p.id} data={p} compact={decided} onDecided={() => { reload(); onChange(); }} />)}</div>;
}

function AuditLog() {
  const [actor, setActor] = useState("");
  const { data, error, loading } = useApi<any[]>("/audit", { limit: 500, actor_type: actor });
  return (
    <Card pad={false} title="Audit trail" actions={
      <select className="input !w-40 !py-1 text-xs" value={actor} onChange={(e) => setActor(e.target.value)} aria-label="Actor filter">
        <option value="">All actors</option><option value="user">People</option><option value="agent">Agents</option><option value="system">System</option>
      </select>}>
      <ErrorNote error={error} />
      {loading && !data ? <Loading /> : (
        <table className="table-x">
          <thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Summary</th></tr></thead>
          <tbody>
            {data?.map((a) => (
              <tr key={a.id}>
                <td className="whitespace-nowrap text-slate-400">{fmtDate(a.created_at)}</td>
                <td><span className="text-slate-200">{a.actor_label || human(a.actor_type)}</span> <span className="text-[11px] text-slate-500">{a.actor_type}</span></td>
                <td className="whitespace-nowrap font-mono text-[11px] text-slate-400">{a.action}</td>
                <td className="text-slate-300">{a.summary}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function Snapshots() {
  const { can } = useSession();
  const { data, reload } = useApi<any[]>("/snapshots");
  const [label, setLabel] = useState("");
  const [error, setError] = useState<string | null>(null);
  async function create() {
    try { await api.post("/snapshots", { label }); setLabel(""); reload(); } catch (e: any) { setError(e.message); }
  }
  return (
    <div className="grid gap-6 xl:grid-cols-3">
      <Card title="Baselines">
        {can("repo.write") && (
          <form className="mb-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (label.trim()) create(); }}>
            <input className="input" placeholder="e.g. Q1 baseline" value={label} onChange={(e) => setLabel(e.target.value)} />
            <button className="btn-primary" disabled={!label.trim()}><Camera size={14} />Capture</button>
          </form>
        )}
        <ErrorNote error={error} />
        {!data?.length ? <p className="text-sm text-slate-500">No baselines captured yet.</p> : (
          <ul className="divide-y divide-white/5 text-sm">
            {data.map((s) => <li key={s.id} className="py-2"><div className="text-slate-200">{s.label}</div><div className="text-xs text-slate-500">{fmtDate(s.created_at)} · {s.entities} records</div></li>)}
          </ul>
        )}
      </Card>
      <div className="xl:col-span-2"><SnapshotCompare snapshots={data ?? []} /></div>
    </div>
  );
}
