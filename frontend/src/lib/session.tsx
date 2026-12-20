import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, loadSession, saveSession, type Session } from "./api";

type Meta = {
  entity_types: { key: string; label: string; plural: string; domain: string; lifecycle: boolean; key_attrs: string[];
    attrs: { name: string; label: string; options: string[]; kind: string }[] }[];
  relationship_types: { key: string; label: string; inverse_label: string; sources: string[]; targets: string[] }[];
  statuses: string[]; states: string[]; lifecycles: string[]; domains: string[];
  industries: { key: string; label: string }[];
};

type Ctx = {
  session: Session | null;
  setSession: (s: Session | null) => void;
  logout: () => void;
  switchWorkspace: (id: string) => Promise<void>;
  can: (perm: string) => boolean;
  meta: Meta | null;
  typeLabel: (t: string) => string;
  openEntity: (id: string | null) => void;
  entityId: string | null;
  refreshKey: number;
  bump: () => void;
};

const SessionCtx = createContext<Ctx>(null as unknown as Ctx);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSessionState] = useState<Session | null>(loadSession());
  const [meta, setMeta] = useState<Meta | null>(null);
  const [entityId, setEntityId] = useState<string | null>(null);
  const [refreshKey, setRefresh] = useState(0);

  const setSession = useCallback((s: Session | null) => {
    saveSession(s);
    setSessionState(s);
  }, []);
  const logout = useCallback(() => setSession(null), [setSession]);

  useEffect(() => {
    const h = () => setSessionState(null);
    window.addEventListener("vea:logout", h);
    return () => window.removeEventListener("vea:logout", h);
  }, []);

  useEffect(() => {
    if (session?.current_workspace) {
      api.get<Meta>("/metamodel").then(setMeta).catch(() => setMeta(null));
      api.get<Session>("/auth/me").then((s) => setSession({ ...s })).catch(() => undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.current_workspace?.id]);

  const value = useMemo<Ctx>(() => ({
    session, setSession, logout, meta, entityId, refreshKey,
    switchWorkspace: async (id: string) => {
      const s = await api.post<Session>("/auth/switch", { tenant_id: id });
      setSession(s);
      setRefresh((k) => k + 1);
    },
    can: (perm: string) => !!session?.permissions.includes(perm),
    typeLabel: (t: string) => meta?.entity_types.find((x) => x.key === t)?.label ?? t.replace(/_/g, " "),
    openEntity: setEntityId,
    bump: () => setRefresh((k) => k + 1),
  }), [session, setSession, logout, meta, entityId, refreshKey]);

  return <SessionCtx.Provider value={value}>{children}</SessionCtx.Provider>;
}

export const useSession = () => useContext(SessionCtx);

/** Small data-fetching hook that re-runs when deps or the global refresh key change. */
export function useApi<T>(path: string | null, params?: Record<string, any>, deps: any[] = []) {
  const { refreshKey } = useSession();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const key = JSON.stringify(params ?? {});
  const load = useCallback(() => {
    if (!path) return;
    setLoading(true);
    api.get<T>(path, params)
      .then((d) => { setData(d); setError(null); })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, key]);
  useEffect(load, [load, refreshKey, ...deps]);
  return { data, error, loading, reload: load, setData };
}
