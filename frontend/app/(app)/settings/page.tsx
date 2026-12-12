"use client";
import { useEffect, useState } from "react";
import { api, can, getUser } from "@/lib/api";
import { ErrorBox, Json, Section } from "@/components/ui";
import { errMsg, type TenantConfig } from "@/lib/types";

export default function Settings() {
  const [c, setC] = useState<TenantConfig | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const user = getUser();
  const load = () => api<TenantConfig>("/config").then(setC).catch((e) => setErr(errMsg(e)));
  useEffect(() => { load(); }, []);
  const toggle = async (flag: string, enabled: boolean) => { try { await api("/config/flags", { method: "PUT", body: JSON.stringify({ flag, enabled }) }); load(); } catch (e) { setErr(errMsg(e)); } };
  if (!c) return err ? <ErrorBox error={err} /> : <div>Loading…</div>;
  const m = c.manifest;
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">Tenant configuration — {m.name}</h1>
      <p className="text-sm text-slate-600">Everything customer-specific lives in <code>tenants/{m.slug}.yaml</code>: the same platform code serves every customer.</p>
      <ErrorBox error={err} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="Feature flags">{Object.entries(m.features).map(([k, v]) => (
          <label key={k} className="flex items-center justify-between border-b py-2 text-sm last:border-0"><span className="font-mono">{k}</span>
            <input type="checkbox" checked={c.flag_overrides[k] ?? v} disabled={!can(user, "tenant_admin")} onChange={(e) => toggle(k, e.target.checked)} /></label>))}
          {!can(user, "tenant_admin") && <p className="mt-2 text-xs text-slate-500">Read-only: tenant_admin role required.</p>}
        </Section>
        <Section title="Business rules"><Json v={m.rules} /></Section>
        <Section title="Ingestion"><Json v={m.ingestion} /></Section>
        <Section title="Write-back targets & LLM policy"><Json v={{ actions: m.actions, llm: m.llm }} /></Section>
      </div>
    </>
  );
}
