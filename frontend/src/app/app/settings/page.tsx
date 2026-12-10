"use client";

import { useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { ErrorBox, Loading, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";

type Faq = { q: string; a: string; keywords?: string[] };
type Settings = { values: { faqs?: Faq[]; visit_rules?: { days: string; times: string[]; per_slot: number } };
  environment: { company_name: string; agent_name: string; demo_mode: boolean; cors_origins: string[] } };
type Audit = { at: string; actor: string; action: string; entity: string | null; entity_id: string | null; detail: Record<string, unknown> };

function Faqs({ initial, editable }: { initial: Faq[]; editable: boolean }) {
  const [faqs, setFaqs] = useState(initial);
  const [msg, setMsg] = useState<string | null>(null);
  async function save() {
    setMsg(null);
    try {
      await api("/api/settings/faqs", { method: "PUT", json: { value: faqs.filter((f) => f.q.trim() && f.a.trim()) } });
      setMsg("Saved. Priya answers from these straight away.");
    } catch (e) { setMsg((e as Error).message); }
  }
  return (
    <section className="card stack">
      <div className="between"><h2>Answers to common questions</h2>
        {editable && <div className="row"><button className="btn" onClick={() => setFaqs([...faqs, { q: "", a: "" }])}>Add a question</button>
          <button className="btn primary" onClick={save}>Save answers</button></div>}</div>
      <p className="small muted">Priya answers common process questions (documents, booking, loans) from this list, and other company questions only from verified documents on the Knowledge page. Anything else goes to the team.</p>
      {msg && <p className="notice small">{msg}</p>}
      {faqs.map((f, i) => (
        <div key={i} className="grid g2" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
          <div className="field"><label htmlFor={`q${i}`}>Question</label>
            <input id={`q${i}`} disabled={!editable} value={f.q} onChange={(e) => setFaqs(faqs.map((x, j) => j === i ? { ...x, q: e.target.value } : x))} /></div>
          <div className="field"><label htmlFor={`a${i}`}>Answer</label>
            <textarea id={`a${i}`} disabled={!editable} value={f.a} onChange={(e) => setFaqs(faqs.map((x, j) => j === i ? { ...x, a: e.target.value } : x))} /></div>
          {editable && <div><button className="btn small danger" onClick={() => setFaqs(faqs.filter((_, j) => j !== i))}>Remove</button></div>}
        </div>
      ))}
    </section>
  );
}

function SettingsView() {
  const me = useMe();
  const s = useLoad<Settings>("/api/settings");
  const audit = useLoad<Audit[]>(can(me, "audit.read") ? "/api/audit?limit=50" : null);
  const [reset, setReset] = useState<string | null>(null);
  const [resetting, setResetting] = useState(false);
  const [sure, setSure] = useState(false);
  async function doReset() {
    setResetting(true); setReset(null);
    try {
      const r = await api<Record<string, unknown>>("/api/demo/reset", { method: "POST" });
      setReset(`Demo data restored: ${Object.entries(r).filter(([k]) => k !== "ok").map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}.`);
    } catch (e) { setReset((e as Error).message); }
    setResetting(false);
  }
  if (s.error) return <ErrorBox error={s.error} retry={s.reload} />;
  if (!s.data) return <Loading rows={6} />;
  const v = s.data.values, env = s.data.environment;
  return (
    <div className="stack">
      <div className="grid g2" style={{ alignItems: "start" }}>
        <section className="card stack-s">
          <h2>Company</h2>
          <dl className="kv"><dt>Company</dt><dd>{env.company_name}</dd><dt>AI agent</dt><dd>{env.agent_name}</dd>
            <dt>Mode</dt><dd>{env.demo_mode ? "Demo (fictional data)" : "Live"}</dd><dt>Allowed websites</dt><dd className="small">{env.cors_origins.join(", ")}</dd></dl>
          <p className="tiny muted">These come from the API server&apos;s settings (environment variables).</p>
        </section>
        <section className="card stack-s">
          <h2>Site visit slots</h2>
          {v.visit_rules ? <dl className="kv"><dt>Days</dt><dd>{v.visit_rules.days}</dd><dt>Times</dt><dd>{v.visit_rules.times.join(", ")}</dd>
            <dt>Visits per slot</dt><dd>{v.visit_rules.per_slot}</dd></dl> : <p className="muted small">Default rules.</p>}
        </section>
      </div>
      <Faqs initial={v.faqs || []} editable={can(me, "settings.manage")} />
      {can(me, "demo.reset") && env.demo_mode && (
        <section className="card stack-s">
          <h2>Reset the demo</h2>
          <p className="small muted">Deletes all demo leads, calls and visits, including ones made by visitors, and restores the original demo data. Data imported as client data is kept.</p>
          <div className="row">
            {!sure ? <button className="btn danger" onClick={() => setSure(true)}>Reset demo data</button> : <>
              <button className="btn danger" disabled={resetting} onClick={() => doReset().then(() => setSure(false))}>{resetting ? "Resetting…" : "Yes, delete demo activity and reset"}</button>
              <button className="btn" disabled={resetting} onClick={() => setSure(false)}>Keep the data</button></>}
          </div>
          {reset && <p className="notice small">{reset}</p>}
        </section>
      )}
      {audit.data && (
        <section className="card stack-s">
          <h2>Audit log</h2>
          <div className="table-wrap"><table>
            <thead><tr><th>When</th><th>Who</th><th>Action</th><th>What</th></tr></thead>
            <tbody>{audit.data.map((a, i) => (
              <tr key={i}><td className="small">{when(a.at)}</td><td className="small">{a.actor}</td><td><code>{a.action}</code></td>
                <td className="wrap tiny">{a.entity ? `${a.entity} ${a.entity_id?.slice(0, 8) || ""}` : ""} {Object.keys(a.detail || {}).length ? JSON.stringify(a.detail) : ""}</td></tr>))}</tbody>
          </table></div>
        </section>
      )}
    </div>
  );
}

export default function SettingsPage() {
  return <Shell title="Settings"><SettingsView /></Shell>;
}
