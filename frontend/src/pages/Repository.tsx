import { Check, Download, Plus, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Card, Empty, ErrorNote, Loading, Modal, PageHeader, StateBadge, StatusBadge, fmtDate, human, pct } from "../components/ui";
import { Field } from "./Auth";
import { SemanticSearch } from "../components/SemanticSearch";

export function RepositoryPage() {
  const { meta, can, openEntity, typeLabel, bump } = useSession();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [domain, setDomain] = useState("");
  const [status, setStatus] = useState("");
  const [state, setState] = useState("");
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 }>({ key: "updated_at", dir: -1 });
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { data, loading, reload } = useApi<any[]>("/entities", { q, entity_type: type, domain, status, state, include_inactive: status ? undefined : true });

  const rows = useMemo(() => {
    const r = [...(data ?? [])];
    r.sort((a, b) => {
      const x = a[sort.key] ?? "", y = b[sort.key] ?? "";
      return (x > y ? 1 : x < y ? -1 : 0) * sort.dir;
    });
    return r;
  }, [data, sort]);

  async function bulk(newStatus: string) {
    setError(null);
    try {
      await api.post("/entities/bulk-status", { ids: [...selected], status: newStatus });
      setSelected(new Set());
      reload();
      bump();
    } catch (e: any) { setError(e.message); }
  }

  const th = (key: string, label: string) => (
    <th className="cursor-pointer select-none hover:text-slate-200" onClick={() => setSort({ key, dir: sort.key === key ? (sort.dir === 1 ? -1 : 1) : 1 })}>
      {label}{sort.key === key ? (sort.dir === 1 ? " ↑" : " ↓") : ""}
    </th>
  );
  const allChecked = rows.length > 0 && rows.every((r) => selected.has(r.id));

  return (
    <div>
      <PageHeader title="Architecture Repository" subtitle="The single source of truth — every record, version and relationship"
        actions={<>
          {can("reports.export") && <button className="btn-ghost" onClick={() => api.download("/export/repository.xlsx")}><Download size={15} />Excel</button>}
          {can("reports.export") && <button className="btn-ghost" onClick={() => api.download("/export/repository.csv")}><Download size={15} />CSV</button>}
          {can("repo.write") && <button className="btn-primary" onClick={() => setCreating(true)}><Plus size={15} />New record</button>}
        </>} />
      <SemanticSearch />
      <Card pad={false}>
        <div className="flex flex-wrap items-center gap-2 border-b border-white/[0.06] px-4 py-3">
          <div className="relative w-64">
            <Search size={14} className="pointer-events-none absolute left-2.5 top-2.5 text-slate-500" />
            <input className="input !pl-8 !py-1.5 text-sm" placeholder="Search name or description" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
          </div>
          <select className="input !w-44 !py-1.5 text-xs" value={domain} onChange={(e) => setDomain(e.target.value)} aria-label="Domain">
            <option value="">All domains</option>{meta?.domains.map((d) => <option key={d} value={d}>{human(d)}</option>)}
          </select>
          <select className="input !w-48 !py-1.5 text-xs" value={type} onChange={(e) => setType(e.target.value)} aria-label="Type">
            <option value="">All types</option>{meta?.entity_types.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
          </select>
          <select className="input !w-40 !py-1.5 text-xs" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="">Any status</option>{meta?.statuses.map((s) => <option key={s} value={s}>{human(s)}</option>)}
          </select>
          <select className="input !w-32 !py-1.5 text-xs" value={state} onChange={(e) => setState(e.target.value)} aria-label="State">
            <option value="">AS-IS & TO-BE</option><option value="as_is">AS-IS</option><option value="to_be">TO-BE</option>
          </select>
          <span className="ml-auto text-xs text-slate-500">{rows.length} records</span>
        </div>
        {selected.size > 0 && can("repo.approve") && (
          <div className="flex items-center gap-2 border-b border-white/[0.06] bg-accent/10 px-4 py-2 text-sm">
            <span className="text-slate-200">{selected.size} selected</span>
            <button className="btn-ok !py-1 text-xs" onClick={() => bulk("verified")}><Check size={13} />Verify</button>
            <button className="btn-danger !py-1 text-xs" onClick={() => bulk("rejected")}><X size={13} />Reject</button>
            <button className="text-xs text-slate-400 hover:text-white" onClick={() => setSelected(new Set())}>Clear</button>
          </div>
        )}
        <div className="px-4"><ErrorNote error={error} /></div>
        {loading && !data ? <Loading /> : !rows.length ? <div className="p-6"><Empty title="No records match">Records come from agent conversations, imports, documents or manual entry.</Empty></div> : (
          <table className="table-x">
            <thead><tr>
              <th className="w-8"><input type="checkbox" checked={allChecked} onChange={() => setSelected(allChecked ? new Set() : new Set(rows.map((r) => r.id)))} aria-label="Select all" /></th>
              {th("name", "Name")}{th("entity_type", "Type")}{th("status", "Status")}<th>State</th>{th("source", "Source")}{th("confidence", "Confidence")}{th("completeness", "Complete")}{th("relationship_count", "Links")}{th("updated_at", "Updated")}
            </tr></thead>
            <tbody>
              {rows.map((e) => (
                <tr key={e.id} className={`cursor-pointer ${["rejected", "superseded"].includes(e.status) ? "opacity-60" : ""}`} onClick={() => openEntity(e.id)}>
                  <td onClick={(ev) => ev.stopPropagation()}><input type="checkbox" checked={selected.has(e.id)} aria-label={`Select ${e.name}`}
                    onChange={() => { const s = new Set(selected); s.has(e.id) ? s.delete(e.id) : s.add(e.id); setSelected(s); }} /></td>
                  <td className="font-medium text-slate-100">{e.name}</td>
                  <td className="text-slate-400">{typeLabel(e.entity_type)}</td>
                  <td><StatusBadge status={e.status} /></td>
                  <td><StateBadge state={e.state} /></td>
                  <td className="text-slate-400">{human(e.source)}</td>
                  <td className="tabular-nums text-slate-400">{pct(e.confidence)}</td>
                  <td className="tabular-nums text-slate-400">{pct(e.completeness)}</td>
                  <td className="tabular-nums text-slate-400">{e.relationship_count ?? 0}</td>
                  <td className="whitespace-nowrap text-slate-500">{fmtDate(e.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <CreateEntity open={creating} onClose={() => setCreating(false)} onCreated={(id) => { reload(); bump(); openEntity(id); }} />
    </div>
  );
}

function CreateEntity({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: string) => void }) {
  const { meta, can } = useSession();
  const [form, setForm] = useState<any>({ entity_type: "application", name: "", description: "", state: "as_is", lifecycle: "", attributes: {} });
  const [error, setError] = useState<string | null>(null);
  const et = meta?.entity_types.find((t) => t.key === form.entity_type);

  async function save() {
    setError(null);
    try {
      const e = await api.post<any>("/entities", { ...form, lifecycle: form.lifecycle || null, verified: can("repo.approve") });
      setForm({ ...form, name: "", description: "", attributes: {} });
      onClose();
      onCreated(e.id);
    } catch (e: any) {
      setError(e.message);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="New repository record" wide>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Type">
          <select className="input" value={form.entity_type} onChange={(e) => setForm({ ...form, entity_type: e.target.value, attributes: {} })}>
            {meta?.entity_types.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
          </select>
        </Field>
        <Field label="Name"><input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label="State">
          <select className="input" value={form.state} onChange={(e) => setForm({ ...form, state: e.target.value })}><option value="as_is">AS-IS (current)</option><option value="to_be">TO-BE (target)</option></select>
        </Field>
        {et?.lifecycle && (
          <Field label="Lifecycle">
            <select className="input" value={form.lifecycle} onChange={(e) => setForm({ ...form, lifecycle: e.target.value })}>
              <option value="">Unknown</option>{meta?.lifecycles.map((l) => <option key={l} value={l}>{human(l)}</option>)}
            </select>
          </Field>
        )}
        <div className="md:col-span-2"><Field label="Description"><textarea className="input" rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field></div>
        {et?.attrs.map((a) => (
          <Field key={a.name} label={a.label + (et.key_attrs.includes(a.name) ? " ·  key" : "")}>
            {a.options.length ? (
              <select className="input" value={form.attributes[a.name] ?? ""} onChange={(e) => setForm({ ...form, attributes: { ...form.attributes, [a.name]: e.target.value || undefined } })}>
                <option value="">—</option>{a.options.map((o) => <option key={o} value={o}>{human(o)}</option>)}
              </select>
            ) : <input className="input" value={form.attributes[a.name] ?? ""} onChange={(e) => setForm({ ...form, attributes: { ...form.attributes, [a.name]: e.target.value || undefined } })} />}
          </Field>
        ))}
      </div>
      <p className="mt-4 text-xs text-slate-500">{can("repo.approve") ? "Records you create are recorded as verified, with you as the source." : "Records you create are proposed until an architect verifies them."} Exact duplicates are refused.</p>
      <div className="mt-3"><ErrorNote error={error} /></div>
      <div className="mt-4 flex justify-end gap-2">
        <button className="btn-ghost" onClick={onClose}>Cancel</button>
        <button className="btn-primary" disabled={!form.name.trim()} onClick={() => save()}>Create</button>
      </div>
    </Modal>
  );
}
