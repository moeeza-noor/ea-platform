import { Bot, Check, CheckCircle2, FileSpreadsheet, FileText, Loader2, Plus, Send, Trash2, User, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Empty, ErrorNote, Markdown, Modal, human } from "../components/ui";
import { ProposalCard } from "./proposals";

type Msg = { id: string; role: string; content: string; agent?: string; activity?: any[]; proposal_id?: string | null; questions?: any[]; created_at?: string; streaming?: boolean };

export function AgentPage() {
  const { can, bump } = useSession();
  const { data: convs, reload: reloadConvs } = useApi<any[]>("/conversations");
  const { data: info } = useApi<any>("/agents");
  const [cid, setCid] = useState<string | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [pending, setPending] = useState<any[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const docRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async (id: string) => {
    const c = await api.get<any>(`/conversations/${id}`);
    setMessages(c.messages);
    setPending(c.pending);
  }, []);

  useEffect(() => {
    if (!cid && convs?.length) setCid(convs[0].id);
  }, [convs, cid]);
  useEffect(() => { if (cid) load(cid).catch((e) => setError(e.message)); }, [cid, load]);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);

  async function newConversation() {
    const c = await api.post<any>("/conversations", {});
    await reloadConvs();
    setCid(c.id);
    setMessages([]);
    setPending([]);
  }

  async function removeConversation(id: string) {
    if (!confirm("Delete this conversation? Repository records it created are kept.")) return;
    await api.del(`/conversations/${id}`);
    if (id === cid) { setCid(null); setMessages([]); }
    reloadConvs();
  }

  async function send(text: string) {
    const content = text.trim();
    if (!content || busy) return;
    setError(null);
    let id = cid;
    if (!id) {
      const c = await api.post<any>("/conversations", {});
      id = c.id;
      setCid(c.id);
    }
    setInput("");
    setBusy(true);
    const assistant: Msg = { id: "streaming", role: "assistant", content: "", activity: [], streaming: true };
    setMessages((m) => [...m, { id: `u${Date.now()}`, role: "user", content }, assistant]);
    const update = (fn: (m: Msg) => Msg) => setMessages((ms) => ms.map((m) => (m.id === "streaming" ? fn(m) : m)));
    try {
      await api.stream(`/conversations/${id}/messages`, { content }, (ev) => {
        if (ev.type === "activity") update((m) => ({ ...m, activity: [...(m.activity ?? []), ev] }));
        else if (ev.type === "proposal") update((m) => ({ ...m, proposal_id: ev.proposal.id }));
        else if (ev.type === "token") update((m) => ({ ...m, content: m.content + ev.text }));
        else if (ev.type === "done") update((m) => ({ ...m, id: ev.message_id, content: ev.content, questions: ev.questions, streaming: false }));
        else if (ev.type === "error") { setError(ev.message); update((m) => ({ ...m, streaming: false })); }
      });
      await load(id!);
      reloadConvs();
      bump();
    } catch (e: any) {
      setError(e.message);
      setMessages((ms) => ms.filter((m) => m.id !== "streaming"));
    } finally {
      setBusy(false);
    }
  }

  async function uploadDocument(f: File) {
    setNotice(`Reading ${f.name}…`);
    try {
      const r = await api.upload<any>("/documents", f);
      const n = r.proposal?.operations?.length ?? 0;
      setNotice(n ? `${f.name}: ${n} architecture facts extracted as unverified proposals (low confidence, source: document). Review them in Governance.` : `${f.name}: no architecture facts recognised.`);
      bump();
    } catch (e: any) {
      setNotice(null);
      setError(e.message);
    }
  }

  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant" && !m.streaming);
  const quickQuestions = lastAssistant?.questions?.length ? lastAssistant.questions : [];

  return (
    <div className="-mx-8 -my-7 flex h-[calc(100vh)]">
      {/* conversations */}
      <aside className="flex w-60 shrink-0 flex-col border-r border-white/[0.06] bg-ink-950/40">
        <div className="p-3">
          <button className="btn-primary w-full justify-center" onClick={newConversation} disabled={!can("agent.chat")}><Plus size={15} />New session</button>
        </div>
        <ul className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
          {convs?.map((c) => (
            <li key={c.id} className={`group flex items-center gap-1 rounded-lg px-2.5 py-2 text-xs ${c.id === cid ? "bg-white/[0.07] text-white" : "text-slate-400 hover:bg-white/[0.03]"}`}>
              <button className="min-w-0 flex-1 truncate text-left" onClick={() => setCid(c.id)} title={c.title}>{c.title}</button>
              {c.pending > 0 && <span className="rounded bg-accent/20 px-1 text-[10px] text-accent-300" title="Open questions">{c.pending}</span>}
              <button className="hidden text-slate-500 hover:text-rose-300 group-hover:block" onClick={() => removeConversation(c.id)} aria-label="Delete conversation"><Trash2 size={12} /></button>
            </li>
          ))}
        </ul>
        {info && (
          <div className="border-t border-white/[0.06] p-3 text-[11px] text-slate-500">
            <div className="font-medium text-slate-400">Engine</div>
            <div>{info.engine}{info.model ? ` · ${info.model}` : ""}</div>
          </div>
        )}
      </aside>

      {/* chat */}
      <section className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-white/[0.06] px-6 py-3">
          <div>
            <h1 className="text-base font-semibold text-white">Architecture Agent</h1>
            <p className="text-xs text-slate-400">Describe your organisation in your own words. Facts become proposed repository records you can verify.</p>
          </div>
          <div className="flex gap-2">
            {can("import.run") && <button className="btn-ghost" onClick={() => setImportOpen(true)}><FileSpreadsheet size={15} />Import spreadsheet</button>}
            {can("import.run") && <button className="btn-ghost" onClick={() => docRef.current?.click()}><FileText size={15} />Upload document</button>}
            <input ref={docRef} type="file" hidden accept=".pdf,.docx,.pptx,.txt,.md" onChange={(e) => { const f = e.target.files?.[0]; if (f) uploadDocument(f); e.target.value = ""; }} />
          </div>
        </header>
        <div className="flex-1 overflow-y-auto px-6 py-5">
          {notice && <div className="mb-4 flex items-start justify-between gap-3 rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-sm text-slate-200">{notice}<button onClick={() => setNotice(null)} aria-label="Dismiss"><X size={14} /></button></div>}
          {messages.length === 0 ? (
            <div className="mx-auto mt-10 max-w-2xl">
              <Empty title="Start a discovery conversation">
                Tell the architect about your organisation, applications, integrations, data and plans. For example: “We are a retail bank with 2,000 employees. We use SAP for finance, Salesforce for CRM and Temenos as our core banking system.”
              </Empty>
              {info && (
                <div className="mt-6 grid grid-cols-2 gap-2 md:grid-cols-3">
                  {info.agents.map((a: any) => (
                    <div key={a.key} className="card px-3 py-2.5"><div className="text-xs font-medium text-slate-200">{a.label}</div><div className="mt-0.5 line-clamp-2 text-[11px] text-slate-500">{a.description}</div></div>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-5">
              {messages.map((m) => <MessageView key={m.id} m={m} onChange={() => { bump(); }} />)}
              <div ref={endRef} />
            </div>
          )}
        </div>
        <div className="border-t border-white/[0.06] px-6 py-4">
          <div className="mx-auto max-w-3xl">
            <ErrorNote error={error} />
            {quickQuestions.some((q: any) => q.options?.length) && !busy && (
              <div className="mb-2 flex flex-wrap gap-1.5">
                {quickQuestions.flatMap((q: any) => q.options.slice(0, 8).map((o: string) => (
                  <button key={q.text + o} onClick={() => send(human(o))} className="rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-xs text-slate-200 hover:border-accent/50 hover:bg-accent/10">{human(o)}</button>
                )))}
              </div>
            )}
            <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); send(input); }}>
              <textarea className="input min-h-[46px] flex-1 resize-none" rows={Math.min(6, Math.max(1, input.split("\n").length))} value={input}
                placeholder={can("agent.chat") ? "Describe your architecture, answer a question, or ask about your landscape…" : "Your role has read-only access."}
                disabled={!can("agent.chat")}
                onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }} />
              <button className="btn-primary h-[46px]" disabled={busy || !input.trim()} aria-label="Send">{busy ? <Loader2 className="animate-spin" size={16} /> : <Send size={16} />}</button>
            </form>
          </div>
        </div>
      </section>

      {/* open questions */}
      <aside className="hidden w-72 shrink-0 overflow-y-auto border-l border-white/[0.06] bg-ink-950/40 p-4 xl:block">
        <h2 className="label mb-3">Open questions</h2>
        {pending.length === 0 ? <p className="text-xs text-slate-500">No open questions in this session.</p> : (
          <ul className="space-y-2">
            {pending.map((q, i) => (
              <li key={i} className="card px-3 py-2.5 text-xs">
                <div className="text-slate-200">{q.text}</div>
                {q.agent && <div className="mt-1 text-[10px] uppercase tracking-wide text-slate-500">{human(q.agent)} agent</div>}
              </li>
            ))}
          </ul>
        )}
      </aside>
      <ImportModal open={importOpen} onClose={() => setImportOpen(false)} onDone={(msg) => { setNotice(msg); bump(); }} />
    </div>
  );
}

