"use client";

import { Fragment, useState, type FormEvent } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, Empty, ErrorBox, Loading, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, when } from "@/lib/format";

// Everything here goes through the ESTARA API. The private Vapi key is sent once, stored
// encrypted on the server and never returned; this page only ever sees its last 4 characters.

type Status = {
  state: "incomplete" | "needs_sync" | "synced" | "verified";
  missing: string[];
  key: { set: boolean; source: string | null; hint: string | null; error: string | null };
  assistant: { id: string | null; name: string | null };
  public_base_url: string | null; tools_url: string | null; events_url: string | null;
  auth_mode: string | null; credential_id: string | null; webhook_secret_set: boolean;
  transfer: { number_set: boolean; mode: string; enabled: boolean; note: string | null };
  recording_enabled: boolean; manage_prompt: boolean; prompt_version: string; public_key_set: boolean;
  mode: "adopt" | "manage"; manage_events: boolean;
  tools: { total: number; attached: number; verified: number };
  last_sync: { at: string; ok: boolean; error: string | null } | null;
  last_error: string | null; connected_at: string | null;
  editable: Record<string, string>; managed_elsewhere: Record<string, string>;
};
type Assistant = { id: string; name: string; model: string; voice: string; tools: number; updated_at: string | null; selected: boolean };
type AssistantView = {
  id: string; settings: Record<string, string | number | null>; first_message: string | null;
  system_prompt_preview: string; prompt_is_estara: boolean; prompt_addendum: string; stored_first_message: string;
  server_url: string | null; server_auth: string; server_messages: string[]; tool_ids: string[];
  max_duration_seconds: number | null; recording_enabled: boolean;
  editable: Record<string, string>; managed_elsewhere: Record<string, string>;
};
type Tool = { name: string; status: string; attached: boolean; vapi_tool_id: string | null; last_synced_at: string | null;
  last_verified_at: string | null; problems: string[]; last_test_ok: boolean | null; last_test_at: string | null;
  live_verified_at: string | null; description: string; parameters: { properties: Record<string, unknown>; required: string[] };
  start_message: string };
type Run = { id: string; action: string; ok: boolean; actor: string; summary: Record<string, unknown>; error: string | null; started_at: string };
type Log = { at: string; call: string; tool: string; ok: boolean; status: string | null; ms: number; arguments: Record<string, unknown> };

const STATE: Record<Status["state"], [string, string]> = {
  incomplete: ["Setup incomplete", "bad"], needs_sync: ["Connected, tools not synced", "brass"],
  synced: ["Synced, not verified", "warm"], verified: ["Verified", "ok"],
};
const TONE: Record<string, string> = { synced: "warm", verified: "ok", not_synced: "", drift: "bad", missing: "bad", error: "bad" };

function useAction(after: () => void) {
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string; data?: unknown } | null>(null);
  async function run(name: string, path: string, init: RequestInit & { json?: unknown } = { method: "POST" }, okText?: string) {
    setBusy(name); setMsg(null);
    try {
      const data = await api<Record<string, unknown>>(path, init);
      const ok = data?.ok !== false;
      setMsg({ ok, text: ok ? okText || "Done." : "Finished with problems: see the details below.", data });
      after();
      return data;
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
      after();
      return null;
    } finally { setBusy(null); }
  }
  return { busy, msg, run, setMsg };
}

type Step = { step: string; status: string; detail: string };
const STEP_TONE: Record<string, string> = { ok: "ok", failed: "bad", warning: "brass", skipped: "" };

