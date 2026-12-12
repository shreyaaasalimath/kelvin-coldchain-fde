"use client";
import { useEffect, useState } from "react";
import { api, can, fmtDate, getUser } from "@/lib/api";
import { Badge, ErrorBox, Json, Section } from "@/components/ui";
import { errMsg, type Integrations as IntegrationsData, type OutboxRow, type ReconcileResult } from "@/lib/types";

export default function Integrations() {
  const [d, setD] = useState<IntegrationsData | null>(null);
  const [dead, setDead] = useState<OutboxRow[]>([]);
  const [recon, setRecon] = useState<ReconcileResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const user = getUser();
  const load = () => { api<IntegrationsData>("/integrations").then(setD).catch((e) => setErr(errMsg(e))); api<OutboxRow[]>("/outbox?status=dead").then(setDead).catch(() => {}); };
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, []);
  const replay = async (id: string) => { try { await api(`/outbox/${id}/replay`, { method: "POST" }); load(); } catch (e) { setErr(errMsg(e)); } };
  const reconcile = async () => { try { setRecon(await api<ReconcileResult>("/integrations/reconcile", { method: "POST" })); } catch (e) { setErr(errMsg(e)); } };
  if (!d) return err ? <ErrorBox error={err} /> : <div>Loading…</div>;
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">Integrations</h1>
      <ErrorBox error={err} />
      <div className="grid gap-4 lg:grid-cols-4">
        <Section title="Inbound source"><div className="text-sm"><b>{d.source.adapter}</b><div>units {d.source.unit} · {d.source.timestamps}</div><div className="text-xs text-amber-700">{d.source.mode}</div></div></Section>
        {d.targets.map((t) => (
          <Section key={t.target} title={`${t.target} → ${t.adapter}`}>
            <div className="space-y-1 text-sm"><div>circuit: <Badge v={t.circuit} /></div><div className="text-xs">{Object.entries(t.outbox).map(([k, v]) => `${v} ${k}`).join(" · ") || "no messages"}</div><div className="text-xs text-amber-700">{t.mode}</div></div>
          </Section>))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="LLM routing policy"><Json v={d.llm} /></Section>
        <Section title="Workers & reconciliation" right={can(user, "tenant_admin") && <button className="btn-ghost" onClick={reconcile}>Run ERP reconciliation</button>}>
          <div className="text-sm">mock enterprise: <Badge v={d.mock_enterprise === "ok" ? "CLOSED" : "ACTION_FAILED"} /> jobs: {Object.entries(d.jobs).map(([k, v]) => `${v} ${k}`).join(" · ")}</div>
          {recon && <div className="mt-2"><Json v={recon} /></div>}
        </Section>
      </div>
      <Section title={`Dead-letter queue (${dead.length})`}>
        {dead.length === 0 ? <p className="text-sm text-slate-500">Empty. Failed deliveries land here after exhausting retries or on permanent (4xx) errors.</p> :
          <table className="w-full text-sm"><thead><tr><th className="th">When</th><th className="th">Adapter</th><th className="th">Action</th><th className="th">Attempts</th><th className="th">Last error</th><th className="th"></th></tr></thead>
            <tbody className="divide-y">{dead.map((m) => (<tr key={m.id}><td className="td text-xs">{fmtDate(m.created_at)}</td><td className="td">{m.adapter}</td><td className="td">{m.action}</td><td className="td">{m.attempts}</td><td className="td text-xs text-rose-700">{m.last_error}</td>
              <td className="td">{can(user, "tenant_admin") && <button className="btn-ghost" onClick={() => replay(m.id)}>Replay</button>}</td></tr>))}</tbody></table>}
      </Section>
    </>
  );
}
