"use client";
import { useEffect, useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { ErrorBox, Section } from "@/components/ui";
import { errMsg, type AuditRow, type AuditVerify } from "@/lib/types";

export default function Audit() {
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [v, setV] = useState<AuditVerify | null>(null);
  const [filter, setFilter] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<AuditRow[]>(`/audit?limit=200${filter ? `&entity_id=${encodeURIComponent(filter)}` : ""}`).then(setRows).catch((e) => setErr(errMsg(e))); }, [filter]);
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">Audit log</h1>
      <ErrorBox error={err} />
      <Section title="Integrity" right={<button className="btn-ghost" onClick={() => api<AuditVerify>("/audit/verify").then(setV).catch((e) => setErr(errMsg(e)))}>Verify hash chain</button>}>
        {v ? <p className={v.chain_valid ? "text-emerald-700" : "text-rose-700"}>{v.chain_valid ? `✓ ${v.events} events, chain intact` : `✗ chain broken at event ${v.first_invalid_id}`}</p> : <p className="text-sm text-slate-500">Each event stores the SHA-256 of the previous event; editing any row breaks verification. The app database role cannot UPDATE or DELETE audit rows.</p>}
      </Section>
      <div className="card p-0">
        <div className="p-3"><input className="input w-96" placeholder="Filter by entity id (case, outbox, profile)…" value={filter} onChange={(e) => setFilter(e.target.value.trim())} /></div>
        <table className="w-full"><thead className="border-y bg-slate-50"><tr><th className="th">At</th><th className="th">Actor</th><th className="th">Action</th><th className="th">Entity</th><th className="th">Data</th><th className="th">Hash</th></tr></thead>
          <tbody className="divide-y">{rows.map((r) => (<tr key={r.id}><td className="td text-xs">{fmtDate(r.at)}</td><td className="td text-xs">{r.actor}</td><td className="td font-mono text-xs">{r.action}</td>
            <td className="td text-xs">{r.entity} {r.entity_id.slice(0, 8)}</td><td className="td max-w-md truncate text-xs text-slate-600">{JSON.stringify(r.data)}</td><td className="td font-mono text-xs text-slate-400">{r.hash}</td></tr>))}</tbody></table>
      </div>
    </>
  );
}
