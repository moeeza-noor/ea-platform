import { ShieldAlert } from "lucide-react";
import { AccountSecurity } from "../components/AccountSecurity";
import { useSession } from "../lib/session";

/** Shown when the current workspace requires two-step verification and this session was not established with it. */
export function MfaRequired() {
  const { session, logout } = useSession();
  const enrolled = session?.user.mfa_enabled;
  return (
    <div className="mx-auto max-w-5xl p-6">
      <div className="card mb-6 flex items-start gap-3 p-5">
        <ShieldAlert size={20} className="mt-0.5 text-amber-300" />
        <div>
          <h1 className="text-lg font-semibold text-white">{session?.current_workspace?.name} requires two-step verification</h1>
          <p className="mt-1 text-sm text-slate-400">
            {enrolled && !session?.session?.mfa ? "Sign out and sign in again with your authenticator code to continue."
              : enrolled ? "Two-step verification is on. Save your recovery codes, then continue."
              : "Set it up below. You will continue with a verified session as soon as it is on."}
          </p>
        </div>
        <button className="btn-ghost ml-auto" onClick={logout}>Sign out</button>
      </div>
      {/* stays mounted after enrolment so the new recovery codes can be saved before continuing */}
      <AccountSecurity />
    </div>
  );
}