function MessageView({ m, onChange }: { m: Msg; onChange: () => void }) {
  const user = m.role === "user";
  return (
    <div className={`flex gap-3 ${user ? "flex-row-reverse" : ""}`}>
      <div className={`grid h-8 w-8 shrink-0 place-items-center rounded-full ${user ? "bg-ink-700" : "bg-gradient-to-br from-accent to-cyanx"}`}>
        {user ? <User size={15} className="text-slate-200" /> : <Bot size={15} className="text-white" />}
      </div>
      <div className={`min-w-0 max-w-[85%] ${user ? "text-right" : ""}`}>
        {!user && m.activity && m.activity.length > 0 && (
          <details className="mb-2 text-xs text-slate-400" open={m.streaming}>
            <summary className="cursor-pointer select-none">{m.streaming ? "Working…" : `${m.activity.length} steps`}{m.agent && !m.streaming ? ` · ${m.agent.split(",").map(human).join(", ")}` : ""}</summary>
            <ol className="mt-1.5 space-y-1 border-l border-white/10 pl-3">
              {m.activity.map((a, i) => (
                <li key={i} className="flex items-start gap-1.5">
                  <CheckCircle2 size={12} className="mt-0.5 shrink-0 text-emerald-400" />
                  <span><span className="text-slate-300">{a.label}</span>{a.detail && <span className="text-slate-500"> — {a.detail}</span>}</span>
                </li>
              ))}
            </ol>
          </details>
        )}
        <div className={`inline-block rounded-2xl px-4 py-2.5 text-left text-sm ${user ? "bg-accent/20 text-slate-100" : "bg-white/[0.04] text-slate-200"}`}>
          {m.content ? (user ? <p className="whitespace-pre-wrap">{m.content}</p> : <Markdown text={m.content} />) : <Loader2 className="animate-spin text-slate-400" size={14} />}
        </div>
        {!user && m.proposal_id && !m.streaming && <div className="mt-3 text-left"><ProposalCard id={m.proposal_id} compact onDecided={onChange} /></div>}
      </div>
    </div>
  );
}

function ImportModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (msg: string) => void }) {
  const { meta, typeLabel } = useSession();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<any>(null);
  const [choices, setChoices] = useState<Record<string, any>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function reset() { setFile(null); setPreview(null); setChoices({}); setError(null); }

  async function pick(f: File) {
    reset();
    setFile(f);
    setBusy(true);
    try {
      const p = await api.upload<any>("/imports/preview", f);
      setPreview(p);
      const c: Record<string, any> = {};
      p.sheets.forEach((s: any) => { c[s.sheet] = { entity_type: s.suggested_type, mapping: s.mapping, skip: !s.has_name_column }; });
      setChoices(c);
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  async function commit() {
    if (!file) return;
    setBusy(true);
    try {
      const r = await api.upload<any>("/imports/commit", file, { choices: JSON.stringify(choices) });
      const s = r.stats;
      onDone(`Imported ${file.name}: ${s.created} new records, ${s.updated} updates to existing records, ${s.relationships} relationships, ${s.skipped} rows skipped. New records are proposed; updates to verified records await approval.`);
      reset();
      onClose();
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  const fields = (et: string) => ["name", "description", "lifecycle", "owner", ...(meta?.entity_types.find((t) => t.key === et)?.attrs.map((a) => a.name) ?? []),
    "capabilities", "hosted_on", "runs_on", "integrates_with"];

  return (
    <Modal open={open} onClose={() => { reset(); onClose(); }} title="Import from spreadsheet" wide>
      {!preview ? (
        <div>
          <p className="mb-3 text-sm text-slate-400">Upload an Excel (.xlsx) or CSV inventory — applications, technologies, interfaces, capabilities. Columns are mapped automatically; you can adjust the mapping before anything is written. Existing records are matched and updated, not duplicated.</p>
          <input type="file" accept=".xlsx,.xlsm,.csv" onChange={(e) => { const f = e.target.files?.[0]; if (f) pick(f); }} className="text-sm text-slate-300" />
          {busy && <p className="mt-3 text-sm text-slate-400">Reading…</p>}
          <div className="mt-3"><ErrorNote error={error} /></div>
        </div>
      ) : (
        <div className="space-y-5">
          {preview.sheets.map((s: any) => {
            const ch = choices[s.sheet];
            return (
              <div key={s.sheet} className="rounded-lg border border-white/10 p-3">
                <div className="mb-2 flex flex-wrap items-center gap-3">
                  <span className="font-medium text-white">{s.sheet}</span>
                  <span className="text-xs text-slate-500">{s.row_count} rows</span>
                  <label className="ml-auto flex items-center gap-2 text-xs text-slate-300">Record type
                    <select className="input !w-48 !py-1 text-xs" value={ch.entity_type} onChange={(e) => setChoices({ ...choices, [s.sheet]: { ...ch, entity_type: e.target.value } })}>
                      {preview.entity_types.map((t: string) => <option key={t} value={t}>{typeLabel(t)}</option>)}
                    </select>
                  </label>
                  <label className="flex items-center gap-1.5 text-xs text-slate-300"><input type="checkbox" checked={ch.skip} onChange={(e) => setChoices({ ...choices, [s.sheet]: { ...ch, skip: e.target.checked } })} />Skip sheet</label>
                </div>
                {!s.has_name_column && <p className="mb-2 text-xs text-amber-300">No name column detected — map one column to “name” to import this sheet.</p>}
                <div className="overflow-x-auto">
                  <table className="table-x text-xs">
                    <thead>
                      <tr>{s.headers.map((h: string, i: number) => (
                        <th key={i} className="min-w-[130px]">
                          <div className="mb-1 truncate normal-case text-slate-300">{h}</div>
                          <select className="input !py-0.5 text-[11px]" value={ch.mapping[String(i)] ?? ""}
                            onChange={(e) => { const mapping = { ...ch.mapping }; if (e.target.value) mapping[String(i)] = e.target.value; else delete mapping[String(i)]; setChoices({ ...choices, [s.sheet]: { ...ch, mapping } }); }}>
                            <option value="">— ignore —</option>
                            {[...new Set(fields(ch.entity_type))].map((f) => <option key={f} value={f}>{human(f)}</option>)}
                          </select>
                        </th>
                      ))}</tr>
                    </thead>
                    <tbody>{s.sample.slice(0, 5).map((r: string[], j: number) => <tr key={j}>{s.headers.map((_: string, i: number) => <td key={i} className="truncate text-slate-400">{r[i]}</td>)}</tr>)}</tbody>
                  </table>
                </div>
              </div>
            );
          })}
          <ErrorNote error={error} />
          <div className="flex justify-end gap-2">
            <button className="btn-ghost" onClick={reset}>Choose another file</button>
            <button className="btn-primary" onClick={commit} disabled={busy}><Check size={15} />{busy ? "Importing…" : "Import"}</button>
          </div>
        </div>
      )}
    </Modal>
  );
}
