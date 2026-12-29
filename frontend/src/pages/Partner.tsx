import { useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Card, Empty, ErrorNote, Loading, PageHeader, Stat, fmtDate, human, fmtDay } from "../components/ui";
import { Field } from "./Auth";

/** Partner portal: commercial relationship only. Partners never see customer architecture data. */
export function PartnerPage() {
  const { meta } = useSession();
  const { data, error, loading, reload } = useApi<any>("/partners/me");
  const [reg, setReg] = useState({ name: "", kind: "consulting", region: "" });
  const [cust, setCust] = useState({ organization: "", owner_email: "", owner_name: "", plan_code: "starter_monthly", industry: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = async (fn: () => Promise<any>, ok: (r: any) => string) => {
    setErr(null); setMsg(null);
    try { setMsg(ok(await fn())); reload(); } catch (e: any) { setErr(e.message); }
  };

  if (loading && !data && !error) return <Loading />;
  if (!data) {
    return (
      <div>
        <PageHeader title="Partner Portal" subtitle="Consulting firms, resellers and independent architects" />
        <Card title="Become a partner" className="max-w-xl">
          <p className="mb-4 text-sm text-slate-400">Partners refer or resell subscriptions and earn commission. Partner accounts manage commercial relationships only — they never gain access to customer architecture data. Customers can separately grant time-limited access to named people.</p>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => api.post("/partners/register", reg), () => "Registration submitted. The platform team will review it."); }}>
            <Field label="Organisation name"><input className="input" required minLength={2} value={reg.name} onChange={(e) => setReg({ ...reg, name: e.target.value })} /></Field>
            <Field label="Partner type"><select className="input" value={reg.kind} onChange={(e) => setReg({ ...reg, kind: e.target.value })}>{["consulting", "reseller", "independent", "advisory"].map((k) => <option key={k} value={k}>{human(k)}</option>)}</select></Field>
            <Field label="Region"><input className="input" value={reg.region} onChange={(e) => setReg({ ...reg, region: e.target.value })} /></Field>
            <ErrorNote error={err} />{msg && <p className="text-sm text-emerald-300">{msg}</p>}
            <button className="btn-primary">Register</button>
          </form>
        </Card>
      </div>
    );
  }
  const p = data.partner;
  const refLink = `${window.location.origin}/?ref=${p.referral_code}`;
  return (
    <div>
      <PageHeader title="Partner Portal" subtitle={`${p.name} · ${human(p.kind)} partner · ${human(p.status)}`} />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Customers" value={data.customers.length} />
        <Stat label="Commission rate" value={`${p.commission_pct}%`} />
        <Stat label="Customer discount" value={`${p.discount_pct}%`} />
        <Stat label="Commission earned" value={data.commission_earned.toLocaleString()} hint="on paid invoices" />
      </div>
      <Card title="Referral link" className="mt-6">
        <div className="flex items-center gap-2"><input className="input font-mono text-xs" readOnly value={refLink} onFocus={(e) => e.target.select()} aria-label="Referral link" />
          <button className="btn-ghost" onClick={() => navigator.clipboard?.writeText(refLink)}>Copy</button></div>
      </Card>
      {msg && <div className="mt-4 rounded-lg border border-emerald-400/30 bg-emerald-400/10 px-3 py-2 text-sm text-emerald-100">{msg}</div>}
      <div className="mt-4"><ErrorNote error={err} /></div>
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card title="Customers" pad={false} className="xl:col-span-2">
          {!data.customers.length ? <div className="p-5"><Empty title="No customers yet" /></div> : (
            <table className="table-x"><thead><tr><th>Customer</th><th>Plan</th><th>Subscription</th><th>Renews</th><th>Paid revenue</th></tr></thead>
              <tbody>{data.customers.map((c: any) => (
                <tr key={c.tenant_id}><td className="text-slate-100">{c.name}<div className="text-[11px] text-slate-500">{human(c.relationship)}</div></td><td>{c.plan ?? "—"}</td><td>{human(c.subscription_status)}</td>
                  <td className="text-slate-400">{c.renews_at ? fmtDay(c.renews_at) : "—"}</td><td className="tabular-nums">{c.paid_revenue.toFixed(2)}</td></tr>
              ))}</tbody></table>
          )}
        </Card>
        <Card title="Provision a customer workspace">
          {p.status !== "active" ? <p className="text-sm text-slate-400">Available once your partner account is approved.</p> : (
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => api.post("/partners/customers", { ...cust, industry: cust.industry || null }), (r) => r.owner_temporary_password ? `Workspace created. Owner temporary password: ${r.owner_temporary_password}` : "Workspace created for an existing user."); }}>
              <Field label="Organisation"><input className="input" required value={cust.organization} onChange={(e) => setCust({ ...cust, organization: e.target.value })} /></Field>
              <Field label="Owner email"><input className="input" type="email" required value={cust.owner_email} onChange={(e) => setCust({ ...cust, owner_email: e.target.value })} /></Field>
              <Field label="Owner name"><input className="input" required value={cust.owner_name} onChange={(e) => setCust({ ...cust, owner_name: e.target.value })} /></Field>
              <Field label="Plan"><select className="input" value={cust.plan_code} onChange={(e) => setCust({ ...cust, plan_code: e.target.value })}>
                {["starter_monthly", "professional_monthly", "professional_annual", "enterprise_annual"].map((c) => <option key={c} value={c}>{human(c)}</option>)}</select></Field>
              <Field label="Industry"><select className="input" value={cust.industry} onChange={(e) => setCust({ ...cust, industry: e.target.value })}>
                <option value="">—</option>{meta?.industries.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}</select></Field>
              <p className="text-[11px] text-slate-500">You will not be added to the customer workspace.</p>
              <button className="btn-primary">Create workspace</button>
            </form>
          )}
        </Card>
      </div>
    </div>
  );
}
