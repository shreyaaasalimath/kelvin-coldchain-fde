"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, usd } from "@/lib/api";
import { Badge, ErrorBox, Section, Stat } from "@/components/ui";
import { errMsg, type CaseSummary, type Dashboard as DashboardData } from "@/lib/types";

export default function Dashboard() {
  const [d, setD] = useState<DashboardData | null>(null);
  const [top, setTop] = useState<CaseSummary[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const load = () => {
    api<DashboardData>("/dashboard").then(setD).catch((e) => setErr(errMsg(e)));
    api<{ items: CaseSummary[] }>("/cases?status=PENDING_QA,NEEDS_INVESTIGATION&limit=8").then((r) => setTop(r.items)).catch(() => {});
  };
  useEffect(() => { load(); const h = () => load(); window.addEventListener("kelvin:update", h); return () => window.removeEventListener("kelvin:update", h); }, []);
  if (err) return <ErrorBox error={err} />;
  if (!d) return <div className="text-slate-500">Loading…</div>;
  const recData = Object.entries(d.cases_by_recommendation).map(([k, v]) => ({ name: k.replaceAll("_", " "), n: v }));
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">Operations dashboard</h1>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Stat label="Open cases" value={d.open_cases} hint="pending QA, investigation or awaiting data" />
        <Stat label="Value on hold" value={usd(d.value_on_hold_usd)} hint="simulated batch values" />
        <Stat label="Human review rate" value={`${Math.round(d.human_intervention_rate * 100)}%`} hint="share of shipments needing QA" />
        <Stat label="QA override rate" value={d.override_rate == null ? "—" : `${Math.round(d.override_rate * 100)}%`} hint={`${d.human_decisions} human decisions`} />
        <Stat label="Data-quality rejects" value={d.data_quality.rejected} hint={`${(d.data_quality.rejection_rate * 100).toFixed(3)}% of ${d.data_quality.readings.toLocaleString()} readings`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="Engine recommendations">
          <div className="h-56"><ResponsiveContainer><BarChart data={recData}><XAxis dataKey="name" fontSize={10} interval={0} /><YAxis fontSize={11} /><Tooltip /><Bar dataKey="n" fill="#0284c7" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer></div>
        </Section>
        <Section title="Highest value awaiting QA" right={<Link className="text-sm text-brand-600" href="/cases">All cases →</Link>}>
          <table className="w-full"><tbody className="divide-y">
            {top.map((c) => (
              <tr key={c.id}><td className="td"><Link className="text-brand-700 hover:underline" href={`/cases/${c.id}`}>{c.shipment_ref}</Link><div className="text-xs text-slate-500">{c.batch_no}</div></td>
                <td className="td"><Badge kind="rec" v={c.recommendation} /></td><td className="td text-right">{usd(c.value_at_risk_usd)}</td></tr>
            ))}
          </tbody></table>
        </Section>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <Stat label="Outbox" value={Object.entries(d.outbox).map(([k, v]) => `${v} ${k}`).join(" · ") || "empty"} hint="ERP / quality / chat write-backs" />
        <Stat label="Auto-released" value={d.auto_released} hint="policy: minor excursions (tenant flag)" />
        <Stat label="LLM calls / cost" value={`${d.llm_calls} · $${d.llm_cost_usd}`} hint="see Evaluation & cost" />
      </div>
    </>
  );
}
