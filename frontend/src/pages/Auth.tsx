import { Activity, KeyRound, Lock, ServerCog } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { api, type Session } from "../lib/api";
import { useSession } from "../lib/session";
import { ErrorNote } from "../components/ui";

type PublicConfig = { profile: string; features: Record<string, boolean>; registration: boolean; sso: { enabled: boolean; label: string };
  industries: { key: string; label: string }[] };
type LoginResult = Session | { mfa_required: true; mfa_token: string };

export function AuthPage() {
  const { setSession } = useSession();
  const [cfg, setCfg] = useState<PublicConfig | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [form, setForm] = useState({ email: "", password: "", full_name: "", organization: "", industry: "", referral_code: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");

  useEffect(() => {
    api.get<PublicConfig>("/config").then(setCfg).catch(() => setCfg(null));
    // Return from single sign-on: the one-time token comes in the URL fragment, which never reaches a server.
    const hash = new URLSearchParams(window.location.hash.slice(1));
    if (hash.get("sso") || hash.get("sso_error")) window.history.replaceState(null, "", window.location.pathname);
    if (hash.get("sso_error")) setError(hash.get("sso_error"));
    if (hash.get("sso")) {
      setBusy(true);
      api.post<Session>("/auth/oidc/exchange", { token: hash.get("sso") }).then(setSession)
        .catch((e) => setError(e.message)).finally(() => setBusy(false));
    }
    const ref = new URLSearchParams(window.location.search).get("ref");
    if (ref) { setMode("register"); setForm((f) => ({ ...f, referral_code: ref })); }
  }, []);

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mfaToken) {
        setSession(await api.post<Session>("/auth/login/mfa", { mfa_token: mfaToken, code }));
        return;
      }
      const s: LoginResult = mode === "login"
        ? await api.post<LoginResult>("/auth/login", { email: form.email, password: form.password })
        : await api.post<Session>("/auth/register", { ...form, industry: form.industry || null, referral_code: form.referral_code || null });
      if ("mfa_required" in s) { setMfaToken(s.mfa_token); setCode(""); }
      else setSession(s);
    } catch (err: any) {
      if (mfaToken && /expired/i.test(err.message)) setMfaToken(null);
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const dedicated = cfg?.profile === "dedicated";
  return (
    <div className="grid min-h-full lg:grid-cols-2">
      <section className="relative hidden overflow-hidden border-r border-white/5 bg-ink-950 p-12 lg:flex lg:flex-col lg:justify-between">
        <div className="pointer-events-none absolute -left-40 -top-40 h-[520px] w-[520px] rounded-full bg-accent/20 blur-3xl" />
        <div className="relative flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-accent to-cyanx shadow-glow"><Activity size={20} className="text-white" /></div>
          <span className="text-lg font-semibold text-white">Virtual Enterprise Architect</span>
        </div>
        <div className="relative max-w-lg">
          <h1 className="text-4xl font-semibold leading-tight text-white">Describe your enterprise.<br /><span className="text-accent-300">Get a living architecture.</span></h1>
          <p className="mt-5 text-slate-400">Talk to a team of architecture agents. Every fact you share becomes a governed, versioned record in your repository — dashboards, diagrams, gap analysis and roadmaps are generated from it, never from templates.</p>
          <ul className="mt-8 space-y-3 text-sm text-slate-300">
            <li className="flex gap-2"><Lock size={16} className="mt-0.5 text-accent-300" />Strict workspace isolation; nothing is shared between customers.</li>
            <li className="flex gap-2"><ServerCog size={16} className="mt-0.5 text-accent-300" />Available as a cloud service or fully on your own infrastructure, offline-capable.</li>
          </ul>
        </div>
        <p className="relative text-xs text-slate-500">{dedicated ? "Dedicated deployment — your data stays in your environment." : "Cloud service"}</p>
      </section>
      <section className="flex items-center justify-center p-6">
        {mfaToken ? (
          <form onSubmit={submit} className="card w-full max-w-md space-y-4 p-7">
            <div>
              <h2 className="flex items-center gap-2 text-xl font-semibold text-white"><KeyRound size={18} className="text-accent-300" />Two-step verification</h2>
              <p className="mt-1 text-sm text-slate-400">Enter the 6-digit code from your authenticator app, or one of your recovery codes.</p>
            </div>
            <Field label="Code">
              <input className="input font-mono tracking-widest" autoFocus required inputMode="numeric" autoComplete="one-time-code"
                     maxLength={20} value={code} onChange={(e) => setCode(e.target.value)} />
            </Field>
            <ErrorNote error={error} />
            <button className="btn-primary w-full justify-center" disabled={busy || !code.trim()}>{busy ? "Checking…" : "Verify"}</button>
            <button type="button" className="w-full text-center text-sm text-slate-400 hover:text-slate-200" onClick={() => { setMfaToken(null); setError(null); }}>Back</button>
          </form>
        ) : (
        <form onSubmit={submit} className="card w-full max-w-md space-y-4 p-7">
          <div>
            <h2 className="text-xl font-semibold text-white">{mode === "login" ? "Sign in" : "Create your workspace"}</h2>
            <p className="mt-1 text-sm text-slate-400">{mode === "login" ? "Welcome back." : "Start with a trial workspace. You can invite your team later."}</p>
          </div>
          {mode === "register" && (
            <>
              <Field label="Full name"><input className="input" required minLength={2} value={form.full_name} onChange={set("full_name")} autoComplete="name" /></Field>
              <Field label="Organization"><input className="input" required minLength={2} value={form.organization} onChange={set("organization")} autoComplete="organization" /></Field>
              <Field label="Industry (optional)">
                <select className="input" value={form.industry} onChange={set("industry")}>
                  <option value="">Detect from conversation</option>
                  {cfg?.industries.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}
                </select>
              </Field>
            </>
          )}
          <Field label="Email"><input className="input" type="email" required value={form.email} onChange={set("email")} autoComplete="email" /></Field>
          <Field label="Password" hint={mode === "register" ? "At least 10 characters, with an uppercase letter and a digit." : undefined}>
            <input className="input" type="password" required value={form.password} onChange={set("password")} autoComplete={mode === "login" ? "current-password" : "new-password"} />
          </Field>
          {mode === "register" && form.referral_code && <p className="text-xs text-slate-400">Referral code: <span className="font-mono text-slate-200">{form.referral_code}</span></p>}
          <ErrorNote error={error} />
          <button className="btn-primary w-full justify-center" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create workspace"}</button>
          {mode === "login" && cfg?.sso.enabled && (
            <>
              <div className="flex items-center gap-3 text-[11px] uppercase tracking-wide text-slate-500"><span className="h-px flex-1 bg-white/10" />or<span className="h-px flex-1 bg-white/10" /></div>
              <a className="btn-ghost w-full justify-center" href="/api/auth/oidc/start"><Lock size={15} />{cfg.sso.label}</a>
            </>
          )}
          {cfg?.registration !== false && (
            <p className="text-center text-sm text-slate-400">
              {mode === "login" ? "New here? " : "Already have an account? "}
              <button type="button" className="text-accent-300 hover:underline" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(null); }}>
                {mode === "login" ? "Create a workspace" : "Sign in"}
              </button>
            </p>
          )}
        </form>
        )}
      </section>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-slate-300">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-500">{hint}</span>}
    </label>
  );
}
