import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Card, Empty, ErrorNote, Loading, PageHeader, Stat, Tabs, fmtDate, human, fmtDay } from "../components/ui";
import { Field } from "./Auth";

/** Operator console (SaaS only). Commercial and operational data — no customer architecture content. */
export function PlatformPage() {
  const { session } = useSession();
  const [tab, setTab] = useState("tenants");
  if (!session?.user.is_platform_admin) return <Empty title="Not available" />;
  return (
    <div>
      <PageHeader title="Platform Console" subtitle="Operator view of tenants, subscriptions, usage and partners. Customer architecture data is not shown here." />
      <div className="mb-5"><Tabs value={tab} onChange={setTab} tabs={[
        { key: "tenants", label: "Tenants" }, { key: "invoices", label: "Invoices" }, { key: "partners", label: "Partners" },
        { key: "consultants", label: "Consultants" }, { key: "health", label: "System health" },
      ]} /></div>
      {tab === "tenants" && <Tenants />}
      {tab === "invoices" && <Invoices />}
      {tab === "partners" && <Partners />}
      {tab === "consultants" && <Consultants />}
      {tab === "health" && <Health />}
    </div>
  );
}

function useRun(reload: () => void) {
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = async (fn: () => Promise<any>, ok?: (r: any) => string) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (ok) setMsg(ok(r)); reload(); } catch (e: any) { setErr(e.message); }
  };
  return { msg, err, run };
}

