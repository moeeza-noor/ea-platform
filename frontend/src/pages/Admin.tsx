import { Download, KeyRound, Trash2, UserPlus } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Card, Empty, ErrorNote, Loading, PageHeader, Stat, Tabs, fmtDate, human, fmtDay } from "../components/ui";
import { Field } from "./Auth";
import { AccountSecurity } from "../components/AccountSecurity";

export function AdminPage() {
  const { session, can } = useSession();
  const saas = session?.deployment.profile === "saas";
  const tabs = [
    { key: "workspace", label: "Workspace" },
    ...(can("users.manage") ? [{ key: "users", label: "Users & access" }] : []),
    ...(saas && can("billing.read") ? [{ key: "billing", label: "Subscription & credits" }] : []),
    ...(!saas ? [{ key: "license", label: "Licence" }] : []),
    { key: "account", label: "My account & security" },
  ];
  const [tab, setTab] = useState("workspace");
  return (
    <div>
      <PageHeader title="Administration" subtitle={`${session?.current_workspace?.name} · ${saas ? "cloud workspace" : "dedicated deployment"}`} />
      <div className="mb-5"><Tabs value={tab} onChange={setTab} tabs={tabs} /></div>
      {tab === "workspace" && <WorkspaceTab />}
      {tab === "users" && <UsersTab />}
      {tab === "billing" && <BillingTab />}
      {tab === "license" && <LicenseTab />}
      {tab === "account" && <AccountTab />}
    </div>
  );
}

function WorkspaceTab() {
  const { can, meta, session, setSession } = useSession();
  const { data, reload } = useApi<any>("/admin/workspace");
  const [form, setForm] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  if (!data) return <Loading />;
  const f = form ?? { name: data.name, industry: data.industry ?? "", llm: data.settings?.llm?.provider ?? "default" };

  async function save() {
    setErr(null);
    try {
      await api.patch("/admin/workspace", { name: f.name, industry: f.industry, llm: { provider: f.llm } });
      setMsg("Saved.");
      reload();
      const me = await api.get<any>("/auth/me");
      setSession({ ...session!, ...me });
    } catch (e: any) { setErr(e.message); }
  }
  const editable = can("workspace.manage");
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card title="Workspace settings">
        <div className="space-y-4">
          <Field label="Organisation name"><input className="input" disabled={!editable} value={f.name} onChange={(e) => setForm({ ...f, name: e.target.value })} /></Field>
          <Field label="Industry" hint="Selects the industry reference model used for capability benchmarks and discovery questions.">
            <select className="input" disabled={!editable} value={f.industry} onChange={(e) => setForm({ ...f, industry: e.target.value })}>
              <option value="">Not set</option>{meta?.industries.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}
            </select>
          </Field>
          <Field label="AI model for this workspace" hint="Within the limits of the deployment policy. Choosing ‘no model’ uses only the built-in deterministic engine; no content leaves the platform.">
            <select className="input" disabled={!editable} value={f.llm} onChange={(e) => setForm({ ...f, llm: e.target.value })}>
              <option value="default">Deployment default ({session?.deployment.llm_provider})</option>
              <option value="none">No model — deterministic engine only</option>
              <option value="openai_compatible">Local / self-hosted model (OpenAI-compatible)</option>
              {session?.deployment.profile === "saas" && <option value="anthropic">Cloud model provider</option>}
            </select>
          </Field>
          <ErrorNote error={err} />
          {msg && <p className="text-sm text-emerald-300">{msg}</p>}
          {editable && <button className="btn-primary" onClick={save}>Save</button>}
        </div>
      </Card>
      <Card title="Data ownership & export">
        <p className="text-sm text-slate-400">Your architecture data belongs to you. A complete export (repository, relationships, versions, proposals, conversations, audit log and uploaded documents) is available at any time — including when the workspace is read-only.</p>
        <dl className="mt-4 grid grid-cols-2 gap-2 text-sm">
          <dt className="text-slate-500">Workspace ID</dt><dd className="font-mono text-xs text-slate-300">{data.id}</dd>
          <dt className="text-slate-500">Status</dt><dd className="text-slate-300">{human(data.status)}</dd>
          <dt className="text-slate-500">Your role</dt><dd className="text-slate-300">{data.your_role}</dd>
        </dl>
        {can("data.export") && <button className="btn-ghost mt-4" onClick={() => api.download("/admin/export")}><Download size={15} />Download full export (.zip)</button>}
      </Card>
      {can("users.manage") && <SecurityPolicyCard />}
      {data.your_role === "owner" && <ClosureCard workspace={data} onChange={reload} />}
    </div>
  );
}

