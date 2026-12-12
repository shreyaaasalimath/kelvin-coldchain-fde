"use client";
import { use, useCallback, useEffect, useMemo, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, can, fmtDate, getUser, usd } from "@/lib/api";
import { Badge, ErrorBox, Json, Section } from "@/components/ui";
import { errMsg, type Assessment, type CaseDetail as Case, type Narrative } from "@/lib/types";

const COLORS = ["#0284c7", "#f59e0b", "#10b981", "#8b5cf6"];
const DECISIONS = ["RELEASE_WITH_DEVIATION", "QUARANTINE_INVESTIGATE", "REJECT"];

export default function CaseDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [c, setC] = useState<Case | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [decision, setDecision] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [narr, setNarr] = useState<Narrative | null>(null);
  const user = getUser();
  const load = useCallback(() => api<Case>(`/cases/${id}`).then((x) => { setC(x); setNarr(x.narrative); setDecision((d) => d || (x.recommendation ?? "")); }).catch((e) => setErr(errMsg(e))), [id]);
  useEffect(() => { load(); const h = (e: Event) => (e as CustomEvent<{ case_id?: string }>).detail?.case_id === id && load(); window.addEventListener("kelvin:update", h); return () => window.removeEventListener("kelvin:update", h); }, [id, load]);

  const chart = useMemo(() => {
    if (!c) return [];
    const byTs = new Map<string, Record<string, string | number>>();
    Object.entries(c.series).forEach(([lg, pts]) => pts.forEach((p) => {
      const k = p.ts.slice(0, 16); const row = byTs.get(k) ?? { ts: k }; row[lg] = p.t; byTs.set(k, row);
    }));
    return [...byTs.values()].sort((a, b) => String(a.ts).localeCompare(String(b.ts)));
  }, [c]);

  async function submit() {
    setBusy(true); setErr(null);
    try {
      await api(`/cases/${id}/decision`, { method: "POST", idempotencyKey: crypto.randomUUID(), body: JSON.stringify({ decision, comment, version: c?.version }) });
      await load();
    } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  }
  async function draft() {
    setBusy(true);
    try { setNarr(await api<Narrative>(`/cases/${id}/narrative`, { method: "POST" })); } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  }
  if (!c) return err ? <ErrorBox error={err} /> : <div>Loading…</div>;
  const a: Partial<Assessment> = c.assessment ?? {};
  const prof = c.profile?.data;
  const override = decision && decision !== c.recommendation;

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-bold text-ink">Shipment {c.shipment_ref}</h1>
        <Badge v={c.status} /><Badge kind="rec" v={c.recommendation} />
        <span className="text-sm text-slate-500">batch {c.batch.batch_no} · {c.batch.sku} · {c.batch.quantity} units · {usd(c.value_at_risk_usd)} · ERP: <b>{c.batch.erp_status}</b></span>
      </div>
      <ErrorBox error={err} />
      <div className="grid gap-4 xl:grid-cols-3">
        <div className="space-y-4 xl:col-span-2">
          <Section title="Logger traces (°C)" right={<span className="text-xs text-slate-500">{c.shipment.origin} → {c.shipment.destination} · {c.shipment.carrier}</span>}>
            <div className="h-72"><ResponsiveContainer>
              <LineChart data={chart}><CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="ts" tickFormatter={(t) => t.slice(5, 16).replace("T", " ")} fontSize={10} minTickGap={40} />
                <YAxis fontSize={11} domain={["auto", "auto"]} /><Tooltip /><Legend />
                {prof && <ReferenceArea y1={prof.storage_min_c} y2={prof.storage_max_c} fill="#10b981" fillOpacity={0.07} />}
                {prof && <ReferenceLine y={prof.storage_max_c} stroke="#ef4444" strokeDasharray="4 4" />}
                {prof && <ReferenceLine y={prof.storage_min_c} stroke="#3b82f6" strokeDasharray="4 4" />}
                {(a.events ?? []).map((e, i) => <ReferenceArea key={i} x1={e.start.slice(0, 16)} x2={e.end.slice(0, 16)} fill={e.counted ? "#f43f5e" : "#94a3b8"} fillOpacity={0.12} />)}
                {Object.keys(c.series).map((lg, i) => <Line key={lg} dataKey={lg} dot={false} stroke={COLORS[i % 4]} strokeWidth={1.5} isAnimationActive={false} />)}
              </LineChart></ResponsiveContainer></div>
            <p className="mt-2 text-xs text-slate-500">Green band = labelled storage range. Red shading = counted excursion; grey = attributed to sensor artifact by ML.</p>
          </Section>

          <Section title="Why the engine recommends this">
            <div className="grid gap-3 md:grid-cols-3 text-sm">
              <div><div className="text-xs uppercase text-slate-500">Reason codes</div>{c.reason_codes.map((r: string) => <div key={r} className="font-mono text-xs">{r}</div>)}</div>
              <div><div className="text-xs uppercase text-slate-500">Counted minutes (this leg)</div><Json v={a.counted_band_minutes} /></div>
              <div><div className="text-xs uppercase text-slate-500">Remaining stability budget</div><Json v={a.budget_remaining} />
                <div className="mt-1 text-xs text-slate-500">MKT {a.mkt_c ?? "—"} °C · model {c.ml_model_version ?? "none"} · profile v{c.profile?.version ?? "—"}</div></div>
            </div>
            <table className="mt-3 w-full text-sm"><thead><tr><th className="th">Event</th><th className="th">Loggers</th><th className="th">Peak / trough</th><th className="th">Artifact probability</th><th className="th">Counted</th></tr></thead>
              <tbody className="divide-y">{(a.events ?? []).map((e, i) => (
                <tr key={i}><td className="td text-xs">{fmtDate(e.start)} → {fmtDate(e.end)}</td><td className="td text-xs">{e.loggers.join(", ")}</td>
                  <td className="td">{e.peak_c} / {e.trough_c} °C</td>
                  <td className="td text-xs">{Object.entries(e.artifact_probabilities).map(([k, v]) => `${k}: ${v ?? "n/a"}`).join(" · ")}</td>
                  <td className="td">{e.counted ? <span className="rounded bg-rose-100 px-2 py-0.5 text-xs font-medium text-rose-700">counted</span> : <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">artifact — not counted</span>}</td></tr>))}
              </tbody></table>
          </Section>

          <Section title="AI draft — deviation narrative" right={<button className="btn-ghost" disabled={busy} onClick={draft}>{narr ? "Regenerate" : "Draft with AI"}</button>}>
            {narr ? (<>
              <div className="mb-2 flex flex-wrap gap-2 text-xs">
                <span className={narr.grounded ? "rounded bg-emerald-100 px-2 py-0.5 text-emerald-800" : "rounded bg-rose-100 px-2 py-0.5 text-rose-800"}>{narr.grounded ? "✓ every sentence grounded in cited evidence" : "⚠ unverified — groundedness check failed"}</span>
                <span className="rounded bg-slate-100 px-2 py-0.5">provider: {narr.provider} · prompt {narr.prompt_version}{narr.cached ? " · cached" : ""}</span>
                {narr.note_flagged && <span className="rounded bg-amber-100 px-2 py-0.5 text-amber-800">carrier note withheld (possible prompt injection)</span>}
              </div>
              <p className="leading-relaxed">{narr.text}</p>
              {!narr.grounded && <Json v={narr.issues} />}
              <details className="mt-2 text-xs"><summary className="cursor-pointer text-slate-500">Citations</summary><Json v={narr.citations} /></details>
            </>) : <p className="text-sm text-slate-500">Draft text is advisory. It never changes the recommendation and must be reviewed.</p>}
          </Section>
        </div>

        <div className="space-y-4">
          <Section title="QA decision">
            {c.decision ? (
              <div className="space-y-1 text-sm"><div>Decision: <Badge kind="rec" v={c.decision} /></div><div>By {c.decided_by} at {fmtDate(c.decided_at)}</div>{c.decision_comment && <div className="italic text-slate-600">“{c.decision_comment}”</div>}</div>
            ) : c.can_decide && can(user, "qa_approver") ? (
              <div className="space-y-2">
                {DECISIONS.map((d) => (<label key={d} className="flex items-center gap-2 text-sm"><input type="radio" checked={decision === d} onChange={() => setDecision(d)} /><Badge kind="rec" v={d} />{d === c.recommendation && <span className="text-xs text-slate-500">(recommended)</span>}</label>))}
                <textarea className="input h-24 w-full" placeholder={override ? "Justification required when overriding (≥15 chars)" : "Comment (optional)"} value={comment} onChange={(e) => setComment(e.target.value)} />
                <button className={decision === "REJECT" ? "btn-danger w-full justify-center" : "btn-primary w-full justify-center"} disabled={busy || !decision} onClick={submit}>Sign decision as {user?.name}</button>
                <p className="text-xs text-slate-500">Writes to ERP, quality system and chat via the outbox. Recorded in the hash-chained audit log.</p>
              </div>
            ) : <p className="text-sm text-slate-500">{c.status === "AWAITING_DATA" ? `Waiting for late logger data until ${fmtDate(c.watermark_at)}.` : "You do not have QA approver rights for this case."}</p>}
          </Section>
          <Section title="Write-back actions">
            {c.actions.length ? c.actions.map((x) => (<div key={x.id} className="flex items-center justify-between border-b py-1 text-sm last:border-0"><span>{x.target} · {x.adapter}</span><span className="flex items-center gap-2"><Badge v={x.status} /><span className="text-xs text-slate-500">{x.attempts} tries</span></span></div>)) : <p className="text-sm text-slate-500">None yet.</p>}
          </Section>
          <Section title="Batch chain of custody">
            {c.legs.map((l) => (<div key={l.shipment_ref} className={`text-sm ${l.shipment_ref === c.shipment_ref ? "font-semibold" : ""}`}>Leg {l.leg_no}: {l.origin} → {l.destination}</div>))}
            <div className="mt-2 text-xs uppercase text-slate-500">Committed budget ledger</div>
            {c.ledger.length ? c.ledger.map((e, i) => <div key={i} className="text-xs">{e.band}: {e.minutes} min ({e.shipment_ref})</div>) : <div className="text-xs text-slate-500">no committed consumption</div>}
          </Section>
          <Section title="Carrier note (untrusted)">
            {c.shipment.notes_flags?.injection ? <p className="text-sm text-amber-700">Withheld: matched prompt-injection patterns (score {c.shipment.notes_flags.injection_score}). Review in source system.</p>
              : <p className="text-sm">{c.shipment.notes || "—"}</p>}
            {(c.shipment.notes_flags?.pii?.length ?? 0) > 0 && <p className="text-xs text-slate-500">PII detected: {c.shipment.notes_flags?.pii.join(", ")} (redacted before any LLM call)</p>}
          </Section>
          <Section title="History">{c.history.map((h, i) => <div key={i} className="text-xs"><span className="text-slate-500">{fmtDate(h.at)}</span> · {h.actor} · <b>{h.action}</b></div>)}</Section>
        </div>
      </div>
    </>
  );
}