function Tenants() {
  const { data, error, reload } = useApi<any>("/platform/overview");
  const { data: plans } = useApi<any[]>("/platform/plans");
  const { msg, err, run } = useRun(reload);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  const t = data.totals;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4 xl:grid-cols-7">
        <Stat label="Tenants" value={t.tenants} /><Stat label="Active" value={t.active} /><Stat label="Users" value={t.users} />
        <Stat label="Revenue (paid)" value={t.revenue.toLocaleString()} /><Stat label="Outstanding" value={t.outstanding.toLocaleString()} tone={t.outstanding ? "warn" : undefined} />
        <Stat label="Credits consumed" value={t.credits_consumed} /><Stat label="LLM tokens" value={t.tokens.toLocaleString()} />
      </div>
      <div className="flex justify-end"><button className="btn-ghost" onClick={() => run(() => api.post("/platform/renewals/run"), (r) => `Renewals processed: ${JSON.stringify(r)}`)}><RefreshCw size={14} />Run renewals now</button></div>
      {msg && <div className="rounded-lg border border-emerald-400/30 bg-emerald-400/10 px-3 py-2 text-sm text-emerald-100">{msg}</div>}
      <ErrorNote error={err} />
      <Card pad={false}>
        <table className="table-x">
          <thead><tr><th>Tenant</th><th>Status</th><th>Plan</th><th>Renews</th><th>Users</th><th>Records</th><th>Credits</th><th>Used</th><th>Actions</th></tr></thead>
          <tbody>{data.tenants.map((x: any) => (
            <tr key={x.id}>
              <td><div className="text-slate-100">{x.name}</div><div className="text-[11px] text-slate-500">{human(x.industry)} · since {fmtDay(x.created_at)}</div></td>
              <td>
                <select className="input !w-28 !py-1 text-xs" value={x.status} onChange={(e) => run(() => api.post(`/platform/tenants/${x.id}/status`, { status: e.target.value }))} aria-label="Status">
                  {["active", "read_only", "suspended", "closed"].map((s) => <option key={s} value={s}>{human(s)}</option>)}
                </select>
              </td>
              <td>
                <select className="input !w-40 !py-1 text-xs" value={plans?.find((p) => p.name === x.plan)?.code ?? ""} onChange={(e) => run(() => api.post(`/platform/tenants/${x.id}/plan`, { plan_code: e.target.value }))} aria-label="Plan">
                  <option value="" disabled>{x.plan ?? "—"}</option>
                  {plans?.filter((p) => p.billing_model !== "credit_pack").map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
                </select>
                <div className="text-[11px] text-slate-500">{human(x.subscription_status)}</div>
              </td>
              <td className="text-slate-400">{x.renews_at ? fmtDay(x.renews_at) : "—"}</td>
              <td className="tabular-nums">{x.users}</td><td className="tabular-nums">{x.records}</td>
              <td className="tabular-nums">{x.credit_balance}</td><td className="tabular-nums text-slate-400">{x.usage?.credits ?? 0}</td>
              <td><button className="btn-ghost !py-0.5 text-xs" onClick={() => {
                const v = prompt("Credit adjustment (e.g. 100 or -50)"); if (!v) return;
                const reason = prompt("Reason") || "Operator adjustment";
                run(() => api.post(`/platform/tenants/${x.id}/credits`, { delta: Number(v), reason }), () => "Credits adjusted.");
              }}>Credits…</button></td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
    </div>
  );
}

function Invoices() {
  const { data, error, reload } = useApi<any[]>("/platform/invoices");
  const { err, run } = useRun(reload);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  return (
    <Card pad={false}>
      <ErrorNote error={err} />
      {!data.length ? <div className="p-5"><Empty title="No invoices" /></div> : (
        <table className="table-x"><thead><tr><th>Number</th><th>Tenant</th><th>Description</th><th>Amount</th><th>Status</th><th>Date</th><th /></tr></thead>
          <tbody>{data.map((i: any) => (
            <tr key={i.id}><td className="font-mono text-xs">{i.number}</td><td>{i.tenant}</td><td className="text-slate-400">{i.description}</td>
              <td className="tabular-nums">{i.currency} {Number(i.amount).toFixed(2)}</td><td>{human(i.status)}</td><td className="text-slate-500">{fmtDate(i.created_at)}</td>
              <td>{i.status === "open" && <button className="btn-ok !py-0.5 text-xs" onClick={() => run(() => api.post(`/platform/invoices/${i.id}/paid`))}>Mark paid</button>}</td></tr>
          ))}</tbody></table>
      )}
    </Card>
  );
}

function Partners() {
  const { data, error, reload } = useApi<any[]>("/platform/partners");
  const { err, run } = useRun(reload);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  return (
    <Card pad={false}>
      <ErrorNote error={err} />
      {!data.length ? <div className="p-5"><Empty title="No partner registrations yet" /></div> : (
        <table className="table-x"><thead><tr><th>Partner</th><th>Type</th><th>Region</th><th>Customers</th><th>Referral</th><th>Commission %</th><th>Discount %</th><th>Status</th></tr></thead>
          <tbody>{data.map((p: any) => (
            <tr key={p.id}><td className="text-slate-100">{p.name}</td><td>{human(p.kind)}</td><td>{p.region || "—"}</td><td className="tabular-nums">{p.customers}</td><td className="font-mono text-xs">{p.referral_code}</td>
              <td><input className="input !w-20 !py-0.5 text-xs" type="number" defaultValue={p.commission_pct} onBlur={(e) => Number(e.target.value) !== p.commission_pct && run(() => api.patch(`/platform/partners/${p.id}`, { commission_pct: Number(e.target.value) }))} aria-label="Commission" /></td>
              <td><input className="input !w-20 !py-0.5 text-xs" type="number" defaultValue={p.discount_pct} onBlur={(e) => Number(e.target.value) !== p.discount_pct && run(() => api.patch(`/platform/partners/${p.id}`, { discount_pct: Number(e.target.value) }))} aria-label="Discount" /></td>
              <td><select className="input !w-28 !py-1 text-xs" value={p.status} onChange={(e) => run(() => api.patch(`/platform/partners/${p.id}`, { status: e.target.value }))} aria-label="Status">
                {["pending", "active", "suspended"].map((s) => <option key={s} value={s}>{s}</option>)}</select></td></tr>
          ))}</tbody></table>
      )}
    </Card>
  );
}

function Consultants() {
  const [form, setForm] = useState({ email: "", full_name: "" });
  const { msg, err, run } = useRun(() => undefined);
  return (
    <Card title="Register an expert consultant" className="max-w-xl">
      <p className="mb-4 text-sm text-slate-400">Consultants gain no customer access by registration. Each customer must grant time-limited access from their own Administration page.</p>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => api.post("/platform/consultants", form), (r) => r.temporary_password ? `Consultant created. Temporary password: ${r.temporary_password}` : "Existing user marked as consultant."); }}>
        <Field label="Email"><input className="input" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="Full name"><input className="input" required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
        <ErrorNote error={err} />{msg && <p className="text-sm text-emerald-300">{msg}</p>}
        <button className="btn-primary">Register consultant</button>
      </form>
    </Card>
  );
}

function Health() {
  const { data, error } = useApi<any>("/platform/health");
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  return (
    <Card title="System health" className="max-w-xl">
      <dl className="grid grid-cols-2 gap-2 text-sm">
        <dt className="text-slate-500">Database</dt><dd className={data.database === "ok" ? "text-emerald-300" : "text-rose-300"}>{data.database}</dd>
        <dt className="text-slate-500">Uptime</dt><dd>{Math.round(data.uptime_seconds / 60)} min</dd>
        <dt className="text-slate-500">AI provider</dt><dd>{data.llm.provider}{data.llm.model ? ` · ${data.llm.model}` : ""}{data.llm.error ? <span className="text-rose-300"> · {data.llm.error}</span> : ""}</dd>
        <dt className="text-slate-500">Profile</dt><dd>{data.profile} · {data.environment}</dd>
      </dl>
    </Card>
  );
}
