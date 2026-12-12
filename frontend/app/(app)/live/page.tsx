"use client";
import { useEffect, useState } from "react";
import { Line, LineChart, ReferenceLine, ResponsiveContainer, YAxis } from "recharts";
import { api } from "@/lib/api";
import { ErrorBox, Section } from "@/components/ui";
import { errMsg, type Live as LiveData } from "@/lib/types";

export default function Live() {
  const [d, setD] = useState<LiveData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => api<LiveData>("/shipments/live").then(setD).catch((e) => setErr(errMsg(e)));
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, []);
  if (!d) return err ? <ErrorBox error={err} /> : <div>Loading…</div>;
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">In-transit shipments</h1>
      {!d.enabled && <p className="text-slate-600">Live forecasting is disabled for this tenant (feature flag <code>live_forecast</code>).</p>}
      {d.enabled && d.shipments.length === 0 && <p className="text-slate-600">No shipments in transit. Run <code>python -m scripts.simulate_live</code> to stream a simulated shipment.</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        {d.shipments.map((s) => (
          <Section key={s.shipment_ref} title={`${s.shipment_ref} → ${s.destination}`} right={<span className={s.at_risk ? "rounded bg-rose-100 px-2 py-0.5 text-xs font-semibold text-rose-700" : "rounded bg-emerald-100 px-2 py-0.5 text-xs text-emerald-700"}>{s.at_risk ? "AT RISK" : "OK"}</span>}>
            <div className="text-sm">{s.forecast ? <>Predicted time to breach 8 °C: <b>{s.forecast.minutes >= 240 ? "> 4 h" : `${s.forecast.minutes} min`}</b> <span className="text-xs text-slate-500">({s.forecast.method}; linear baseline {s.forecast.linear_baseline_minutes ?? "—"} min) · logger {s.forecast.logger_id} at {s.forecast.last_c} °C</span></> : "not enough data"}</div>
            {Object.entries(s.series).map(([lg, pts]) => (
              <div key={lg} className="h-24"><ResponsiveContainer><LineChart data={pts}><YAxis domain={[0, 12]} hide /><ReferenceLine y={8} stroke="#ef4444" strokeDasharray="3 3" /><Line dataKey="t" dot={false} stroke="#0284c7" isAnimationActive={false} /></LineChart></ResponsiveContainer></div>))}
          </Section>))}
      </div>
    </>
  );
}
