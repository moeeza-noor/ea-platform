import { ArrowLeftRight, Check, History, Link2, Pencil, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useSession } from "../lib/session";
import { ErrorNote, Loading, Progress, StateBadge, StatusBadge, fmtDate, human, pct } from "./ui";

export function EntityDrawer() {
  const { entityId, openEntity, can, meta, bump, typeLabel } = useSession();
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, any>>({});
  const [tab, setTab] = useState<"profile" | "relations" | "history">("profile");
  const [rel, setRel] = useState({ rel_type: "", target_id: "", search: "" });
  const [candidates, setCandidates] = useState<any[]>([]);

  const load = () => {
    if (!entityId) return;
    setError(null);
    api.get(`/entities/${entityId}`).then((d) => { setData(d); setDraft({ name: d.entity.name, description: d.entity.description, lifecycle: d.entity.lifecycle, ...d.entity.attributes }); })
      .catch((e) => setError(e.message));
  };
  useEffect(() => { setData(null); setEditing(false); setTab("profile"); load(); /* eslint-disable-next-line */ }, [entityId]);
  useEffect(() => {
    if (rel.search.length < 2) { setCandidates([]); return; }
    const t = setTimeout(() => api.get("/entities", { q: rel.search }).then((r) => setCandidates(r.slice(0, 8))), 200);
    return () => clearTimeout(t);
  }, [rel.search]);

  if (!entityId) return null;
  const e = data?.entity;
  const mt = data?.metamodel;

  const act = async (fn: () => Promise<any>) => {
    try { setError(null); await fn(); load(); bump(); } catch (err: any) { setError(err.message); }
  };
  const save = () => act(async () => {
    const attrs: Record<string, any> = {};
    mt.attrs.forEach((a: any) => { if (draft[a.name] !== undefined && draft[a.name] !== e.attributes[a.name]) attrs[a.name] = draft[a.name]; });
    await api.patch(`/entities/${e.id}`, { name: draft.name, description: draft.description, lifecycle: draft.lifecycle || null, attributes: attrs });
    setEditing(false);
  });
  const relTypes = (meta?.relationship_types ?? []).filter((r) => r.sources.includes("*") || r.sources.includes(e?.entity_type));

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/40" onMouseDown={() => openEntity(null)}>
      <aside className="h-full w-full max-w-xl overflow-y-auto border-l border-white/10 bg-ink-900 shadow-2xl" onMouseDown={(ev) => ev.stopPropagation()} aria-label="Architecture profile">
        <div className="sticky top-0 z-10 border-b border-white/10 bg-ink-900/95 px-5 py-4 backdrop-blur">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-xs uppercase tracking-wider text-accent-300">{e ? typeLabel(e.entity_type) : "…"}</div>
              <h2 className="truncate text-xl font-semibold text-white">{e?.name ?? "Loading"}</h2>
              {e && <div className="mt-1.5 flex flex-wrap items-center gap-1.5"><StatusBadge status={e.status} /><StateBadge state={e.state} />
                {e.lifecycle && <span className="chip border-white/10 text-slate-300">{human(e.lifecycle)}</span>}
                <span className="chip border-white/10 text-slate-400">v{e.version} · {human(e.source)} · confidence {pct(e.confidence)}</span></div>}
            </div>
            <button className="rounded p-1 text-slate-400 hover:bg-white/5" onClick={() => openEntity(null)} aria-label="Close"><X size={18} /></button>
          </div>
          {e && can("repo.approve") && e.status !== "verified" && e.status !== "superseded" && (
            <div className="mt-3 flex gap-2">
              <button className="btn-ok !py-1.5" onClick={() => act(() => api.post(`/entities/${e.id}/status`, { status: "verified" }))}><Check size={14} />Verify</button>
              {e.status !== "rejected" && <button className="btn-danger !py-1.5" onClick={() => act(() => api.post(`/entities/${e.id}/status`, { status: "rejected" }))}><X size={14} />Reject</button>}
            </div>
          )}
          <div className="mt-3 flex gap-4 text-sm">
            {(["profile", "relations", "history"] as const).map((t) => (
              <button key={t} onClick={() => setTab(t)} className={`border-b-2 pb-1 capitalize ${tab === t ? "border-accent text-white" : "border-transparent text-slate-400"}`}>
                {t}{t === "relations" && data ? ` (${data.relationships.length})` : ""}{t === "history" && data ? ` (${data.versions.length})` : ""}
              </button>
            ))}
          </div>
        </div>
        <div className="space-y-5 p-5">
          <ErrorNote error={error} />
          {!data && !error && <Loading />}
          {data && tab === "profile" && (
            <>
              <div>
                <div className="mb-1 flex justify-between text-xs text-slate-400"><span>Completeness of key attributes</span><span>{pct(e.completeness)}</span></div>
                <Progress value={e.completeness} />
                {e.missing.length > 0 && <div className="mt-1.5 text-xs text-amber-200/80">Missing: {e.missing.map(human).join(", ")}</div>}
              </div>
              {data.possible_duplicates.length > 0 && (
                <div className="rounded-lg border border-amber-300/30 bg-amber-300/5 p-3 text-sm text-amber-100">
                  Possible duplicates: {data.possible_duplicates.map((d: any) => <button key={d.id} className="ml-1 underline" onClick={() => openEntity(d.id)}>{d.name}</button>)}
                </div>
              )}
              <div className="flex items-center justify-between">
                <h3 className="h-section">Attributes</h3>
                {can("repo.write") && !editing && <button className="btn-ghost !py-1" onClick={() => setEditing(true)}><Pencil size={13} />Edit</button>}
              </div>
              {editing ? (
                <div className="space-y-3">
                  <div><label className="label">Name</label><input className="input" value={draft.name ?? ""} onChange={(ev) => setDraft({ ...draft, name: ev.target.value })} /></div>
                  <div><label className="label">Description</label><textarea className="input" rows={2} value={draft.description ?? ""} onChange={(ev) => setDraft({ ...draft, description: ev.target.value })} /></div>
                  {mt.lifecycle && <div><label className="label">Lifecycle</label>
                    <select className="input" value={draft.lifecycle ?? ""} onChange={(ev) => setDraft({ ...draft, lifecycle: ev.target.value })}>
                      {(meta?.lifecycles ?? []).map((l) => <option key={l} value={l}>{human(l)}</option>)}
                    </select></div>}
                  {mt.attrs.map((a: any) => (
                    <div key={a.name}>
                      <label className="label">{a.label}{mt.key_attrs.includes(a.name) && <span className="text-accent-300"> ·key</span>}</label>
                      {a.options.length ? (
                        <select className="input" value={draft[a.name] ?? ""} onChange={(ev) => setDraft({ ...draft, [a.name]: ev.target.value })}>
                          <option value="">—</option>{a.options.map((o: string) => <option key={o} value={o}>{human(o)}</option>)}
                        </select>
                      ) : <input className="input" type={a.kind === "number" ? "number" : "text"} value={draft[a.name] ?? ""} onChange={(ev) => setDraft({ ...draft, [a.name]: ev.target.value })} />}
                    </div>
                  ))}
                  <div className="flex gap-2"><button className="btn-primary" onClick={save}>Save new version</button><button className="btn-ghost" onClick={() => setEditing(false)}>Cancel</button></div>
                </div>
              ) : (
                <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
                  {e.description && <div className="col-span-2"><dt className="label">Description</dt><dd>{e.description}</dd></div>}
                  {mt.attrs.filter((a: any) => e.attributes[a.name] !== undefined || mt.key_attrs.includes(a.name)).map((a: any) => (
                    <div key={a.name}><dt className="label">{a.label}</dt>
                      <dd className={e.attributes[a.name] === undefined ? "text-slate-600" : "text-slate-100"}>{e.attributes[a.name] === undefined ? "not captured" : human(e.attributes[a.name])}</dd></div>
                  ))}
                  {e.attributes.category && !mt.attrs.some((a: any) => a.name === "category") && <div><dt className="label">Category</dt><dd>{e.attributes.category}</dd></div>}
                </dl>
              )}
              {e.source_ref?.evidence && (
                <div><h3 className="h-section mb-1.5">Source evidence</h3>
                  <blockquote className="rounded-lg border-l-2 border-accent bg-white/[0.03] px-3 py-2 text-sm italic text-slate-300">“{e.source_ref.evidence}”</blockquote>
                  <div className="mt-1 text-xs text-slate-500">Captured {fmtDate(e.created_at)}</div></div>
              )}
              {can("repo.delete") && <button className="btn-danger" onClick={() => { if (confirm(`Delete ${e.name}? Prefer Reject to keep history.`)) act(async () => { await api.del(`/entities/${e.id}`); openEntity(null); }); }}><Trash2 size={14} />Delete permanently</button>}
            </>
          )}
          {data && tab === "relations" && (
            <>
              <ul className="space-y-1.5">
                {data.relationships.map((r: any) => (
                  <li key={r.id} className="flex items-center justify-between gap-2 rounded-lg border border-white/[0.06] px-3 py-2 text-sm">
                    <div className="min-w-0">
                      <span className="text-slate-400">{r.label} </span>
                      <button className="font-medium text-white hover:underline" onClick={() => openEntity(r.other.id)}>{r.other.name}</button>
                      <span className="ml-1 text-xs text-slate-500">({human(r.other.type)})</span>
                      {Object.keys(r.attributes).length > 0 && <div className="text-xs text-slate-500">{Object.entries(r.attributes).map(([k, v]) => `${human(k)}: ${human(v)}`).join(" · ")}</div>}
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <StatusBadge status={r.status} />
                      {can("repo.approve") && r.status !== "verified" && r.status !== "superseded" && <button title="Verify" className="rounded p-1 text-emerald-300 hover:bg-white/5" onClick={() => act(() => api.patch(`/relationships/${r.id}`, { status: "verified" }))}><Check size={14} /></button>}
                      {can("repo.delete") && <button title="Remove" className="rounded p-1 text-rose-300 hover:bg-white/5" onClick={() => act(() => api.del(`/relationships/${r.id}`))}><Trash2 size={13} /></button>}
                    </div>
                  </li>
                ))}
                {!data.relationships.length && <li className="text-sm text-slate-500">No relationships recorded.</li>}
              </ul>
              {can("repo.write") && (
                <div className="rounded-xl border border-white/[0.06] p-3">
                  <h3 className="h-section mb-2 flex items-center gap-1.5"><Link2 size={13} />Add relationship</h3>
                  <div className="grid gap-2">
                    <select className="input" value={rel.rel_type} onChange={(ev) => setRel({ ...rel, rel_type: ev.target.value })}>
                      <option value="">Relationship type…</option>{relTypes.map((r) => <option key={r.key} value={r.key}>{e.name} {r.label} …</option>)}
                    </select>
                    <input className="input" placeholder="Search target element…" value={rel.search} onChange={(ev) => setRel({ ...rel, search: ev.target.value, target_id: "" })} />
                    {candidates.length > 0 && !rel.target_id && (
                      <ul className="rounded-lg border border-white/10">{candidates.filter((c) => c.id !== e.id).map((c) => (
                        <li key={c.id}><button className="w-full px-3 py-1.5 text-left text-sm hover:bg-white/5" onClick={() => setRel({ ...rel, target_id: c.id, search: c.name })}>{c.name} <span className="text-xs text-slate-500">{typeLabel(c.entity_type)}</span></button></li>))}</ul>
                    )}
                    <button className="btn-primary" disabled={!rel.rel_type || !rel.target_id}
                      onClick={() => act(async () => { await api.post("/relationships", { source_id: e.id, target_id: rel.target_id, rel_type: rel.rel_type, state: e.state }); setRel({ rel_type: "", target_id: "", search: "" }); })}>
                      <ArrowLeftRight size={14} />Create relationship</button>
                  </div>
                </div>
              )}
            </>
          )}
          {data && tab === "history" && (
            <ol className="relative space-y-4 border-l border-white/10 pl-5">
              {data.versions.map((v: any) => (
                <li key={v.version}>
                  <span className="absolute -left-[7px] mt-1 h-3 w-3 rounded-full border-2 border-ink-900 bg-accent" />
                  <div className="flex items-center gap-2 text-sm"><History size={13} className="text-slate-500" /><span className="font-medium text-white">Version {v.version}</span>
                    <span className="text-xs text-slate-500">{fmtDate(v.created_at)} · {v.actor_type === "agent" ? "Architecture Agent" : "user"}</span></div>
                  <div className="text-sm text-slate-300">{v.summary}</div>
                  <div className="mt-1 text-xs text-slate-500">{v.snapshot.status} · {Object.entries(v.snapshot.attributes || {}).filter(([k]) => !["extra", "catalog_key"].includes(k)).map(([k, val]) => `${human(k)}: ${human(val)}`).join(" · ")}</div>
                </li>
              ))}
            </ol>
          )}
        </div>
      </aside>
    </div>
  );
}
