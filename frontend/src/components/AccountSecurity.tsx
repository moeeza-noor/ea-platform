import { Copy, KeyRound, LogOut, ShieldCheck, ShieldOff } from "lucide-react";
import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { api, type Session } from "../lib/api";
import { useSession } from "../lib/session";
import { Field } from "../pages/Auth";
import { Card, ErrorNote } from "./ui";

/** Password, two-step verification (TOTP) and session controls for the signed-in user. */
export function AccountSecurity() {
  const { session } = useSession();
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <MfaCard />
      <div className="space-y-6">
        {session?.user.has_password ? <PasswordCard /> : (
          <Card title="Password"><p className="text-sm text-slate-400">You sign in with your organisation's single sign-on; there is no password for this account.</p></Card>
        )}
        <SessionsCard />
      </div>
    </div>
  );
}

function MfaCard() {
  const { session, setSession } = useSession();
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [afterCodes, setAfterCodes] = useState<Session | null>(null);
  const enabled = session?.user.mfa_enabled;

  useEffect(() => {
    if (setup) QRCode.toDataURL(setup.otpauth_uri, { margin: 1, width: 196 }).then(setQr).catch(() => setQr(null));
  }, [setup]);

  async function run(fn: () => Promise<void>) {
    setErr(null); setBusy(true);
    try { await fn(); } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  }
  const start = () => run(async () => { setSetup(await api.post("/auth/mfa/setup")); setCode(""); });
  const enable = () => run(async () => {
    const r = await api.post<Session & { recovery_codes: string[] }>("/auth/mfa/enable", { code });
    const { recovery_codes, ...s } = r;
    if (session?.mfa_required_by_workspace) {
      // Use the new session at once (the old token is revoked) but stay on the gate until the codes are saved.
      setSession({ ...s, mfa_required_by_workspace: true });
      setAfterCodes(s);
    } else setSession(s);
    setCodes(recovery_codes); setSetup(null); setCode("");
  });
  const disable = () => run(async () => {
    setSession(await api.post<Session>("/auth/mfa/disable", { code, password }));
    setCode(""); setPassword(""); setCodes(null);
  });
  const regenerate = () => run(async () => {
    setCodes((await api.post<{ recovery_codes: string[] }>("/auth/mfa/recovery-codes", { code })).recovery_codes);
    setCode("");
  });

  return (
    <Card title="Two-step verification">
      <div className="mb-4 flex items-center gap-2 text-sm">
        {enabled ? <><ShieldCheck size={16} className="text-emerald-300" /><span className="text-emerald-200">On — sign-in needs a code from your authenticator app.</span></>
          : <><ShieldOff size={16} className="text-amber-300" /><span className="text-slate-300">Off — your password alone protects this account.</span></>}
      </div>

      {codes && (
        <div className="mb-4 rounded-lg border border-amber-400/30 bg-amber-400/5 p-4">
          <p className="text-sm font-medium text-amber-200">Save these recovery codes now</p>
          <p className="mt-1 text-xs text-slate-400">Each works once if you lose your device. They are not shown again.</p>
          <div className="mt-3 grid grid-cols-2 gap-1 font-mono text-sm text-slate-100">{codes.map((c) => <span key={c}>{c}</span>)}</div>
          <div className="mt-3 flex gap-2">
            <button type="button" className="btn-ghost" onClick={() => navigator.clipboard?.writeText(codes.join("\n"))}><Copy size={14} />Copy</button>
            {afterCodes && <button type="button" className="btn-primary" onClick={() => setSession(afterCodes)}>I have saved them — continue</button>}
          </div>
        </div>
      )}

      {!enabled && !setup && (
        <>
          <p className="text-sm text-slate-400">Use an authenticator app (Microsoft Authenticator, Google Authenticator, 1Password, FreeOTP…). It works offline; nothing is sent to a third party.</p>
          <button className="btn-primary mt-4" disabled={busy} onClick={start}><KeyRound size={15} />Set up</button>
        </>
      )}

      {!enabled && setup && (
        <div className="space-y-4">
          <p className="text-sm text-slate-400">1. Scan this code with your authenticator app, or enter the key manually.</p>
          <div className="flex flex-wrap items-center gap-4">
            {qr && <img src={qr} alt="Authenticator set-up QR code" className="rounded-md bg-white p-1" width={196} height={196} />}
            <div className="min-w-0">
              <p className="text-xs text-slate-500">Key</p>
              <p className="break-all font-mono text-sm text-slate-200">{setup.secret.match(/.{1,4}/g)?.join(" ")}</p>
            </div>
          </div>
          <Field label="2. Enter the 6-digit code it shows">
            <input className="input font-mono tracking-widest" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code} onChange={(e) => setCode(e.target.value)} />
          </Field>
          <ErrorNote error={err} />
          <div className="flex gap-2">
            <button className="btn-primary" disabled={busy || code.replace(/\D/g, "").length !== 6} onClick={enable}>Turn on</button>
            <button className="btn-ghost" onClick={() => setSetup(null)}>Cancel</button>
          </div>
        </div>
      )}

      {enabled && (
        <div className="space-y-3">
          <Field label="Code from your app (or a recovery code)">
            <input className="input font-mono tracking-widest" autoComplete="one-time-code" maxLength={20} value={code} onChange={(e) => setCode(e.target.value)} />
          </Field>
          {session?.user.has_password && (
            <Field label="Password (to turn off)">
              <input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
          )}
          <ErrorNote error={err} />
          <div className="flex flex-wrap gap-2">
            <button className="btn-ghost" disabled={busy || !code.trim()} onClick={regenerate}>New recovery codes</button>
            <button className="btn-ghost text-rose-300" disabled={busy || !code.trim()} onClick={disable}>Turn off</button>
          </div>
        </div>
      )}
    </Card>
  );
}

function PasswordCard() {
  const { session, setSession } = useSession();
  const [form, setForm] = useState({ current_password: "", new_password: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  return (
    <Card title="Password">
      <p className="mb-4 text-sm text-slate-400">{session?.user.full_name} · {session?.user.email}</p>
      <form className="space-y-3" onSubmit={async (e) => {
        e.preventDefault(); setErr(null); setMsg(null);
        try {
          setSession(await api.post<Session>("/auth/password", form));  // other sessions are signed out
          setMsg("Password changed. You were signed out everywhere else.");
          setForm({ current_password: "", new_password: "" });
        } catch (ex: any) { setErr(ex.message); }
      }}>
        <Field label="Current password"><input className="input" type="password" autoComplete="current-password" value={form.current_password} onChange={(e) => setForm({ ...form, current_password: e.target.value })} /></Field>
        <Field label="New password" hint="At least 10 characters, with an uppercase letter and a digit."><input className="input" type="password" autoComplete="new-password" value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} /></Field>
        <ErrorNote error={err} />
        {msg && <p className="text-sm text-emerald-300">{msg}</p>}
        <button className="btn-primary">Change password</button>
      </form>
    </Card>
  );
}

function SessionsCard() {
  const { logout } = useSession();
  const [err, setErr] = useState<string | null>(null);
  return (
    <Card title="Sessions">
      <p className="text-sm text-slate-400">Lost a device or signed in on a shared computer? End every session, including this one.</p>
      <ErrorNote error={err} />
      <button className="btn-ghost mt-4" onClick={async () => {
        try { await api.post("/auth/logout-everywhere"); logout(); } catch (e: any) { setErr(e.message); }
      }}><LogOut size={15} />Sign out everywhere</button>
    </Card>
  );
}
