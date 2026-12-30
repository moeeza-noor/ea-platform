// API client. All data in the UI comes from these calls — there is no demo data.
export type Session = {
  access_token: string;
  user: { id: string; email: string; full_name: string; is_platform_admin: boolean; is_consultant: boolean;
    mfa_enabled: boolean; sso_linked: boolean; has_password: boolean };
  session: { mfa: boolean };
  mfa_required_by_workspace: boolean;
  workspaces: Workspace[];
  current_workspace: Workspace | null;
  permissions: string[];
  deployment: { profile: "saas" | "dedicated"; features: Record<string, boolean>; llm_provider: string };
  partner: { id: string; name: string; status: string } | null;
};
export type Workspace = { id: string; name: string; slug: string; role: string; status: string; industry: string | null; via: string };

export type Entity = {
  id: string; entity_type: string; domain: string; name: string; description: string; state: string; status: string;
  lifecycle: string | null; attributes: Record<string, any>; confidence: number; source: string; source_ref: Record<string, any>;
  owner: string; version: number; created_at: string; updated_at: string; completeness: number; missing: string[];
  relationship_count?: number;
};

const KEY = "vea.session";

export function loadSession(): Session | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}
export function saveSession(s: Session | null) {
  if (s) localStorage.setItem(KEY, JSON.stringify(s));
  else localStorage.removeItem(KEY);
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function headers(extra: Record<string, string> = {}): Record<string, string> {
  const s = loadSession();
  const h: Record<string, string> = { ...extra };
  if (s?.access_token) h["Authorization"] = `Bearer ${s.access_token}`;
  if (s?.current_workspace) h["X-Tenant-Id"] = s.current_workspace.id;
  return h;
}

async function handle(res: Response) {
  if (res.status === 401) {
    saveSession(null);
    window.dispatchEvent(new Event("vea:logout"));
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: any) => d.msg).join("; ") : msg;
    } catch { /* not json */ }
    throw new ApiError(res.status, msg);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}

export const api = {
  get: <T = any>(path: string, params?: Record<string, any>): Promise<T> => {
    const q = params ? "?" + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => [k, String(v)])) : "";
    return fetch(`/api${path}${q}`, { headers: headers() }).then(handle);
  },
  post: <T = any>(path: string, body?: any): Promise<T> =>
    fetch(`/api${path}`, { method: "POST", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body ?? {}) }).then(handle),
  patch: <T = any>(path: string, body: any): Promise<T> =>
    fetch(`/api${path}`, { method: "PATCH", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body) }).then(handle),
  del: <T = any>(path: string): Promise<T> => fetch(`/api${path}`, { method: "DELETE", headers: headers() }).then(handle),
  upload: <T = any>(path: string, file: File, fields: Record<string, string> = {}): Promise<T> => {
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(fields).forEach(([k, v]) => fd.append(k, v));
    return fetch(`/api${path}`, { method: "POST", headers: headers(), body: fd }).then(handle);
  },
  async download(path: string, params?: Record<string, string>) {
    const q = params ? "?" + new URLSearchParams(params) : "";
    const res = await fetch(`/api${path}${q}`, { headers: headers() });
    if (!res.ok) await handle(res);
    const blob = await res.blob();
    const cd = res.headers.get("content-disposition") || "";
    const name = /filename="([^"]+)"/.exec(cd)?.[1] || "download";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
  /** Stream an agent turn over Server-Sent Events. */
  async stream(path: string, body: any, onEvent: (ev: any) => void, signal?: AbortSignal) {
    const res = await fetch(`/api${path}`, {
      method: "POST", headers: headers({ "Content-Type": "application/json", Accept: "text/event-stream" }), body: JSON.stringify(body), signal,
    });
    if (!res.ok || !res.body) await handle(res);
    const reader = res.body!.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        const data = block.split("\n").filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("");
        if (data) onEvent(JSON.parse(data));
      }
    }
  },
};
