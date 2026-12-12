"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import clsx from "clsx";
import { ApiError, getUser, logout, sse, type User } from "@/lib/api";
import { Simulated } from "./ui";

const NAV = [
  { href: "/dashboard", label: "Dashboard", roles: [] },
  { href: "/cases", label: "Cases", roles: [] },
  { href: "/live", label: "Live shipments", roles: [] },
  { href: "/knowledge", label: "Knowledge & profiles", roles: [] },
  { href: "/integrations", label: "Integrations", roles: [] },
  { href: "/audit", label: "Audit log", roles: ["auditor", "qa_approver", "tenant_admin"] },
  { href: "/evals", label: "Evaluation & cost", roles: [] },
  { href: "/settings", label: "Tenant settings", roles: [] },
];

const noSubscribe = () => () => {};
const readUserJson = () => (typeof window === "undefined" ? null : sessionStorage.getItem("kelvin_user"));

export default function Shell({ children }: { children: ReactNode }) {
  // sessionStorage only exists in the browser; the server snapshot is null, so the first client render matches SSR.
  const userJson = useSyncExternalStore(noSubscribe, readUserJson, () => null);
  const user = useMemo<User | null>(() => (userJson ? (JSON.parse(userJson) as User) : null), [userJson]);
  const [live, setLive] = useState<"connecting" | "live" | "offline">("connecting");
  const [toast, setToast] = useState<string | null>(null);
  const path = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (!getUser()) { router.replace("/login"); return; }
    // Live updates over fetch-based SSE so the token goes in the Authorization header, never in the URL.
    const ctrl = new AbortController();
    let retry = 1000;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const connect = () => {
      sse("/stream", undefined, (ev, data) => {
        if (ev === "hello") { setLive("live"); retry = 1000; }
        if (ev === "update") {
          const d = data as { type?: string; status?: string; decision?: string; case_id?: string };
          setToast(`${d.type}: ${d.status ?? d.decision ?? ""} ${d.case_id ? d.case_id.slice(0, 8) : ""}`);
          window.dispatchEvent(new CustomEvent("kelvin:update", { detail: d }));
          setTimeout(() => setToast(null), 4000);
        }
      }, ctrl.signal)
        .catch((e) => { if (e instanceof ApiError && e.status === 401) logout(); })
        .finally(() => {
          if (ctrl.signal.aborted) return;
          setLive("offline");
          timer = setTimeout(connect, retry);
          retry = Math.min(retry * 2, 30000);
        });
    };
    connect();
    return () => { ctrl.abort(); clearTimeout(timer); };
  }, [router]);

  if (!user) return null;
  return (
    <div className="flex min-h-screen">
      <aside className="w-60 shrink-0 border-r border-slate-200 bg-white">
        <div className="border-b border-slate-200 p-4">
          <div className="text-lg font-bold text-ink">❄ Kelvin</div>
          <div className="text-xs text-slate-500">Excursion disposition</div>
        </div>
        <nav className="p-2">
          {NAV.filter((n) => !n.roles.length || n.roles.some((r) => user.roles.includes(r))).map((n) => (
            <Link key={n.href} href={n.href}
              className={clsx("block rounded-lg px-3 py-2 text-sm", path?.startsWith(n.href) ? "bg-frost font-semibold text-brand-700" : "text-slate-600 hover:bg-slate-100")}>
              {n.label}
            </Link>
          ))}
        </nav>
      </aside>
      <div className="flex-1">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3">
          <div className="flex items-center gap-3">
            <span className="font-semibold text-ink">{user.tenant_name ?? user.tenant}</span><Simulated />
          </div>
          <div className="flex items-center gap-4 text-sm">
            <span className="flex items-center gap-1 text-xs text-slate-500">
              <span className={clsx("h-2 w-2 rounded-full", live === "live" ? "bg-emerald-500" : live === "offline" ? "bg-rose-500" : "bg-amber-400")} />
              {live === "live" ? "live updates" : live}
            </span>
            <span>{user.name} · <span className="text-slate-500">{user.roles.join(", ")}</span></span>
            <button className="btn-ghost" onClick={logout}>Sign out</button>
          </div>
        </header>
        <main className="space-y-4 p-6">{children}</main>
      </div>
      {toast && <div className="fixed bottom-4 right-4 rounded-lg bg-ink px-4 py-2 text-sm text-white shadow-lg">{toast}</div>}
    </div>
  );
}
