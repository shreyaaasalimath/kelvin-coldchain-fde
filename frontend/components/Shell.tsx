"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import clsx from "clsx";
import { API, getToken, getUser, logout, type User } from "@/lib/api";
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

export default function Shell({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [live, setLive] = useState<"connecting" | "live" | "offline">("connecting");
  const [toast, setToast] = useState<string | null>(null);
  const path = usePathname();
  const router = useRouter();

  useEffect(() => {
    const u = getUser();
    if (!u) { router.replace("/login"); return; }
    setUser(u);
    const es = new EventSource(`${API}/api/v1/stream?access_token=${encodeURIComponent(getToken() ?? "")}`);
    es.addEventListener("hello", () => setLive("live"));
    es.addEventListener("update", (e) => {
      const d = JSON.parse((e as MessageEvent).data);
      setToast(`${d.type}: ${d.status ?? d.decision ?? ""} ${d.case_id ? d.case_id.slice(0, 8) : ""}`);
      window.dispatchEvent(new CustomEvent("kelvin:update", { detail: d }));
      setTimeout(() => setToast(null), 4000);
    });
    es.onerror = () => setLive("offline");
    return () => es.close();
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
