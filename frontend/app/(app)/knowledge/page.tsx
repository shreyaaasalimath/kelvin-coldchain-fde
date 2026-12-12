"use client";
import { useEffect, useState } from "react";
import { api, can, fmtDate, getUser, sse } from "@/lib/api";
import { Badge, ErrorBox, Json, Section } from "@/components/ui";
import { errMsg, type Doc, type ExtractResult, type Profile, type Source } from "@/lib/types";

export default function Knowledge() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [q, setQ] = useState("What happens if the product freezes?");
  const [answer, setAnswer] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [provider, setProvider] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const user = getUser();
  const load = () => { api<Doc[]>("/documents").then(setDocs).catch((e) => setErr(errMsg(e))); api<Profile[]>("/stability-profiles").then(setProfiles).catch(() => {}); };
  useEffect(load, []);

  async function ask() {
    setAnswer(""); setSources([]); setErr(null);
    try {
      await sse("/ask", { question: q }, (ev, data) => {
        if (ev === "sources") setSources(data as Source[]);
        if (ev === "token") { const tk = data as { text: string; provider: string }; setAnswer((a) => a + tk.text); setProvider(tk.provider); }
      });
    } catch (e) { setErr(errMsg(e)); }
  }
  async function extract(id: string) {
    try { const r = await api<ExtractResult>(`/documents/${id}/extract-profile`, { method: "POST" }); setMsg(`Draft v${r.version} created by ${r.provider} — complete: ${r.complete}, abstained: ${r.abstained.join(", ") || "none"}`); load(); }
    catch (e) { setErr(errMsg(e)); }
  }
  async function approve(id: string) {
    try { await api(`/stability-profiles/${id}/approve`, { method: "POST" }); setMsg("Approved. Open cases are being re-assessed against the new profile."); load(); }
    catch (e) { setErr(errMsg(e)); }
  }
  return (
    <>
      <h1 className="text-2xl font-bold text-ink">Knowledge, copilot & stability profiles</h1>
      <ErrorBox error={err} />{msg && <div className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{msg}</div>}
      <Section title="Ask the SOP copilot (grounded, permission-aware, streamed)">
        <div className="flex gap-2"><input className="input flex-1" value={q} onChange={(e) => setQ(e.target.value)} /><button className="btn-primary" onClick={ask}>Ask</button></div>
        {answer && <p className="mt-3 rounded-lg bg-frost p-3 leading-relaxed">{answer} <span className="text-xs text-slate-500">({provider})</span></p>}
        <div className="mt-2 grid gap-2 md:grid-cols-2">{sources.map((s) => <div key={s.id} className="rounded border p-2 text-xs"><b>[{s.id}] {s.title} § {s.section}</b><div className="mt-1 line-clamp-3 text-slate-600">{s.text}</div></div>)}</div>
      </Section>
      <Section title="Stability profiles (only approved versions drive decisions)">
        <table className="w-full text-sm"><thead><tr><th className="th">SKU</th><th className="th">Ver</th><th className="th">Status</th><th className="th">Created by</th><th className="th">Approved by</th><th className="th">Bands</th><th className="th"></th></tr></thead>
          <tbody className="divide-y">{profiles.map((p) => (
            <tr key={p.id}><td className="td">{p.sku}</td><td className="td">v{p.version}</td><td className="td"><Badge v={p.status === "approved" ? "CLOSED" : p.status === "draft" ? "PENDING_QA" : "AWAITING_DATA"} /> {p.status}</td>
              <td className="td text-xs">{p.created_by}</td><td className="td text-xs">{p.approved_by ?? "—"}<div>{fmtDate(p.approved_at)}</div></td>
              <td className="td text-xs">{(p.data?.bands ?? []).map((b) => `${b.name}: ${b.max_cumulative_minutes}m`).join(" · ") || <span className="text-rose-600">incomplete: {(p.extraction?.abstained ?? []).join(", ")}</span>}</td>
              <td className="td">{p.status === "draft" && can(user, "qa_approver") && <button className="btn-primary" onClick={() => approve(p.id)}>Approve</button>}</td></tr>))}
          </tbody></table>
      </Section>
      <Section title="Documents">
        <table className="w-full text-sm"><tbody className="divide-y">{docs.map((d) => (
          <tr key={d.id}><td className="td font-medium">{d.title}</td><td className="td">{d.kind}</td><td className="td text-xs">{d.allowed_roles.length ? `restricted: ${d.allowed_roles.join(",")}` : "all roles"}</td>
            <td className="td text-xs">{d.flags?.injection ? "⚠ flagged" : ""}</td>
            <td className="td text-right">{d.kind === "stability" && can(user, "qa_approver", "tenant_admin") && <button className="btn-ghost" onClick={() => extract(d.id)}>Extract profile with AI</button>}</td></tr>))}
        </tbody></table>
        <details className="mt-2 text-xs"><summary className="cursor-pointer text-slate-500">Extraction details of latest profile</summary>{profiles[0] && <Json v={profiles[0].extraction} />}</details>
      </Section>
    </>
  );
}
