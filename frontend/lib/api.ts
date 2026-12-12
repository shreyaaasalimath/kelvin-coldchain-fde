// Thin typed client for the Kelvin API. Token kept in sessionStorage (cleared on tab close).
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type User = { sub: string; name: string; tenant: string; tenant_name?: string; roles: string[]; features?: Record<string, boolean> };

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return sessionStorage.getItem("kelvin_token");
}
export function setSession(token: string, user: User) {
  sessionStorage.setItem("kelvin_token", token);
  sessionStorage.setItem("kelvin_user", JSON.stringify(user));
}
export function getUser(): User | null {
  if (typeof window === "undefined") return null;
  const u = sessionStorage.getItem("kelvin_user");
  return u ? (JSON.parse(u) as User) : null;
}
export function logout() {
  sessionStorage.clear();
  // Full page load on purpose: it drops all in-memory state of the signed-out session.
  window.location.replace("/login");
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T = unknown>(path: string, init: RequestInit & { idempotencyKey?: string } = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json", ...(init.headers as Record<string, string>) };
  const t = getToken();
  if (t) headers.Authorization = `Bearer ${t}`;
  if (init.idempotencyKey) headers["Idempotency-Key"] = init.idempotencyKey;
  const r = await fetch(`${API}/api/v1${path}`, { ...init, headers });
  if (r.status === 401 && typeof window !== "undefined" && !path.startsWith("/auth")) logout();
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail ?? msg; } catch { /* non-JSON */ }
    throw new ApiError(r.status, typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.json() as Promise<T>;
}

/** Server-sent events over fetch, so the token travels in the Authorization header (never in the URL). */
export async function sse(
  path: string,
  body: unknown,
  onEvent: (event: string, data: unknown) => void,
  signal?: AbortSignal,
) {
  const headers: Record<string, string> = { Authorization: `Bearer ${getToken() ?? ""}`, Accept: "text/event-stream" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(`${API}/api/v1${path}`, {
    method: body === undefined ? "GET" : "POST", headers, signal,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok || !r.body) throw new ApiError(r.status, await r.text());
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const parts = buf.split(/\r?\n\r?\n/);
    buf = parts.pop() ?? "";
    for (const p of parts) {
      const ev = /event: (.*)/.exec(p)?.[1] ?? "message";
      const data = p.split(/\r?\n/).filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("\n");
      if (data) onEvent(ev.trim(), JSON.parse(data));
    }
  }
}

export const can = (u: User | null, ...roles: string[]) => !!u && u.roles.some((r) => roles.includes(r));
export const fmtDate = (s?: string | null) => (s ? new Date(s).toLocaleString() : "—");
export const usd = (n?: number | null) => (n == null ? "—" : n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 0 }));
