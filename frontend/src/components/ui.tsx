import { AlertTriangle, CheckCircle2, CircleDashed, Loader2, X, XCircle } from "lucide-react";
import { useEffect, type ReactNode } from "react";

// Categorical palette (dark steps), validated against the app surface with the dataviz validator.
export const SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
export const STATUS_COLOR = { good: "#0aac23", warning: "#fbb315", serious: "#f18a59", critical: "#dc3c3d" };

export const human = (s: any) => (s === null || s === undefined || s === "" ? "—" : String(s).replace(/_/g, " "));
export const pct = (v: number) => `${Math.round((v || 0) * 100)}%`;
export const fmtDate = (s?: string | null) => (s ? new Date(s).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");
export const fmtDay = (s?: string | null) => (s ? new Date(s.length === 10 ? s + "T00:00:00" : s).toLocaleDateString(undefined, { dateStyle: "medium" }) : "—");

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-white">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-slate-400">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className = "", pad = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] px-5 py-3">
          <h2 className="h-section">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </div>
      )}
      <div className={pad ? "card-pad" : ""}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "warn" | "good" | "bad" }) {
  const color = tone === "warn" ? "text-amber-300" : tone === "bad" ? "text-rose-300" : tone === "good" ? "text-emerald-300" : "text-white";
  return (
    <div className="card px-4 py-3.5">
      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${color}`}>{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

const STATUS_STYLE: Record<string, [string, ReactNode]> = {
  verified: ["border-emerald-400/30 bg-emerald-400/10 text-emerald-200", <CheckCircle2 key="i" size={11} />],
  proposed: ["border-amber-300/30 bg-amber-300/10 text-amber-200", <CircleDashed key="i" size={11} />],
  pending_validation: ["border-sky-300/30 bg-sky-300/10 text-sky-200", <CircleDashed key="i" size={11} />],
  rejected: ["border-rose-400/30 bg-rose-400/10 text-rose-200", <XCircle key="i" size={11} />],
  superseded: ["border-slate-400/30 bg-slate-400/10 text-slate-300", <XCircle key="i" size={11} />],
};

export function StatusBadge({ status }: { status: string }) {
  const [cls, icon] = STATUS_STYLE[status] ?? ["border-white/15 text-slate-300", null];
  return <span className={`chip ${cls}`}>{icon}{human(status)}</span>;
}

export function StateBadge({ state }: { state: string }) {
  return state === "to_be"
    ? <span className="chip border-violet-300/30 bg-violet-400/10 text-violet-200">TO-BE</span>
    : <span className="chip border-white/10 text-slate-400">AS-IS</span>;
}

const CLASS_STYLE: Record<string, string> = {
  confirmed_gap: "border-rose-400/30 bg-rose-400/10 text-rose-200",
  potential_gap: "border-orange-300/30 bg-orange-300/10 text-orange-200",
  ai_recommendation: "border-violet-300/30 bg-violet-400/10 text-violet-200",
  benchmark_observation: "border-sky-300/30 bg-sky-300/10 text-sky-200",
  missing_information: "border-slate-400/30 bg-slate-400/10 text-slate-300",
};
export function ClassBadge({ c }: { c: string }) {
  return <span className={`chip ${CLASS_STYLE[c] ?? ""}`}>{human(c)}</span>;
}

export function SeverityBadge({ s }: { s: string }) {
  const map: Record<string, [string, string]> = { high: [STATUS_COLOR.critical, "High"], medium: [STATUS_COLOR.serious, "Medium"], low: ["#94a3b8", "Low"] };
  const [color, label] = map[s] ?? ["#94a3b8", s];
  return <span className="chip border-white/10 text-slate-200"><AlertTriangle size={11} color={color} />{label}</span>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-white/10 px-6 py-10 text-center">
      <div className="text-sm font-medium text-slate-300">{title}</div>
      {children && <div className="mx-auto mt-2 max-w-md text-sm text-slate-500">{children}</div>}
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return <div className="flex items-center gap-2 py-8 text-sm text-slate-400"><Loader2 className="animate-spin" size={16} /> {label}…</div>;
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="rounded-lg border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">{error}</div>;
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-4 pt-16" onMouseDown={onClose}>
      <div className={`card w-full ${wide ? "max-w-4xl" : "max-w-lg"} shadow-2xl`} onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label={title}>
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-3">
          <h3 className="font-semibold text-white">{title}</h3>
          <button className="rounded p-1 text-slate-400 hover:bg-white/5" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

export function Tabs({ tabs, value, onChange }: { tabs: { key: string; label: string }[]; value: string; onChange: (k: string) => void }) {
  return (
    <div className="inline-flex rounded-lg border border-white/10 bg-ink-950/50 p-0.5">
      {tabs.map((t) => (
        <button key={t.key} type="button" onClick={() => onChange(t.key)}
          className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${value === t.key ? "bg-accent text-white" : "text-slate-400 hover:text-slate-200"}`}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Progress({ value, color = SERIES[0] }: { value: number; color?: string }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]" role="progressbar" aria-valuenow={Math.round(value * 100)}>
      <div className="h-full rounded-full" style={{ width: `${Math.max(2, value * 100)}%`, background: color }} />
    </div>
  );
}

/** Minimal, safe markdown: paragraphs, **bold**, *italic*, lists. No HTML injection. */
export function Markdown({ text }: { text: string }) {
  const blocks = text.split(/\n{2,}/);
  const inline = (s: string, key: number) => {
    const parts = s.split(/(\*\*[^*]+\*\*|\*[^*]+\*|_[^_]+_)/g);
    return (
      <span key={key}>
        {parts.map((p, i) =>
          p.startsWith("**") && p.endsWith("**") ? <strong key={i}>{p.slice(2, -2)}</strong>
            : (p.startsWith("*") && p.endsWith("*") && p.length > 2) || (p.startsWith("_") && p.endsWith("_") && p.length > 2) ? <em key={i}>{p.slice(1, -1)}</em>
              : p)}
      </span>
    );
  };
  return (
    <div className="prose-chat">
      {blocks.map((b, i) => {
        const lines = b.split("\n");
        const bullets = lines.filter((l) => /^\s*[-•]\s/.test(l));
        const nums = lines.filter((l) => /^\s*\d+\.\s/.test(l));
        if (bullets.length && bullets.length >= lines.length - 1) {
          const head = lines.length > bullets.length ? lines[0] : null;
          return <div key={i}>{head && <p>{inline(head, 0)}</p>}<ul>{bullets.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-•]\s/, ""), j)}</li>)}</ul></div>;
        }
        if (nums.length && nums.length >= lines.length - 1) {
          const head = lines.length > nums.length ? lines[0] : null;
          return <div key={i}>{head && <p>{inline(head, 0)}</p>}<ol>{nums.map((l, j) => <li key={j}>{inline(l.replace(/^\s*\d+\.\s/, ""), j)}</li>)}</ol></div>;
        }
        return <p key={i}>{lines.map((l, j) => <span key={j}>{inline(l, j)}{j < lines.length - 1 && <br />}</span>)}</p>;
      })}
    </div>
  );
}
