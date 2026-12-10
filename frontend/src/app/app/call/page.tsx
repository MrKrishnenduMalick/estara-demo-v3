"use client";

import Link from "next/link";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import Shell from "@/components/Shell";
import { Badge, ErrorBox, List, Loading, Temp, useLoad } from "@/components/ui";
import type { CallRow } from "@/lib/dash";
import { duration, label, when } from "@/lib/format";

type Structured = {
  agent_recommendation?: string; objections?: string[]; buying_signals?: string[]; next_steps?: string[];
  requirements?: Record<string, string | null>;
  qualification?: { score: number; temperature: string; reasons: string[]; timeline: string | null; financing: string | null };
  properties?: Record<string, string[]>;
};
const LANG: Record<string, string> = { hi: "Hindi", hinglish: "Hinglish", bn: "Bengali", banglish: "Bengali (romanised)" };

type Call = CallRow & {
  transcript: string | null; structured: Structured; summary_source: string | null;
  language: string | null;
  audit: { checked: boolean; flags: { said: string; problems: string[] }[] } | null;
  decisions: { turn: number; intent: string; action: string; note?: string }[];
  tool_calls: { tool: string; arguments: Record<string, unknown>; result: Record<string, unknown>; ok: boolean; ms: number | null; at: string }[];
};

function CallView() {
  const id = useSearchParams().get("id");
  const c = useLoad<Call>(id ? `/api/calls/${id}` : null);
  if (!id) return <ErrorBox error="No call was chosen." />;
  if (c.error) return <ErrorBox error={c.error} retry={c.reload} />;
  if (!c.data) return <Loading rows={8} />;
  const d = c.data, s = d.structured || {};
  return (
    <div className="stack">
      <div className="row">
        <Badge>{label(d.channel)} call</Badge><span className="muted small">{when(d.started_at)}, {duration(d.duration)}</span>
        {d.lead_id && <Link href={`/app/lead/?id=${d.lead_id}`}>{d.lead || "Open lead"}</Link>}<Temp t={d.temperature} />
        {d.cost_usd != null && <span className="small muted">Provider cost ${d.cost_usd.toFixed(2)}</span>}
      </div>
      <div className="grid g3" style={{ alignItems: "start" }}>
        <div className="stack" style={{ gridColumn: "span 2" }}>
          <section className="card stack-s">
            <h3>Summary for the team</h3>
            <p>{d.summary || "No summary yet."}</p>
            {s.agent_recommendation && <p className="notice small">{s.agent_recommendation}</p>}
            {d.summary_source && <p className="tiny muted">Written by: {d.summary_source === "backend" ? "ESTARA rules from tool results" : d.summary_source}</p>}
          </section>
          <section className="card stack-s">
            <div className="between"><h3>Fact check</h3>
              {d.language && d.language !== "en" && <span className="tiny muted">Caller&apos;s language: {LANG[d.language] || d.language}</span>}</div>
            {!d.audit?.checked ? (
              <p className="small muted">Checked when the call ends and its transcript arrives.</p>
            ) : d.audit.flags.length === 0 ? (
              <p className="small">Every statement checked matched our records and this call&apos;s lookups.</p>
            ) : (
              <div className="stack-s">
                <p className="notice bad small">{d.audit.flags.length} statement(s) had no support in our records. Check them and correct the buyer if needed.</p>
                {d.audit.flags.map((f, i) => (
                  <div key={i} className="small" style={{ borderTop: "1px solid var(--line)", paddingTop: 6 }}>
                    <div>&ldquo;{f.said}&rdquo;</div>
                    <div className="tiny" style={{ color: "var(--bad)" }}>{f.problems.join("; ")}</div>
                  </div>
                ))}
              </div>
            )}
            <p className="tiny muted">The voice model speaks freely, so this cannot stop a wrong sentence; it shows which ones to follow up.</p>
          </section>
          {d.decisions?.length > 0 && (
            <section className="card stack-s">
              <h3>Decisions</h3>
              <p className="small muted">What ESTARA decided on each turn (from the buyer&apos;s words and the records).</p>
              <div className="table-wrap"><table><tbody>{d.decisions.map((x, i) => (
                <tr key={i}><td className="num">{x.turn}</td><td className="small">{x.intent.replace(/_/g, " ")}</td>
                  <td className="small"><strong>{x.action.replace(/_/g, " ")}</strong>{x.note ? <div className="tiny" style={{ color: "var(--bad)" }}>removed: {x.note}</div> : null}</td></tr>
              ))}</tbody></table></div>
            </section>
          )}
          <section className="card stack-s">
            <h3>Transcript</h3>
            <pre>{d.transcript || "No transcript."}</pre>
          </section>
          <section className="card stack-s">
            <h3>Tool calls</h3>
            <p className="small muted">The facts the agent was given came from these lookups. Anything it said beyond them is listed under Fact check.</p>
            <div className="table-wrap"><table>
              <thead><tr><th>Tool</th><th>Asked with</th><th>Result</th><th>Time</th></tr></thead>
              <tbody>{d.tool_calls.map((t, i) => (
                <tr key={i}>
                  <td><code>{t.tool}</code></td>
                  <td className="wrap tiny">{Object.entries(t.arguments).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", ") || "—"}</td>
                  <td>{t.ok ? <Badge tone="ok">{String(t.result?.status || "ok")}</Badge> : <Badge tone="bad">failed</Badge>}</td>
                  <td className="num small muted">{t.ms != null ? `${t.ms} ms` : "—"}</td>
                </tr>))}</tbody>
            </table></div>
          </section>
        </div>
        <aside className="stack">
          {s.qualification && (
            <section className="card stack-s">
              <h3>Qualification</h3>
              <p className="num">Score {s.qualification.score}, {s.qualification.temperature}</p>
              <List items={s.qualification.reasons} />
            </section>
          )}
          {s.requirements && (
            <section className="card stack-s"><h3>Requirements</h3>
              <dl className="kv">{Object.entries(s.requirements).filter(([, v]) => v).map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt>{label(k)}</dt><dd>{v}</dd></div>)}</dl>
            </section>
          )}
          <section className="card stack-s"><h3>Objections</h3><List items={s.objections} /></section>
          <section className="card stack-s"><h3>Buying signals</h3><List items={s.buying_signals} /></section>
          <section className="card stack-s"><h3>Next steps</h3><List items={s.next_steps} /></section>
          {s.properties && Object.entries(s.properties).filter(([, v]) => v.length).map(([k, v]) => (
            <section key={k} className="card stack-s"><h3>Properties {k}</h3><List items={v} /></section>
          ))}
        </aside>
      </div>
    </div>
  );
}

export default function CallPage() {
  return <Shell title="Call"><Suspense><CallView /></Suspense></Shell>;
}