function SecurityPolicyCard() {
  const { can, session } = useSession();
  const { data, reload } = useApi<any>("/admin/workspace/security");
  const [err, setErr] = useState<string | null>(null);
  if (!data) return <Card title="Security"><Loading /></Card>;
  const without = data.members.filter((m: any) => !m.mfa_enabled && !m.sso);
  async function toggle(v: boolean) {
    setErr(null);
    try { await api.patch("/admin/workspace", { require_mfa: v }); reload(); } catch (e: any) { setErr(e.message); }
  }
  return (
    <Card title="Security">
      <dl className="grid grid-cols-2 gap-2 text-sm">
        <dt className="text-slate-500">Two-step verification</dt>
        <dd className="text-slate-300">{data.require_mfa ? "Required for everyone" : "Optional"}</dd>
        <dt className="text-slate-500">Members without it</dt>
        <dd className="text-slate-300">{without.length === 0 ? "None" : without.map((m: any) => m.email).join(", ")}</dd>
        <dt className="text-slate-500">Uploaded files</dt>
        <dd className="text-slate-300">Encrypted at rest ({data.encryption.files})</dd>
      </dl>
      <p className="mt-3 text-xs text-slate-500">When required, members without two-step verification can sign in only to set it up. Single sign-on sessions count when your identity provider enforces MFA.</p>
      <ErrorNote error={err} />
      {can("workspace.manage") && (
        data.require_mfa
          ? <button className="btn-ghost mt-4" onClick={() => toggle(false)}>Stop requiring two-step verification</button>
          : <button className="btn-primary mt-4" disabled={!session?.session?.mfa} onClick={() => toggle(true)}
                    title={session?.session?.mfa ? "" : "Sign in with two-step verification first"}>Require two-step verification</button>
      )}
      {can("workspace.manage") && !data.require_mfa && !session?.session?.mfa && (
        <p className="mt-2 text-xs text-slate-500">Turn it on for your own account (My account & security) and sign in with it first.</p>
      )}
    </Card>
  );
}

function ClosureCard({ workspace, onChange }: { workspace: any; onChange: () => void }) {
  const { session, setSession } = useSession();
  const [confirm, setConfirm] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const closure = workspace.settings?.closure;
  async function refresh() {
    onChange();
    setSession({ ...session!, ...(await api.get<any>("/auth/me")) });
  }
  if (workspace.status === "pending_deletion" && closure) {
    return (
      <Card title="Workspace closed">
        <p className="text-sm text-slate-300">All data in this workspace will be permanently deleted after <span className="font-medium text-white">{fmtDay(closure.purge_after)}</span>.
          Until then it is read-only and you can download the full export.</p>
        <p className="mt-2 text-xs text-slate-500">Requested by {closure.requested_by} on {fmtDate(closure.requested_at)}. Deletion covers the repository, conversations, documents, search index, audit log and the workspace's encryption key; a deletion record is kept as evidence.</p>
        <ErrorNote error={err} />
        <button className="btn-primary mt-4" onClick={async () => {
          try { await api.post("/admin/workspace/reopen"); await refresh(); } catch (e: any) { setErr(e.message); }
        }}>Reopen workspace</button>
      </Card>
    );
  }
  return (
    <Card title="Close workspace">
      <p className="text-sm text-slate-400">Closing makes the workspace read-only. After the retention period every record, document and conversation in it is permanently deleted. Download the export first if you need the data.</p>
      <div className="mt-4 space-y-3">
        <Field label={`Type the workspace ID to confirm: ${workspace.slug}`}><input className="input font-mono" value={confirm} onChange={(e) => setConfirm(e.target.value)} /></Field>
        {session?.user.has_password && <Field label="Your password"><input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>}
        <ErrorNote error={err} />
        <button className="btn-ghost text-rose-300" disabled={confirm !== workspace.slug} onClick={async () => {
          setErr(null);
          try { await api.post("/admin/workspace/close", { confirm_slug: confirm, password }); setConfirm(""); setPassword(""); await refresh(); }
          catch (e: any) { setErr(e.message); }
        }}><Trash2 size={15} />Close and schedule deletion</button>
      </div>
    </Card>
  );
}

