"use client";
import clsx from "clsx";
import type { ReactNode } from "react";

const REC: Record<string, string> = {
  RELEASE: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  RELEASE_WITH_DEVIATION: "bg-amber-50 text-amber-800 ring-amber-200",
  QUARANTINE_INVESTIGATE: "bg-violet-50 text-violet-700 ring-violet-200",
  REJECT: "bg-rose-50 text-rose-700 ring-rose-200",
};
const STATUS: Record<string, string> = {
  PENDING_QA: "bg-sky-50 text-sky-700 ring-sky-200", NEEDS_INVESTIGATION: "bg-violet-50 text-violet-700 ring-violet-200",
  AWAITING_DATA: "bg-slate-100 text-slate-600 ring-slate-200", CLOSED: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  ACTION_FAILED: "bg-rose-50 text-rose-700 ring-rose-200", ACTIONS_DISPATCHED: "bg-amber-50 text-amber-700 ring-amber-200",
  AUTO_RELEASED: "bg-teal-50 text-teal-700 ring-teal-200", sent: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  pending: "bg-amber-50 text-amber-700 ring-amber-200", dead: "bg-rose-50 text-rose-700 ring-rose-200",
  closed: "bg-emerald-50 text-emerald-700 ring-emerald-200", open: "bg-rose-50 text-rose-700 ring-rose-200",
  half_open: "bg-amber-50 text-amber-700 ring-amber-200",
};

export function Badge({ v, kind = "status" }: { v?: string | null; kind?: "rec" | "status" }) {
  if (!v) return <span className="text-slate-400">—</span>;
  const cls = (kind === "rec" ? REC : STATUS)[v] ?? "bg-slate-100 text-slate-600 ring-slate-200";
  return <span className={clsx("inline-block whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset", cls)}>{v.replaceAll("_", " ")}</span>;
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="card">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold text-ink">{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function Section({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="card">
      <div className="mb-3 flex items-center justify-between"><h2 className="font-semibold text-ink">{title}</h2>{right}</div>
      {children}
    </section>
  );
}

export function ErrorBox({ error }: { error?: string | null }) {
  return error ? <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{error}</div> : null;
}

export function Simulated() {
  return <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-800">simulated data</span>;
}

export function Json({ v }: { v: unknown }) {
  return <pre className="max-h-64 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{JSON.stringify(v, null, 2)}</pre>;
}