function Result({ msg }: { msg: { ok: boolean; text: string; data?: unknown } | null }) {
  const [open, setOpen] = useState(false);
  if (!msg) return null;
  const data = (msg.data || {}) as { steps?: Step[]; warnings?: string[]; renamed?: { tool: string; as: string }[] };
  return (
    <div className={`notice small ${msg.ok ? "" : "bad"}`} role="status">
      {data.steps && (
        <div className="stack-s" style={{ marginBottom: 8 }}>{data.steps.map((x) => (
          <div key={x.step} className="row small"><Badge tone={STEP_TONE[x.status]}>{x.status}</Badge><strong>{x.step}</strong><span className="muted">{x.detail}</span></div>
        ))}</div>
      )}
      {data.warnings && data.warnings.length > 0 && <ul className="small" style={{ margin: "0 0 8px 16px" }}>{data.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      {data.renamed && data.renamed.length > 0 && <div className="small">Created under another name to avoid clashing with your own tools: {data.renamed.map((r) => `${r.tool} as ${r.as}`).join(", ")}.</div>}
      <div className="between"><span>{msg.text}</span>
        {msg.data != null && <button className="btn small ghost" onClick={() => setOpen(!open)}>{open ? "Hide" : "Details"}</button>}</div>
      {open && <pre style={{ maxHeight: 320, overflow: "auto" }}>{JSON.stringify(msg.data, null, 2)}</pre>}
    </div>
  );
}

function Connection({ s, admin, reload }: { s: Status; admin: boolean; reload: () => void }) {
  const [key, setKey] = useState("");
  const a = useAction(reload);
  async function connect(e: FormEvent) {
    e.preventDefault();
    const out = await a.run("connect", "/api/admin/integrations/vapi/connect", { method: "POST", json: { api_key: key } },
      "Connected. The key is stored encrypted on the server.");
    if (out) setKey("");
  }
  return (
    <section className="card stack-s">
      <div className="between"><h2>1. Connect Vapi</h2>
        <Badge tone={s.key.set ? "ok" : "bad"}>{s.key.set ? "Connected" : "Not connected"}</Badge></div>
      {s.key.error && <p className="notice bad small">{s.key.error}</p>}
      <div className="kv">
        <span className="muted">Private API key</span>
        <span>{s.key.set ? `${s.key.source === "environment" ? "From the VAPI_API_KEY setting" : `Saved ${s.key.hint || ""}`}` : "Not set"}</span>
        <span className="muted">Connected</span><span>{s.connected_at ? when(s.connected_at) : "—"}</span>
      </div>
      {admin && (
        <form onSubmit={connect} className="row" autoComplete="off">
          <div className="field" style={{ flex: 1, minWidth: 240 }}>
            <label htmlFor="vk">{s.key.set ? "Replace the private API key" : "Vapi private API key"}</label>
            <input id="vk" type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="From Vapi: Organization settings, API keys (private)" autoComplete="new-password" />
          </div>
          <button className="btn primary" disabled={key.trim().length < 8 || !!a.busy}>{a.busy === "connect" ? "Checking…" : "Connect"}</button>
          {s.key.set && <button type="button" className="btn" disabled={!!a.busy}
            onClick={() => a.run("test", "/api/admin/integrations/vapi/test-connection", { method: "POST" }, "Connection test passed.")}>Test connection</button>}
          {s.key.source === "dashboard" && <button type="button" className="btn danger" disabled={!!a.busy}
            onClick={() => a.run("disconnect", "/api/admin/integrations/vapi/disconnect", { method: "POST" }, "The saved key was removed.")}>Forget key</button>}
        </form>
      )}
      <p className="tiny muted">ESTARA checks the key with Vapi before saving it. A refused key is never stored. The key is never shown again or sent to the browser.</p>
      <Result msg={a.msg} />
    </section>
  );
}

function ServerSettings({ s, admin, reload }: { s: Status; admin: boolean; reload: () => void }) {
  const [form, setForm] = useState({ public_base_url: s.public_base_url || "", credential_id: s.credential_id || "",
    transfer_number: "", transfer_mode: s.transfer.mode, public_key: "", manage_prompt: s.manage_prompt });
  const a = useAction(reload);
  function save(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { public_base_url: form.public_base_url, credential_id: form.credential_id,
      transfer_mode: form.transfer_mode, manage_prompt: form.manage_prompt };
    if (form.transfer_number.trim()) body.transfer_number = form.transfer_number.trim();
    if (form.public_key.trim()) body.public_key = form.public_key.trim();
    a.run("save", "/api/admin/integrations/vapi/settings", { method: "PUT", json: body }, "Saved. Run Sync tools to apply them to Vapi.");
  }
  return (
    <section className="card stack-s">
      <h2>2. Server and webhook</h2>
      <div className="kv">
        <span className="muted">Tools URL</span><span><code>{s.tools_url || "needs the public address"}</code></span>
        <span className="muted">Events URL</span><span><code>{s.events_url || "needs the public address"}</code></span>
        <span className="muted">Webhook authentication</span>
        <span>{s.auth_mode === "credential" ? "Vapi credential (Bearer)" : s.auth_mode === "header" ? "Shared secret in the Authorization header (generated by ESTARA)" : "Not set"}</span>
        <span className="muted">Call recording</span><span>{s.recording_enabled ? "On (RECORDING_ENABLED)" : "Off (default; turn on only with consent and a legal basis)"}</span>
        <span className="muted">Live transfer</span><span>{s.transfer.enabled ? `On (${s.transfer.mode})` : s.transfer.note || (s.transfer.number_set ? "Number set" : "No number: callbacks instead")}</span>
      </div>
      {admin && (
        <form onSubmit={save} className="stack-s">
          <div className="grid g2">
            <div className="field"><label htmlFor="pb">Public https address of this API</label>
              <input id="pb" value={form.public_base_url} onChange={(e) => setForm({ ...form, public_base_url: e.target.value })} placeholder="https://estara-api.onrender.com" /></div>
            <div className="field"><label htmlFor="cr">Vapi credential id (optional)</label>
              <input id="cr" value={form.credential_id} onChange={(e) => setForm({ ...form, credential_id: e.target.value })} placeholder="Leave empty to use the generated secret" /></div>
            <div className="field"><label htmlFor="tn">Transfer number (E.164)</label>
              <input id="tn" value={form.transfer_number} onChange={(e) => setForm({ ...form, transfer_number: e.target.value })} placeholder={s.transfer.number_set ? "Set: enter a new one to change it" : "+9198…"} /></div>
            <div className="field"><label htmlFor="tm">Transfer mode</label>
              <select id="tm" value={form.transfer_mode} onChange={(e) => setForm({ ...form, transfer_mode: e.target.value })}>
                <option value="blind-transfer">Blind transfer</option>
                <option value="warm-transfer-say-summary">Warm, say a summary (Twilio/Vapi numbers)</option>
                <option value="warm-transfer-say-message">Warm, say a message</option>
              </select></div>
            <div className="field"><label htmlFor="pk">Vapi public key (for the website&apos;s Talk button)</label>
              <input id="pk" value={form.public_key} onChange={(e) => setForm({ ...form, public_key: e.target.value })} placeholder={s.public_key_set ? "Set: enter a new one to change it" : "Public key"} /></div>
            <label className="row small" style={{ alignSelf: "end" }}>
              <input type="checkbox" checked={form.manage_prompt} onChange={(e) => setForm({ ...form, manage_prompt: e.target.checked })} />
              ESTARA writes the system prompt and first message on sync
            </label>
          </div>
          <div><button className="btn primary" disabled={!!a.busy}>{a.busy ? "Saving…" : "Save settings"}</button></div>
        </form>
      )}
      <Result msg={a.msg} />
    </section>
  );
}

function AssistantPicker({ s, admin, reload }: { s: Status; admin: boolean; reload: () => void }) {
  const list = useLoad<Assistant[]>(s.key.set && admin ? "/api/admin/integrations/vapi/assistants" : null);
  const [name, setName] = useState("ESTARA receptionist");
  const [mode, setMode] = useState<"adopt" | "manage">("adopt");
  const [events, setEvents] = useState(true);
  const a = useAction(() => { reload(); list.reload(); });
  return (
    <section className="card stack-s">
      <div className="between"><h2>3. Choose the assistant</h2>
        <span className="small">{s.assistant.id ? <>Selected: <strong>{s.assistant.name || s.assistant.id}</strong> <Badge tone={s.mode === "manage" ? "brass" : ""}>{s.mode === "manage" ? "managed" : "adopted"}</Badge></> : "None selected"}</span></div>
      {!s.key.set ? <p className="small muted">Connect Vapi first.</p> : !admin ? <p className="small muted">Only an administrator can change the assistant.</p> : (
        <>
          {list.error && <ErrorBox error={list.error} retry={list.reload} />}
          {list.loading && !list.data ? <Loading rows={2} /> : list.data && list.data.length === 0 ? <Empty>No assistants in this Vapi account yet. Create one below.</Empty> : (
            <div className="table-wrap"><table>
              <thead><tr><th>Assistant</th><th>Model</th><th>Voice</th><th>Tools</th><th>Updated</th><th /></tr></thead>
              <tbody>{(list.data || []).map((x) => (
                <tr key={x.id}>
                  <td><strong>{x.name}</strong><div className="tiny muted"><code>{x.id}</code></div></td>
                  <td className="small">{x.model}</td><td className="small">{x.voice}</td><td className="num">{x.tools}</td>
                  <td className="small">{ago(x.updated_at)}</td>
                  <td style={{ textAlign: "right" }}>{x.selected || x.id === s.assistant.id ? <Badge tone="ok">selected</Badge> :
                    <button className="btn small" disabled={!!a.busy} onClick={() => a.run("select", "/api/admin/integrations/vapi/assistant/select", { method: "POST", json: { assistant_id: x.id, mode, manage_events: events } }, `Selected ${x.name} (${mode === "adopt" ? "only its tools will change" : "managed by ESTARA"}). Now sync the tools.`)}>Use this one</button>}</td>
                </tr>))}</tbody>
            </table></div>
          )}
          <fieldset className="stack-s" style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
            <legend className="small">How ESTARA uses an existing assistant</legend>
            <label className="row small"><input type="radio" name="mode" checked={mode === "adopt"} onChange={() => setMode("adopt")} />
              <span><strong>Adopt (recommended)</strong>: only its tool list changes. Its prompt, model, voice, recording and every other setting stay as they are.</span></label>
            {mode === "adopt" && <label className="row small" style={{ marginLeft: 24 }}><input type="checkbox" checked={events} onChange={(e) => setEvents(e.target.checked)} />
              Also send call events to ESTARA (needed for call summaries, the fact check and transfer outcomes)</label>}
            <label className="row small"><input type="radio" name="mode" checked={mode === "manage"} onChange={() => setMode("manage")} />
              <span><strong>Manage</strong>: ESTARA also writes the prompt, first message, call events and recording setting (off), as for an assistant it creates.</span></label>
          </fieldset>
          <form className="row" onSubmit={(e) => { e.preventDefault(); a.run("create", "/api/admin/integrations/vapi/assistant/create", { method: "POST", json: { name } }, "Assistant created and selected. Now sync the tools."); }}>
            <div className="field" style={{ flex: 1, minWidth: 220 }}><label htmlFor="an">Or create a new assistant</label>
              <input id="an" value={name} maxLength={40} onChange={(e) => setName(e.target.value)} /></div>
            <button className="btn" disabled={!name.trim() || !!a.busy}>{a.busy === "create" ? "Creating…" : "Create in Vapi"}</button>
          </form>
        </>
      )}
      <Result msg={a.msg} />
    </section>
  );
}

const FIELDS: [string, string, string?][] = [
  ["name", "Assistant name"], ["model_provider", "Model provider"], ["model", "Model"], ["temperature", "Temperature", "number"],
  ["voice_provider", "Voice provider"], ["voice_id", "Voice id"], ["transcriber_language", "Speech recognition language"],
];

function AssistantConfig({ s, admin }: { s: Status; admin: boolean }) {
  const cfg = useLoad<AssistantView>(s.assistant.id && s.key.set && admin ? "/api/admin/integrations/vapi/assistant" : null);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const a = useAction(() => cfg.reload());
  if (!s.assistant.id || !s.key.set || !admin) return null;
  if (cfg.error) return <ErrorBox error={cfg.error} retry={cfg.reload} />;
  if (!cfg.data) return <Loading rows={3} />;
  const c = cfg.data;
  const val = (k: string, fallback: unknown) => (k in edit ? edit[k] : fallback == null ? "" : String(fallback));
  function save() {
    const body: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(edit)) body[k] = k === "temperature" ? Number(v) : v;
    a.run("save", "/api/admin/integrations/vapi/assistant", { method: "PATCH", json: body }, "Vapi applied every change.").then(() => setEdit({}));
  }
  return (
    <section className="card stack-s">
      <h2>Assistant settings</h2>
      <div className="kv small">
        <span className="muted">System prompt</span><span>{c.prompt_is_estara ? `ESTARA's (${s.prompt_version})` : "Not ESTARA's yet: run Sync tools"}</span>
        <span className="muted">Server URL</span><span><code>{c.server_url || "not set"}</code> ({c.server_auth})</span>
        <span className="muted">Server messages</span><span>{c.server_messages.join(", ") || "—"}</span>
        <span className="muted">Tools attached</span><span>{c.tool_ids.length}</span>
        <span className="muted">Max call length</span><span>{c.max_duration_seconds ? `${c.max_duration_seconds} s` : "Vapi default"}</span>
        <span className="muted">Recording</span><span>{c.recording_enabled ? "On" : "Off"}</span>
      </div>
      <div className="grid g2">
        {FIELDS.map(([k, labelText, type]) => (
          <div key={k} className="field"><label htmlFor={`f-${k}`}>{labelText}</label>
            <input id={`f-${k}`} type={type || "text"} step={type ? "0.1" : undefined} value={val(k, c.settings[k])} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></div>
        ))}
        <div className="field"><label htmlFor="f-fm">First message (applied on sync)</label>
          <textarea id="f-fm" value={val("first_message", c.stored_first_message || c.first_message)} onChange={(e) => setEdit({ ...edit, first_message: e.target.value })} /></div>
        <div className="field"><label htmlFor="f-pa">Extra instructions (appended to ESTARA&apos;s prompt on sync)</label>
          <textarea id="f-pa" value={val("prompt_addendum", c.prompt_addendum)} onChange={(e) => setEdit({ ...edit, prompt_addendum: e.target.value })} /></div>
      </div>
      <div className="row"><button className="btn primary" disabled={!Object.keys(edit).length || !!a.busy} onClick={save}>{a.busy ? "Saving…" : "Save to Vapi"}</button>
        <span className="tiny muted">Each value is read back from Vapi; anything Vapi did not apply is reported, not assumed.</span></div>
      {a.msg?.data != null && typeof a.msg.data === "object" && (
        <div className="small">
          {Object.keys((a.msg.data as { applied?: object }).applied || {}).length > 0 && <div>Applied: {Object.keys((a.msg.data as { applied: object }).applied).join(", ")}</div>}
          {Object.keys((a.msg.data as { not_applied?: object }).not_applied || {}).length > 0 && <div className="badge bad">Not applied by Vapi: {Object.keys((a.msg.data as { not_applied: object }).not_applied).join(", ")}</div>}
          {Object.keys((a.msg.data as { stored?: object }).stored || {}).length > 0 && <div className="muted">Saved for the next sync: {Object.keys((a.msg.data as { stored: object }).stored).join(", ")}</div>}
        </div>
      )}
      <Result msg={a.msg} />
      <details><summary className="small">Managed elsewhere</summary>
        <div className="kv small" style={{ marginTop: 8 }}>{Object.entries(c.managed_elsewhere).map(([k, v]) => <Fragment key={k}><span className="muted">{k}</span><span>{v}</span></Fragment>)}</div>
      </details>
      <details><summary className="small">Current system prompt (first part)</summary><pre style={{ whiteSpace: "pre-wrap" }}>{c.system_prompt_preview}</pre></details>
    </section>
  );
}

function Tools({ s, admin, reload }: { s: Status; admin: boolean; reload: () => void }) {
  const tools = useLoad<Tool[]>("/api/admin/integrations/vapi/tools");
  const a = useAction(() => { reload(); tools.reload(); });
  const [open, setOpen] = useState<string | null>(null);
  const [args, setArgs] = useState("{}");
  const ready = s.key.set && !!s.assistant.id && !!s.public_base_url;
  function testOne(name: string) {
    let parsed: unknown = null;
    try { parsed = args.trim() ? JSON.parse(args) : null; } catch { a.setMsg({ ok: false, text: "Arguments must be valid JSON" }); return; }
    a.run(`t-${name}`, `/api/admin/integrations/vapi/tools/${name}/test`, { method: "POST", json: { arguments: parsed } }, `${name} answered through the gateway (rolled back).`);
  }
  return (
    <section className="card stack-s">
      <div className="between"><h2>4. Tools from the backend registry</h2>
        {admin && (
          <div className="row">
            <button className="btn" disabled={!!a.busy} onClick={() => a.run("test", "/api/admin/integrations/vapi/test", { method: "POST" }, "Every tool answered through the gateway. Nothing was saved.")}>{a.busy === "test" ? "Testing…" : "Test all tools"}</button>
            <button className="btn" disabled={!!a.busy || !ready} onClick={() => a.run("verify", "/api/admin/integrations/vapi/verify", { method: "POST" }, "Vapi matches the registry.")}>{a.busy === "verify" ? "Checking…" : "Verify in Vapi"}</button>
            <button className="btn primary" disabled={!!a.busy || !ready} onClick={() => a.run("sync", "/api/admin/integrations/vapi/sync", { method: "POST" }, "Tools synced and attached. Run Verify to confirm.")}>{a.busy === "sync" ? "Syncing…" : "Sync tools"}</button>
          </div>
        )}
      </div>
      <p className="small muted">Each tool is defined once in the backend, with its handler, and carries an &ldquo;ESTARA-managed tool&rdquo; marker in Vapi. Sync creates or updates only marked tools pointing at this server, attaches them, removes ESTARA tools that no longer exist, and never touches your own tools (a clashing name gets an estara_ copy instead). Tests call ESTARA&apos;s gateway directly{s.public_base_url ? " through the public address" : " in-process"}; they do not involve Vapi.</p>
      {!ready && <p className="notice small">Before syncing: {s.missing.join(", ") || "select an assistant"}.</p>}
      <Result msg={a.msg} />
      {tools.error ? <ErrorBox error={tools.error} retry={tools.reload} /> : !tools.data ? <Loading /> : (
        <div className="table-wrap"><table>
          <thead><tr><th>Tool</th><th>In Vapi</th><th>Attached</th><th>Last sync</th><th>Gateway test</th><th>Used on a real call</th><th /></tr></thead>
          <tbody>{tools.data.map((t) => (
            <Fragment key={t.name}>
              <tr>
                <td><code>{t.name}</code><div className="tiny muted wrap">{t.description.slice(0, 110)}{t.description.length > 110 ? "…" : ""}</div></td>
                <td><Badge tone={TONE[t.status]}>{t.status.replace(/_/g, " ")}</Badge>{t.problems?.length ? <div className="tiny" style={{ color: "var(--bad)" }}>{t.problems.join("; ")}</div> : null}</td>
                <td>{t.attached ? "Yes" : "No"}</td>
                <td className="small">{when(t.last_synced_at)}</td>
                <td>{t.last_test_ok == null ? <span className="muted small">—</span> : t.last_test_ok ? <Badge tone="ok">passed</Badge> : <Badge tone="bad">failed</Badge>}</td>
                <td className="small">{t.live_verified_at ? ago(t.live_verified_at) : "Not yet"}</td>
                <td style={{ textAlign: "right" }}><button className="btn small ghost" onClick={() => { setOpen(open === t.name ? null : t.name); setArgs("{}"); }}>{open === t.name ? "Close" : "Inspect"}</button></td>
              </tr>
              {open === t.name && (
                <tr><td colSpan={7}>
                  <div className="grid g2">
                    <div className="stack-s"><div className="small muted">Input schema (required: {t.parameters.required.join(", ") || "none"})</div>
                      <pre style={{ maxHeight: 260, overflow: "auto" }}>{JSON.stringify(t.parameters.properties, null, 2)}</pre>
                      <div className="tiny muted">Said while it runs: {t.start_message ? `"${t.start_message}"` : "nothing (silent)"}</div></div>
                    {admin && <div className="stack-s"><label className="small" htmlFor={`a-${t.name}`}>Test arguments (JSON)</label>
                      <textarea id={`a-${t.name}`} value={args} onChange={(e) => setArgs(e.target.value)} style={{ fontFamily: "monospace", minHeight: 140 }} />
                      <div><button className="btn small primary" disabled={!!a.busy} onClick={() => testOne(t.name)}>{a.busy === `t-${t.name}` ? "Running…" : "Run this tool"}</button></div></div>}
                  </div>
                </td></tr>
              )}
            </Fragment>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}

function History({ tick }: { tick: number }) {
  const runs = useLoad<Run[]>("/api/admin/integrations/vapi/history?limit=30", [tick]);
  const logs = useLoad<Log[]>("/api/admin/integrations/vapi/logs?limit=30", [tick]);
  return (
    <div className="grid g2" style={{ alignItems: "start" }}>
      <section className="card stack-s">
        <h2>Synchronisation history</h2>
        {runs.error ? <ErrorBox error={runs.error} /> : !runs.data ? <Loading /> : runs.data.length === 0 ? <p className="small muted">Nothing yet.</p> : (
          <ul className="timeline">{runs.data.map((r) => (
            <li key={r.id}>
              <div className="between small"><span><strong>{r.action.replace(/_/g, " ")}</strong> by {r.actor}</span><Badge tone={r.ok ? "ok" : "bad"}>{r.ok ? "ok" : "failed"}</Badge></div>
              {r.error && <div className="tiny" style={{ color: "var(--bad)" }}>{r.error}</div>}
              {!r.error && Object.keys(r.summary || {}).length > 0 && <div className="tiny muted wrap">{Object.entries(r.summary).filter(([, v]) => v !== null && !(Array.isArray(v) && !v.length)).slice(0, 5).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.length : String(v)}`).join(", ")}</div>}
              <div className="tiny muted">{when(r.started_at)}</div>
            </li>))}</ul>
        )}
      </section>
      <section className="card stack-s">
        <h2>Recent tool calls from conversations</h2>
        {logs.error ? <ErrorBox error={logs.error} /> : !logs.data ? <Loading /> : logs.data.length === 0 ? <p className="small muted">No calls yet.</p> : (
          <div className="table-wrap"><table><tbody>{logs.data.map((l, i) => (
            <tr key={i}><td className="small"><code>{l.tool}</code><div className="tiny muted">{ago(l.at)}, {l.ms} ms</div></td>
              <td><Badge tone={l.ok ? "ok" : "bad"}>{l.status || (l.ok ? "ok" : "error")}</Badge></td></tr>))}</tbody></table></div>
        )}
      </section>
    </div>
  );
}

function Integration() {
  const me = useMe();
  const st = useLoad<Status>("/api/admin/integrations/vapi");
  const [tick, setTick] = useState(0);
  const reload = () => { st.reload(); setTick((t) => t + 1); };
  if (st.error) return <ErrorBox error={st.error} retry={st.reload} />;
  if (!st.data) return <Loading rows={6} />;
  const s = st.data;
  const admin = can(me, "tools.manage");
  const [label, tone] = STATE[s.state];
  return (
    <div className="stack">
      <section className="card between">
        <div className="stack-s">
          <div className="row"><h2>Vapi</h2><Badge tone={tone}>{label}</Badge></div>
          <div className="small muted">{s.tools.attached}/{s.tools.total} tools attached, {s.tools.verified} verified.
            {s.last_sync ? ` Last sync ${ago(s.last_sync.at)}${s.last_sync.ok ? "" : " (failed)"}.` : " Never synced."}</div>
          {s.last_error && <div className="tiny" style={{ color: "var(--bad)" }}>Last error: {s.last_error}</div>}
        </div>
        {!admin && <span className="small muted">View only: an administrator manages this integration.</span>}
      </section>
      <Connection s={s} admin={admin} reload={reload} />
      <ServerSettings key={`${s.public_base_url}-${s.credential_id}-${s.transfer.mode}`} s={s} admin={admin} reload={reload} />
      <AssistantPicker s={s} admin={admin} reload={reload} />
      <AssistantConfig key={s.assistant.id || "none"} s={s} admin={admin} />
      <Tools s={s} admin={admin} reload={reload} />
      <History tick={tick} />
    </div>
  );
}

export default function IntegrationsPage() {
  return <Shell title="Vapi integration"><Integration /></Shell>;
}
