"use client";

import Shell from "@/components/Shell";
import { Badge, ErrorBox, Loading, useLoad } from "@/components/ui";

type Agent = {
  name: string; company: string; prompt_version: string; first_message: string; system_prompt: string;
  voice: Record<string, string | boolean | null>; limits: Record<string, number | boolean>;
  tools: { name: string; description: string; parameters: { properties: Record<string, unknown>; required?: string[] } }[];
  tool_usage: { tool: string; calls: number; avg_ms: number; errors: number }[];
};

const VOICE: [string, string][] = [["assistant_id", "Vapi assistant"], ["public_key_set", "Public key"], ["private_key_set", "Private key"],
  ["webhook_secret_set", "Tool secret"], ["credential_id_set", "Vapi credential"], ["public_base_url", "Public API address"], ["live_voice_enabled", "Live voice switch"]];

export default function AgentPage() {
  const a = useLoad<Agent>("/api/agent");
  return (
    <Shell title="AI agent">
      {a.error ? <ErrorBox error={a.error} retry={a.reload} /> : !a.data ? <Loading rows={8} /> : (
        <div className="stack">
          <div className="grid g3" style={{ alignItems: "start" }}>
            <section className="card stack-s">
              <h3>{a.data.name}, for {a.data.company}</h3>
              <p className="small muted">Prompt version {a.data.prompt_version}</p>
              <p className="small"><strong>Greeting:</strong> {a.data.first_message}</p>
              <p className="tiny muted">The voice, speech model and transcriber are chosen in the Vapi dashboard. ESTARA&apos;s sync sets the instructions, tools and greeting.</p>
            </section>
            <section className="card stack-s">
              <h3>Voice connection</h3>
              <dl className="kv">{VOICE.map(([k, t]) => {
                const v = a.data!.voice[k];
                return <div key={k} style={{ display: "contents" }}><dt>{t}</dt><dd>{typeof v === "boolean" ? <Badge tone={v ? "ok" : "bad"}>{v ? "Set" : "Not set"}</Badge> : v ? <code className="tiny">{v}</code> : <Badge tone="bad">Not set</Badge>}</dd></div>;
              })}</dl>
            </section>
            <section className="card stack-s">
              <h3>Demo limits</h3>
              <dl className="kv">
                <dt>Longest call</dt><dd>{Number(a.data.limits.max_call_seconds) / 60} minutes</dd>
                <dt>Live calls a day</dt><dd>{String(a.data.limits.voice_calls_per_day)}</dd>
                <dt>Per visitor an hour</dt><dd>{String(a.data.limits.voice_calls_per_ip_hour)}</dd>
              </dl>
            </section>
          </div>
          <section className="card stack-s">
            <h3>Tools {a.data.name} can use</h3>
            <p className="small muted">She has no facts of her own: every price, date and availability comes from these lookups against your data.</p>
            <div className="table-wrap"><table>
              <thead><tr><th>Tool</th><th>What it does</th><th>Inputs</th><th>Calls</th><th>Avg time</th><th>Errors</th></tr></thead>
              <tbody>{a.data.tools.map((t) => {
                const u = a.data!.tool_usage.find((x) => x.tool === t.name);
                return (
                  <tr key={t.name}>
                    <td><code>{t.name}</code></td>
                    <td className="wrap small" style={{ maxWidth: 420 }}>{t.description}</td>
                    <td className="wrap tiny">{Object.keys(t.parameters.properties || {}).join(", ") || "—"}</td>
                    <td className="num">{u?.calls ?? 0}</td><td className="num">{u ? `${u.avg_ms} ms` : "—"}</td><td className="num">{u?.errors ?? 0}</td>
                  </tr>);
              })}</tbody>
            </table></div>
          </section>
          <section className="card stack-s">
            <h3>Instructions sent to the voice agent</h3>
            <pre>{a.data.system_prompt}</pre>
          </section>
        </div>
      )}
    </Shell>
  );
}
