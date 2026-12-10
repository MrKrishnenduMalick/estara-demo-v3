"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Badge, Empty, ErrorBox, Loading, useLoad } from "@/components/ui";
import { upload } from "@/lib/api";
import { when } from "@/lib/format";

type Field = { name: string; required: boolean; aliases: string[] };
type Batch = { id: string; filenames: string[]; status: string; data_source: string; counts: Record<string, number>; created_at?: string };

const key = (s: string) => s.trim().toLowerCase().replace(/[\s\-/]+/g, "_");

async function columnsOf(file: File): Promise<string[]> {
  const text = await file.slice(0, 200_000).text();
  if (file.name.toLowerCase().endsWith(".csv")) {
    const first = text.split(/\r?\n/)[0] || "";
    return first.split(",").map((c) => c.replace(/^"|"$/g, "").trim()).filter(Boolean);
  }
  const m = text.match(/\{[^{}]*?"([^"]+)"\s*:/);
  try {
    const all = JSON.parse(await file.text());
    const rows = Array.isArray(all) ? all : all.properties;
    return rows?.length ? Object.keys(rows[0]) : [];
  } catch { return m ? [m[1]] : []; }
}

function Imports() {
  const router = useRouter();
  const fields = useLoad<{ fields: Field[] }>("/api/imports/fields");
  const history = useLoad<Batch[]>("/api/imports");
  const [files, setFiles] = useState<File[]>([]);
  const [columns, setColumns] = useState<string[]>([]);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [source, setSource] = useState("client");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function choose(list: FileList | null) {
    const fs = Array.from(list || []);
    setFiles(fs); setErr(null);
    if (!fs.length || !fields.data) return;
    const cols = await columnsOf(fs[0]);
    setColumns(cols);
    const byKey = new Map(cols.map((c) => [key(c), c]));
    const auto: Record<string, string> = {};
    fields.data.fields.forEach((f) => {
      for (const cand of [f.name, ...f.aliases]) { const c = byKey.get(cand); if (c) { auto[f.name] = c; break; } }
    });
    setMapping(auto);
  }

  async function send() {
    setBusy(true); setErr(null);
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    form.append("data_source", source);
    form.append("mapping", JSON.stringify(mapping));
    try {
      const b = await upload<Batch>("/api/imports", form);
      router.push(`/app/import/?id=${b.id}`);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }

  const missing = fields.data?.fields.filter((f) => f.required && !mapping[f.name]) || [];
  return (
    <div className="stack">
      <section className="card stack">
        <div className="stack-s">
          <h2>Upload property data</h2>
          <p className="small muted">JSON or CSV, up to 10 MB a file. You&apos;ll see a preview of what changes before anything is saved.</p>
        </div>
        <div className="filters">
          <div className="field" style={{ gridColumn: "span 2" }}>
            <label htmlFor="files">Files</label>
            <input id="files" type="file" accept=".json,.csv,application/json,text/csv" multiple onChange={(e) => choose(e.target.files)} />
          </div>
          <div className="field">
            <label htmlFor="src">This data is</label>
            <select id="src" value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="client">Your company&apos;s listings</option>
              <option value="demo">Demo data (removed by demo reset)</option>
            </select>
          </div>
        </div>
        {columns.length > 0 && fields.data && (
          <details open={missing.length > 0}>
            <summary className="small" style={{ cursor: "pointer", fontWeight: 600 }}>
              Column matching: {Object.keys(mapping).length} of {fields.data.fields.length} fields matched
              {missing.length > 0 && <span style={{ color: "var(--danger)" }}>, {missing.length} required missing</span>}
            </summary>
            <div className="filters" style={{ marginTop: 12 }}>
              {fields.data.fields.map((f) => (
                <div className="field" key={f.name}>
                  <label htmlFor={`m-${f.name}`}>{f.name.replace(/_/g, " ")}{f.required ? " *" : ""}</label>
                  <select id={`m-${f.name}`} value={mapping[f.name] || ""} onChange={(e) => {
                    const n = { ...mapping }; if (e.target.value) n[f.name] = e.target.value; else delete n[f.name]; setMapping(n);
                  }}>
                    <option value="">Not in file</option>
                    {columns.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                </div>
              ))}
            </div>
          </details>
        )}
        {err && <ErrorBox error={err} />}
        <div className="row">
          <button className="btn primary" disabled={!files.length || busy} onClick={send}>{busy ? "Checking files…" : "Preview import"}</button>
          <span className="small muted">Columns are matched automatically by name; change any match above.</span>
        </div>
      </section>
      <section className="stack-s">
        <h2>Past imports</h2>
        {history.error ? <ErrorBox error={history.error} /> : !history.data ? <Loading /> : !history.data.length ? <Empty>No imports yet.</Empty> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Files</th><th>Data</th><th>Status</th><th>Rows</th><th>New</th><th>Updated</th><th>Invalid</th><th>When</th></tr></thead>
            <tbody>{history.data.map((b) => (
              <tr key={b.id}>
                <td className="wrap"><Link href={`/app/import/?id=${b.id}`}>{b.filenames.slice(0, 2).join(", ")}{b.filenames.length > 2 ? ` and ${b.filenames.length - 2} more` : ""}</Link></td>
                <td><Badge>{b.data_source === "demo" ? "Demo" : "Client"}</Badge></td>
                <td><Badge tone={b.status === "completed" ? "ok" : b.status === "failed" ? "bad" : ""}>{b.status}</Badge></td>
                <td className="num">{b.counts.total}</td><td className="num">{b.counts.created ?? b.counts.new}</td>
                <td className="num">{b.counts.updated ?? b.counts.updates}</td><td className="num">{b.counts.invalid}</td>
                <td className="small muted">{when(b.created_at)}</td>
              </tr>))}</tbody>
          </table></div>
        )}
      </section>
    </div>
  );
}

export default function ImportsPage() {
  return <Shell title="Import data"><Imports /></Shell>;
}
