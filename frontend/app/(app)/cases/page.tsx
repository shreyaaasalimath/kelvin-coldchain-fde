"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, fmtDate, usd } from "@/lib/api";
import { Badge, ErrorBox } from "@/components/ui";
import { errMsg, type CaseSummary } from "@/lib/types";

const STATUSES = ["", "PENDING_QA", "NEEDS_INVESTIGATION", "AWAITING_DATA", "ACTIONS_DISPATCHED", "ACTION_FAILED", "AUTO_RELEASED", "CLOSED"];
const RECS = ["", "RELEASE", "RELEASE_WITH_DEVIATION", "QUARANTINE_INVESTIGATE", "REJECT"];

export default function Cases() {
  const [status, setStatus] = useState("PENDING_QA");
  const [rec, setRec] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const [data, setData] = useState<{ total: number; items: CaseSummary[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const p = new URLSearchParams({ limit: "25", offset: String(page * 25) });
    if (status) p.set("status", status);
    if (rec) p.set("recommendation", rec);
    if (q) p.set("q", q);
    api<{ total: number; items: CaseSummary[] }>(`/cases?${p}`).then(setData).catch((e) => setErr(errMsg(e)));
  }, [status, rec, q, page]);
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">Excursion cases</h1>
      <div className="card flex flex-wrap items-center gap-3">
        <select className="input" value={status} onChange={(e) => { setStatus(e.target.value); setPage(0); }}>{STATUSES.map((s) => <option key={s} value={s}>{s || "any status"}</option>)}</select>
        <select className="input" value={rec} onChange={(e) => { setRec(e.target.value); setPage(0); }}>{RECS.map((s) => <option key={s} value={s}>{s || "any recommendation"}</option>)}</select>
        <input className="input w-64" placeholder="Search shipment or batch…" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} />
        <span className="ml-auto text-sm text-slate-500">{data?.total ?? 0} cases</span>
      </div>
      <ErrorBox error={err} />
      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead className="border-b bg-slate-50"><tr><th className="th">Shipment</th><th className="th">Batch</th><th className="th">Status</th><th className="th">Recommendation</th><th className="th">Reasons</th><th className="th">Value</th><th className="th">Assessed</th></tr></thead>
          <tbody className="divide-y">
            {data?.items.map((c) => (
              <tr key={c.id} className="hover:bg-slate-50">
                <td className="td"><Link className="font-medium text-brand-700 hover:underline" href={`/cases/${c.id}`}>{c.shipment_ref}</Link></td>
                <td className="td">{c.batch_no}</td><td className="td"><Badge v={c.status} /></td><td className="td"><Badge kind="rec" v={c.recommendation} /></td>
                <td className="td text-xs text-slate-600">{c.reason_codes.join(", ")}</td><td className="td">{usd(c.value_at_risk_usd)}</td><td className="td text-xs">{fmtDate(c.assessed_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex gap-2"><button className="btn-ghost" disabled={page === 0} onClick={() => setPage(page - 1)}>← Prev</button>
        <button className="btn-ghost" disabled={!data || (page + 1) * 25 >= data.total} onClick={() => setPage(page + 1)}>Next →</button></div>
    </>
  );
}
