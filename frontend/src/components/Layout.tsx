import {
  Activity, BarChart3, Boxes, Building2, ClipboardCheck, Cpu, Database, FileText, GitBranch, Handshake, LayoutDashboard,
  LogOut, Map, MessageSquareText, Network, Settings, ShieldCheck, Target,
} from "lucide-react";
import { type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useApi, useSession } from "../lib/session";
import { EntityDrawer } from "./EntityDrawer";

const NAV = [
  { to: "/", label: "Executive Overview", icon: LayoutDashboard },
  { to: "/agent", label: "Architecture Agent", icon: MessageSquareText },
  { to: "/business", label: "Business Architecture", icon: Building2 },
  { to: "/applications", label: "Application Architecture", icon: Boxes },
  { to: "/information", label: "Information Architecture", icon: Database },
  { to: "/integration", label: "Integration Architecture", icon: Network },
  { to: "/technology", label: "Technology Architecture", icon: Cpu },
  { to: "/repository", label: "Architecture Repository", icon: GitBranch },
  { to: "/analysis", label: "Architecture Analysis", icon: BarChart3 },
  { to: "/gaps", label: "Gap Analysis", icon: Target },
  { to: "/roadmap", label: "Transformation Roadmap", icon: Map },
  { to: "/reports", label: "Reports", icon: FileText },
  { to: "/governance", label: "Governance", icon: ClipboardCheck },
  { to: "/admin", label: "Administration", icon: Settings },
];

export function Layout({ children }: { children: ReactNode }) {
  const { session, logout, switchWorkspace } = useSession();
  const { data: open } = useApi<any[]>(session?.current_workspace ? "/proposals" : null, { status: "open", limit: 200 });
  if (!session) return null;
  const ws = session.current_workspace;
  const pending = open?.reduce((n, p) => n + p.operations.filter((o: any) => o.decision === "pending" || o.decision === "applied_as_draft").length, 0) ?? 0;

  return (
    <div className="flex h-full">
      <aside className="flex w-64 shrink-0 flex-col border-r border-white/[0.06] bg-ink-950/70">
        <div className="flex items-center gap-2.5 px-5 py-5">
          <div className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-accent to-cyanx shadow-glow"><Activity size={18} className="text-white" /></div>
          <div className="leading-tight">
            <div className="text-sm font-semibold text-white">Virtual Enterprise</div>
            <div className="text-sm font-semibold text-accent-300">Architect</div>
          </div>
        </div>
        <div className="px-3 pb-3">
          <label className="sr-only" htmlFor="ws">Workspace</label>
          <select id="ws" className="input !py-1.5 text-xs" value={ws?.id ?? ""} onChange={(e) => switchWorkspace(e.target.value)} disabled={!session.workspaces.length}>
            {!ws && <option value="">{session.workspaces.length ? "Select a workspace" : "No workspace"}</option>}
            {session.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}{w.via === "consultant_grant" ? " (consultant)" : ""}</option>)}
          </select>
          {ws && ws.status !== "active" && <div className="mt-2 rounded-md bg-amber-400/10 px-2 py-1 text-[11px] text-amber-200">Workspace is {ws.status.replace("_", "-")}: exports remain available.</div>}
        </div>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 pb-4">
          {ws && NAV.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"}
              className={({ isActive }) => `group flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] transition ${isActive ? "bg-accent/15 text-white shadow-[inset_2px_0_0_#6c7bff]" : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-200"}`}>
              <Icon size={16} className="shrink-0" />
              <span className="flex-1 truncate">{label}</span>
              {to === "/governance" && pending > 0 && <span className="rounded-full bg-amber-400/20 px-1.5 text-[10px] font-semibold text-amber-200">{pending}</span>}
            </NavLink>
          ))}
          {session.user.is_platform_admin && session.deployment.features.platform_console && (
            <NavLink to="/platform" className={({ isActive }) => `mt-3 flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] ${isActive ? "bg-accent/15 text-white" : "text-slate-400 hover:bg-white/[0.04]"}`}>
              <ShieldCheck size={16} />Platform Console</NavLink>
          )}
          {session.deployment.features.partners && (
            <NavLink to="/partner" className={({ isActive }) => `flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] ${isActive ? "bg-accent/15 text-white" : "text-slate-400 hover:bg-white/[0.04]"}`}>
              <Handshake size={16} />Partner Portal</NavLink>
          )}
        </nav>
        <div className="border-t border-white/[0.06] p-3">
          <div className="flex items-center gap-2.5 rounded-lg px-2 py-1.5">
            <div className="grid h-8 w-8 place-items-center rounded-full bg-ink-700 text-xs font-semibold text-white">{session.user.full_name.slice(0, 2).toUpperCase()}</div>
            <div className="min-w-0 flex-1 leading-tight">
              <div className="truncate text-xs font-medium text-slate-200">{session.user.full_name}</div>
              <div className="truncate text-[11px] text-slate-500">{ws?.role ?? (session.user.is_platform_admin ? "operator" : "no workspace")} · {session.deployment.profile === "saas" ? "Cloud" : "Dedicated"}</div>
            </div>
            <button onClick={logout} title="Sign out" aria-label="Sign out" className="rounded p-1.5 text-slate-400 hover:bg-white/5 hover:text-white"><LogOut size={15} /></button>
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[1500px] px-8 py-7">{children}</div>
      </main>
      <EntityDrawer />
    </div>
  );
}

