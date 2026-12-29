import { useState } from "react";
import { api, type Session } from "../lib/api";
import { useSession } from "../lib/session";
import { Card, ErrorNote, PageHeader } from "../components/ui";
import { Field } from "./Auth";

export function NoWorkspace() {
  const { setSession } = useSession();
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <div>
      <PageHeader title="No workspace yet" subtitle="You are not a member of any architecture workspace." />
      <Card title="Create a workspace" className="max-w-lg">
        <p className="mb-4 text-sm text-slate-400">Ask a workspace administrator to invite you, or create your own workspace.</p>
        <form className="space-y-3" onSubmit={async (e) => {
          e.preventDefault(); setErr(null);
          try { setSession(await api.post<Session>("/auth/workspaces", { name })); } catch (ex: any) { setErr(ex.message); }
        }}>
          <Field label="Organisation name"><input className="input" required minLength={2} value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <ErrorNote error={err} />
          <button className="btn-primary">Create workspace</button>
        </form>
      </Card>
    </div>
  );
}