function UsersTab() {
  const { can, session } = useSession();
  const { data, error, reload } = useApi<any>("/admin/users");
  const [invite, setInvite] = useState({ email: "", full_name: "", role: "contributor" });
  const [grant, setGrant] = useState({ consultant_email: "", role: "architect", days: 14, reason: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const run = async (fn: () => Promise<any>, ok?: (r: any) => string) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (ok) setMsg(ok(r)); reload(); } catch (e: any) { setErr(e.message); }
  };
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  return (
    <div className="space-y-6">
      {msg && <div className="rounded-lg border border-emerald-400/30 bg-emerald-400/10 px-3 py-2 text-sm text-emerald-100">{msg}</div>}
      <ErrorNote error={err} />
      <Card title="Members" pad={false}>
        <table className="table-x">
          <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Last sign-in</th><th /></tr></thead>
          <tbody>{data.members.map((m: any) => (
            <tr key={m.membership_id}>
              <td className="text-slate-100">{m.full_name}</td><td className="text-slate-400">{m.email}</td>
              <td>
                <select className="input !w-36 !py-1 text-xs" value={m.role} disabled={m.user_id === session?.user.id}
                  onChange={(e) => run(() => api.patch(`/admin/users/${m.membership_id}`, { role: e.target.value }))} aria-label="Role">
                  {data.roles.map((r: string) => <option key={r} value={r}>{r}</option>)}
                </select>
              </td>
              <td className="text-slate-500">{fmtDate(m.last_login_at)}</td>
              <td className="text-right">{m.user_id !== session?.user.id && m.role !== "owner" && (
                <button className="rounded p-1 text-slate-500 hover:text-rose-300" aria-label="Remove member" onClick={() => confirm(`Remove ${m.email}?`) && run(() => api.del(`/admin/users/${m.membership_id}`))}><Trash2 size={14} /></button>
              )}</td>
            </tr>
          ))}</tbody>
        </table>
        <form className="flex flex-wrap items-end gap-2 border-t border-white/[0.06] p-4" onSubmit={(e) => { e.preventDefault(); run(() => api.post("/admin/users", invite), (r) => r.temporary_password ? `User created. Temporary password: ${r.temporary_password} — share it through a secure channel.` : "Existing user added to the workspace."); setInvite({ ...invite, email: "", full_name: "" }); }}>
          <Field label="Email"><input className="input !w-64" type="email" required value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} /></Field>
          <Field label="Name"><input className="input !w-48" value={invite.full_name} onChange={(e) => setInvite({ ...invite, full_name: e.target.value })} /></Field>
          <Field label="Role"><select className="input !w-36" value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}>{data.roles.map((r: string) => <option key={r} value={r}>{r}</option>)}</select></Field>
          <button className="btn-primary"><UserPlus size={15} />Add member</button>
        </form>
      </Card>
      {can("consultants.manage") && (
        <Card title="Expert consultant access" pad={false}>
          <p className="px-4 pt-4 text-sm text-slate-400">Platform architecture consultants can only see this workspace with your explicit, time-limited authorisation. Every action they take is audited and attributed to them.</p>
          {data.consultant_grants.length > 0 && (
            <table className="table-x mt-3">
              <thead><tr><th>Consultant</th><th>Role</th><th>Reason</th><th>Expires</th><th /></tr></thead>
              <tbody>{data.consultant_grants.map((g: any) => (
                <tr key={g.id} className={g.revoked ? "opacity-50" : ""}>
                  <td className="text-slate-100">{g.full_name} <span className="text-slate-500">{g.email}</span></td><td>{g.role}</td><td className="text-slate-400">{g.reason}</td>
                  <td className="text-slate-400">{g.revoked ? "revoked" : fmtDate(g.expires_at)}</td>
                  <td className="text-right">{!g.revoked && <button className="btn-danger !py-0.5 text-xs" onClick={() => run(() => api.del(`/admin/consultants/${g.id}`), () => "Access revoked.")}>Revoke</button>}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          <form className="flex flex-wrap items-end gap-2 border-t border-white/[0.06] p-4" onSubmit={(e) => { e.preventDefault(); run(() => api.post("/admin/consultants", grant), () => "Access granted."); }}>
            <Field label="Consultant email"><input className="input !w-64" type="email" required value={grant.consultant_email} onChange={(e) => setGrant({ ...grant, consultant_email: e.target.value })} /></Field>
            <Field label="Access"><select className="input !w-36" value={grant.role} onChange={(e) => setGrant({ ...grant, role: e.target.value })}><option value="architect">architect</option><option value="contributor">contributor</option><option value="viewer">viewer</option></select></Field>
            <Field label="Days"><input className="input !w-20" type="number" min={1} max={180} value={grant.days} onChange={(e) => setGrant({ ...grant, days: Number(e.target.value) })} /></Field>
            <Field label="Reason"><input className="input !w-64" value={grant.reason} onChange={(e) => setGrant({ ...grant, reason: e.target.value })} /></Field>
            <button className="btn-primary"><KeyRound size={15} />Grant access</button>
          </form>
        </Card>
      )}
    </div>
  );
}

function BillingTab() {
  const { can } = useSession();
  const { data, error, reload } = useApi<any>("/admin/billing");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  const run = async (fn: () => Promise<any>, ok: (r: any) => string) => {
    setErr(null); setMsg(null);
    try { setMsg(ok(await fn())); reload(); } catch (e: any) { setErr(e.message); }
  };
  const subs = data.plans.filter((p: any) => p.billing_model !== "credit_pack");
  const packs = data.plans.filter((p: any) => p.billing_model === "credit_pack");
  const services: any[] = [];
  const s = data.subscription;
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Plan" value={s?.plan ?? "None"} hint={s && `${human(s.status)}`} />
        <Stat label="Credit balance" value={data.credit_balance} tone={data.credit_balance <= 20 ? "warn" : undefined} hint="1 credit per agent turn or document" />
        <Stat label="Renews / ends" value={s ? fmtDay(s.current_period_end) : "—"} hint={s?.auto_renew ? "auto-renew on" : "auto-renew off"} />
        <Stat label="User limit" value={s?.max_users ?? "—"} />
      </div>
      {msg && <div className="rounded-lg border border-emerald-400/30 bg-emerald-400/10 px-3 py-2 text-sm text-emerald-100">{msg}</div>}
      <ErrorNote error={err} />
      <Card title="Plans" actions={s && can("billing.manage") && (
        <label className="flex items-center gap-2 text-xs text-slate-300"><input type="checkbox" checked={s.auto_renew} onChange={(e) => run(() => api.post("/admin/billing/auto-renew", { auto_renew: e.target.checked }), (r) => `Auto-renew ${r.auto_renew ? "enabled" : "disabled"}.`)} />Auto-renew</label>
      )}>
        <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-5">
          {subs.map((p: any) => (
            <div key={p.code} className={`rounded-xl border p-4 ${s?.plan_code === p.code ? "border-accent/60 bg-accent/10" : "border-white/10"}`}>
              <div className="text-sm font-semibold text-white">{p.name}</div>
              <div className="mt-1 text-xl font-semibold text-slate-100">{p.price ? `${p.currency} ${p.price}` : "Free"}</div>
              <div className="mt-1 text-xs text-slate-400">{human(p.billing_model)} · {p.included_credits} credits · {p.max_users ? `${p.max_users} users` : "unlimited users"}</div>
              {can("billing.manage") && s?.plan_code !== p.code && p.code !== "trial" && (
                <button className="btn-ghost mt-3 w-full justify-center !py-1 text-xs" onClick={() => run(() => api.post("/admin/billing/subscription", { plan_code: p.code }), () => `Switched to ${p.name}. An invoice was issued.`)}>Choose</button>
              )}
            </div>
          ))}
        </div>
      </Card>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Credit packs & services">
          <ul className="divide-y divide-white/5">
            {[...packs, ...services].map((p: any) => (
              <li key={p.code} className="flex items-center justify-between py-2.5 text-sm">
                <div><div className="text-slate-100">{p.name}</div><div className="text-xs text-slate-500">{p.currency} {p.price}{p.included_credits ? ` · ${p.included_credits} credits` : ""}</div></div>
                {can("billing.manage") && <button className="btn-ghost !py-1 text-xs" onClick={() => run(() => api.post("/admin/billing/credits", { pack_code: p.code }), (r) => `Invoice ${r.invoice} issued (${r.status}). Credits are added when it is paid.`)}>Purchase</button>}
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-slate-500">{data.payment_note}</p>
        </Card>
        <Card title="Usage by activity">
          {!data.usage_by_kind.length ? <Empty title="No usage yet" /> : (
            <table className="table-x"><thead><tr><th>Activity</th><th>Events</th><th>Credits</th></tr></thead>
              <tbody>{data.usage_by_kind.map((u: any) => <tr key={u.kind}><td>{human(u.kind)}</td><td className="tabular-nums">{u.events}</td><td className="tabular-nums">{u.credits}</td></tr>)}</tbody></table>
          )}
        </Card>
      </div>
      <Card title="Invoices" pad={false}>
        {!data.invoices.length ? <div className="p-5"><Empty title="No invoices yet" /></div> : (
          <table className="table-x"><thead><tr><th>Number</th><th>Description</th><th>Amount</th><th>Status</th><th>Date</th></tr></thead>
            <tbody>{data.invoices.map((i: any) => <tr key={i.id}><td className="font-mono text-xs">{i.number}</td><td>{i.description}</td><td className="tabular-nums">{i.currency} {i.amount.toFixed(2)}</td><td>{human(i.status)}</td><td className="text-slate-500">{fmtDate(i.created_at)}</td></tr>)}</tbody></table>
        )}
      </Card>
    </div>
  );
}

function LicenseTab() {
  const { can } = useSession();
  const { data, reload } = useApi<any>("/admin/license");
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function install() {
    setErr(null);
    try { await api.post("/admin/license", JSON.parse(text)); setText(""); reload(); } catch (e: any) { setErr(e instanceof SyntaxError ? "The licence file is not valid JSON." : e.message); }
  }
  if (!data) return <Loading />;
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card title="Licence status">
        <dl className="grid grid-cols-2 gap-2 text-sm">
          <dt className="text-slate-500">Mode</dt><dd className="text-slate-200">{human(data.mode)}</dd>
          {data.customer && <><dt className="text-slate-500">Licensed to</dt><dd className="text-slate-200">{data.customer}</dd></>}
          {data.expires_at && <><dt className="text-slate-500">Expires</dt><dd className={data.valid ? "text-slate-200" : "text-rose-300"}>{fmtDate(data.expires_at)} ({data.days_remaining} days)</dd></>}
          {data.max_users && <><dt className="text-slate-500">Users</dt><dd className="text-slate-200">{data.max_users}</dd></>}
        </dl>
        {data.message && <p className="mt-3 text-sm text-amber-200">{data.message}</p>}
        <p className="mt-4 text-xs text-slate-500">Licences are verified offline with a signature; no connection to the vendor is needed. When a licence expires the platform becomes read-only — your data remains accessible and exportable.</p>
      </Card>
      {can("workspace.manage") && (
        <Card title="Install licence">
          <textarea className="input font-mono text-xs" rows={8} placeholder='Paste the licence file contents ({"payload": …, "signature": …})' value={text} onChange={(e) => setText(e.target.value)} />
          <div className="mt-3"><ErrorNote error={err} /></div>
          <button className="btn-primary mt-3" disabled={!text.trim()} onClick={install}>Verify & install</button>
        </Card>
      )}
    </div>
  );
}

function AccountTab() {
  return <AccountSecurity />;
}
