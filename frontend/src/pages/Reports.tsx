import { FileDown } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useApi } from "../lib/session";
import { Card, ErrorNote, Loading, PageHeader } from "../components/ui";

const LABEL: Record<string, string> = { pdf: "PDF", xlsx: "Excel", pptx: "PowerPoint", csv: "CSV" };

export function ReportsPage() {
  const { data, error, loading } = useApi<any[]>("/reports");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function get(key: string, format: string) {
    setBusy(key + format);
    setErr(null);
    try { await api.download(`/reports/${key}`, { format }); } catch (e: any) { setErr(e.message); } finally { setBusy(null); }
  }
  if (error) return <ErrorNote error={error} />;
  return (
    <div>
      <PageHeader title="Reports" subtitle="Generated on demand from the current repository. Unverified information is labelled as such in every report." />
      <ErrorNote error={err} />
      {loading && !data ? <Loading /> : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {data?.map((r) => (
            <Card key={r.key}>
              <div className="flex items-start gap-3">
                <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-accent/15 text-accent-300"><FileDown size={18} /></div>
                <div className="flex-1">
                  <div className="text-sm font-medium text-white">{r.title}</div>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {r.formats.map((f: string) => (
                      <button key={f} className="btn-ghost !px-2.5 !py-1 text-xs" disabled={busy === r.key + f} onClick={() => get(r.key, f)}>{busy === r.key + f ? "…" : LABEL[f]}</button>
                    ))}
                  </div>
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
