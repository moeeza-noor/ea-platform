import { Box, FileText, RefreshCw, Sparkles } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useApi, useSession } from "../lib/session";
import { Empty, ErrorNote, Loading, StatusBadge, Tabs } from "./ui";

type Hit = {
  kind: "document" | "entity";
  text: string;
  snippet: string;
  score: number;
  source: { type: "document"; id: string; filename: string; passage: number }
        | { type: "record"; id: string; name: string; entity_type: string; state: string; status: string };
};

const SCOPES = [{ key: "all", label: "Everything" }, { key: "documents", label: "Documents" }, { key: "records", label: "Records" }];

/** Search the workspace's uploaded documents and repository records by meaning, not only by name. */
export function SemanticSearch() {
  const { can, openEntity, typeLabel } = useSession();
  const [q, setQ] = useState("");
  const [scope, setScope] = useState("all");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const status = useApi<any>("/search/status");

  async function run(nextScope = scope) {
    if (q.trim().length < 2) return;
    setBusy(true); setError(null);
    try {
      const r = await api.get<{ results: Hit[] }>("/search", { q: q.trim(), scope: nextScope, limit: 10 });
      setHits(r.results);
      status.reload();
    } catch (e: any) { setError(e.message); setHits(null); }
    finally { setBusy(false); }
  }

  async function reindex() {
    setBusy(true); setError(null);
    try { await api.post("/search/reindex"); status.reload(); } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }

  const st = status.data;
  return (
    <section className="card mb-4">
      <div className="flex flex-wrap items-center gap-3 border-b border-white/[0.06] px-5 py-3">
        <h2 className="h-section flex items-center gap-2"><Sparkles size={15} className="text-accent" />Ask the repository and documents</h2>
        <div className="ml-auto flex items-center gap-3 text-xs text-slate-500">
          {st?.available === false ? <span className="text-amber-300">Search unavailable: {st.error}</span>
            : st && <span>{st.document_passages} document passages · {st.record_passages} records indexed · {st.provider === "hashing" ? "built-in matching" : st.model}</span>}
          {can("workspace.manage") && st?.available && (
            <button className="btn-ghost !py-1 text-xs" disabled={busy} onClick={reindex} title="Index anything missing or changed"><RefreshCw size={13} />Re-index</button>
          )}
        </div>
      </div>
      <div className="card-pad">
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); run(); }}>
          <input className="input min-w-[18rem] flex-1" placeholder="e.g. What is our recovery time objective for payments?" value={q}
            onChange={(e) => setQ(e.target.value)} aria-label="Semantic search" />
          <Tabs tabs={SCOPES} value={scope} onChange={(k) => { setScope(k); if (hits) run(k); }} />
          <button className="btn-primary" disabled={busy || q.trim().length < 2} type="submit">Search</button>
        </form>
        <ErrorNote error={error} />
        {busy && <Loading label="Searching" />}
        {!busy && hits && !hits.length && <div className="mt-4"><Empty title="Nothing relevant found">Try other words, or upload the document that holds the answer.</Empty></div>}
        {!busy && hits && hits.length > 0 && (
          <ul className="mt-4 divide-y divide-white/[0.06]">
            {hits.map((h, i) => {
              const s = h.source;
              const isRecord = s.type === "record";
              return (
                <li key={i} className={`flex gap-3 py-3 ${isRecord ? "cursor-pointer hover:bg-white/[0.02]" : ""}`}
                  onClick={isRecord ? () => openEntity(s.id) : undefined}>
                  <div className="mt-0.5 text-slate-500">{isRecord ? <Box size={16} /> : <FileText size={16} />}</div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      {s.type === "record" ? (<>
                        <span className="font-medium text-slate-100">{s.name}</span>
                        <span className="text-xs text-slate-500">{typeLabel(s.entity_type)}</span>
                        <StatusBadge status={s.status} />
                      </>) : (<>
                        <span className="font-medium text-slate-100">{s.filename}</span>
                        <span className="text-xs text-slate-500">passage {s.passage} · quoted from the document</span>
                      </>)}
                      <span className="ml-auto text-xs tabular-nums text-slate-500" title="Relevance (vector similarity re-ranked by word overlap)">match {Math.round(h.score * 100)}%</span>
                    </div>
                    {(h.snippet || !isRecord) && (
                      <p className="mt-1 line-clamp-3 text-sm text-slate-400" title={isRecord ? undefined : h.text}>
                        {isRecord ? h.snippet : `“${h.snippet || h.text}”`}
                      </p>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
