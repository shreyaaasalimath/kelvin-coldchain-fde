"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { ErrorBox, Json, Section, Stat } from "@/components/ui";
import { errMsg, type Drift, type Evals as EvalsData, type LlmUsage } from "@/lib/types";

export default function Evals() {
  const [e, setE] = useState<EvalsData | null>(null);
  const [usage, setUsage] = useState<LlmUsage[]>([]);
  const [drift, setDrift] = useState<Drift | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<EvalsData>("/evals").then(setE).catch((x) => setErr(errMsg(x))); api<LlmUsage[]>("/llm/usage").then(setUsage).catch(() => {}); api<Drift>("/ml/drift").then(setDrift).catch(() => {}); }, []);
  if (!e) return err ? <ErrorBox error={err} /> : <div>Loading…</div>;
  const ev = e.eval_results;
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">Evaluation, ML monitoring & cost</h1>
      <p className="text-sm text-slate-600">Measured on synthetic golden data (<code>python -m evals.run_evals</code>). Not evidence of real-world accuracy.</p>
      {ev && Object.entries(ev.disposition).map(([t, d]) => (
        <Section key={t} title={`Disposition vs gold — ${t} (${d.shipments_evaluated} shipments)`}>
          <table className="w-full text-sm"><thead><tr><th className="th">Method</th><th className="th">Agreement</th><th className="th">Unsafe releases</th><th className="th">Unnecessary holds</th><th className="th">Human review rate</th></tr></thead>
            <tbody className="divide-y">{(["system_gbm", "B1_agreement_heuristic", "B0_threshold_only"] as const).map((k) => (<tr key={k}><td className="td font-medium">{k}</td><td className="td">{(d[k].agreement_with_gold * 100).toFixed(1)}%</td><td className="td">{d[k].unsafe_release_count}</td><td className="td">{d[k].unnecessary_hold_count}</td><td className="td">{(d[k].human_review_rate * 100).toFixed(1)}%</td></tr>))}</tbody></table>
          <div className="mt-1 text-xs text-slate-500">assessment latency p50 {d.assess_latency_ms.p50} ms · p95 {d.assess_latency_ms.p95} ms · p99 {d.assess_latency_ms.p99} ms</div>
        </Section>))}
      {ev && <div className="grid gap-4 lg:grid-cols-4">
        <Stat label="Extraction field precision" value={`${(ev.extraction.field_precision * 100).toFixed(0)}%`} hint={`band recall ${(ev.extraction.band_recall * 100).toFixed(0)}% (abstains on unseen phrasing)`} />
        <Stat label="Hallucinated values accepted" value={`${ev.extraction.hallucination_test.corrupted_values_accepted}/${ev.extraction.hallucination_test.corrupted_values_injected}`} hint="corrupted model outputs caught by quote grounding" />
        <Stat label="Retrieval MRR@5 (hybrid)" value={ev.retrieval.hybrid["mrr@5"]} hint={`keyword ${ev.retrieval.keyword_raw["mrr@5"]} · dense ${ev.retrieval.dense["mrr@5"]}`} />
        <Stat label="Injection detector recall" value={`${(ev.injection.recall * 100).toFixed(0)}%`} hint={`precision ${(ev.injection.precision * 100).toFixed(0)}% · not the only control`} />
      </div>}
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="ML drift (PSI vs training reference)">{drift ? <><div className="mb-2 text-sm">status: <b>{drift.status}</b> · model {drift.model_version} · n={drift.n_current}</div><Json v={drift.features} /></> : "—"}</Section>
        <Section title="LLM usage, latency & cost by purpose/provider">
          <table className="w-full text-xs"><thead><tr><th className="th">Purpose</th><th className="th">Provider</th><th className="th">Status</th><th className="th">Calls</th><th className="th">p50</th><th className="th">p95</th><th className="th">Cost</th></tr></thead>
            <tbody className="divide-y">{usage.map((u, i) => (<tr key={i}><td className="td">{u.purpose}</td><td className="td">{u.provider}</td><td className="td">{u.status}</td><td className="td">{u.calls}</td><td className="td">{u.p50_ms} ms</td><td className="td">{u.p95_ms} ms</td><td className="td">${u.cost_usd}</td></tr>))}</tbody></table>
        </Section>
      </div>
      <Section title="Benchmarks"><Json v={e.bench_results} /></Section>
    </>
  );
}
