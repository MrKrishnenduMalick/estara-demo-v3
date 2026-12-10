"use client";

import Link from "next/link";
import { useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, ErrorBox, Loading, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";

type Tool = { name: string; vapi_tool_id: string | null; status: string; attached: boolean; last_synced_at: string | null;
  last_verified_at: string | null; problems: string[]; last_test_at: string | null; last_test_ok: boolean | null;
  live_verified_at: string | null; description: string; parameters: string[] };
type Tools = { ready: boolean; missing: string[]; tools: Tool[] };

const TONE: Record<string, string> = { synced: "ok", verified: "ok", not_synced: "", drift: "bad", error: "bad" };

function ToolsView() {
  const me = useMe();
  const t = useLoad<Tools>("/api/tools");
  const [busy, setBusy] = useState<string | null>(null);
  const [out, setOut] = useState<string | null>(null);
  async function run(action: string) {
    setBusy(action); setOut(null);
    try {
      const r = await api<Record<string, unknown>>(`/api/tools/${action}`, { method: "POST" });
      setOut(JSON.stringify(r, null, 2)); t.reload();
    } catch (e) { setOut((e as Error).message); }
    setBusy(null);
  }
  if (t.error) return <ErrorBox error={t.error} retry={t.reload} />;
  if (!t.data) return <Loading />;
  const manage = can(me, "tools.manage");
  return (
    <div className="stack">
      <section className="card stack-s">
        <div className="between">
          <h3>Vapi function tools</h3>
          {manage ? (
            <div className="row">
              <button className="btn" disabled={!!busy} onClick={() => run("test")}>{busy === "test" ? "Testing…" : "Test the gateway"}</button>
              <button className="btn" disabled={!!busy || !t.data.ready} onClick={() => run("verify")}>{busy === "verify" ? "Checking…" : "Verify in Vapi"}</button>
              <button className="btn primary" disabled={!!busy || !t.data.ready} onClick={() => run("sync")}>{busy === "sync" ? "Syncing…" : "Sync to Vapi"}</button>
            </div>
          ) : <span className="small muted">Only an administrator can sync tools.</span>}
        </div>
        <p className="small">Connecting Vapi, choosing the assistant and the full sync history are on the <Link href="/app/integrations/">Vapi integration</Link> page.</p>
        {!t.data.ready ? (
          <p className="notice small">Not connected to Vapi yet. Set these on the API server first: {t.data.missing.join(", ")}. The test runs without them; it calls every tool through ESTARA&apos;s own gateway.</p>
        ) : <p className="small muted">Sync creates or updates each tool in your Vapi account and attaches it to the assistant. Verify checks that Vapi still matches.</p>}
        {out && <pre>{out}</pre>}
      </section>
      <div className="table-wrap"><table>
        <thead><tr><th>Tool</th><th>Status</th><th>Attached</th><th>Last sync</th><th>Gateway test</th><th>Used on a real call</th><th>Problems</th></tr></thead>
        <tbody>{t.data.tools.map((x) => (
          <tr key={x.name}>
            <td><code>{x.name}</code><div className="tiny muted">{x.vapi_tool_id || "No Vapi id yet"}</div></td>
            <td><Badge tone={TONE[x.status]}>{x.status.replace(/_/g, " ")}</Badge></td>
            <td>{x.attached ? "Yes" : "No"}</td>
            <td className="small">{when(x.last_synced_at)}</td>
            <td className="small">{x.last_test_ok == null ? "—" : x.last_test_ok ? <Badge tone="ok">passed</Badge> : <Badge tone="bad">failed</Badge>}</td>
            <td className="small">{x.live_verified_at ? when(x.live_verified_at) : "Not yet"}</td>
            <td className="wrap tiny">{x.problems?.join("; ") || "—"}</td>
          </tr>))}</tbody>
      </table></div>
    </div>
  );
}

export default function ToolsPage() {
  return <Shell title="Voice tools"><ToolsView /></Shell>;
}
