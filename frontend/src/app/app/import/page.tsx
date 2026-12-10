"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Shell from "@/components/Shell";
import { Badge, ErrorBox, Loading, Pager, Stat, useLoad } from "@/components/ui";
import { API, api, getToken, qs } from "@/lib/api";

type Row = { file: string; row: number; property_id: string | null; action: string; status: string; errors: string[];
  changes: string[] | null; name: string | null; city: string | null; price: number | null; currency: string | null };
type Batch = { id: string; filenames: string[]; status: string; data_source: string; counts: Record<string, number>;
  progress: number; rows_total: number; rows: Row[]; error?: string | null };

const ACTION_TONE: Record<string, string> = { create: "ok", update: "warm", unchanged: "", invalid: "bad", duplicate: "brass" };

function ImportView() {
  const id = useSearchParams().get("id");
  const [action, setAction] = useState("");
  const [page, setPage] = useState(1);
  const b = useLoad<Batch>(id ? `/api/imports/${id}${qs({ action, page })}` : null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (b.data?.status !== "importing") return;
    const t = setTimeout(b.reload, 1500);
    return () => clearTimeout(t);
  }, [b.data, b.reload]);

  async function act(what: "commit" | "cancel") {
    setErr(null);
    try { await api(`/api/imports/${id}/${what}`, { method: "POST" }); b.reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function errorsCsv() {
    const r = await fetch(`${API}/api/imports/${id}/errors.csv`, { headers: { Authorization: `Bearer ${getToken()}` } });
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a"); a.href = url; a.download = `import-errors-${id}.csv`; a.click();
    URL.revokeObjectURL(url);
  }

  if (!id) return <ErrorBox error="No import was chosen." />;
  if (b.error) return <ErrorBox error={b.error} retry={b.reload} />;
  if (!b.data) return <Loading rows={6} />;
  const d = b.data, c = d.counts;
  const pending = (c.new || 0) + (c.updates || 0);
  return (
    <div className="stack">
      <div className="between">
        <div className="stack-s">
          <div className="row"><Badge tone={d.status === "completed" ? "ok" : d.status === "failed" ? "bad" : "brass"}>{d.status}</Badge>
            <Badge>{d.data_source === "demo" ? "Demo data" : "Client data"}</Badge></div>
          <p className="small muted">{d.filenames.join(", ")}</p>
        </div>
        <div className="row">
          {c.invalid > 0 && <button className="btn" onClick={errorsCsv}>Download errors (CSV)</button>}
          {d.status === "previewed" && <>
            <button className="btn" onClick={() => act("cancel")}>Discard</button>
            <button className="btn primary" disabled={!pending} onClick={() => act("commit")}>Import {pending} {pending === 1 ? "property" : "properties"}</button>
          </>}
        </div>
      </div>
      {err && <ErrorBox error={err} />}
      {d.status === "importing" && (
        <div className="stack-s"><div className="bar" style={{ height: 10 }}><span style={{ width: `${d.progress}%` }} /></div>
          <p className="small muted num">Importing… {d.progress}%</p></div>
      )}
      <div className="grid g4">
        <Stat value={c.total} label="Rows read" />
        <Stat value={c.new} label="New properties" />
        <Stat value={c.updates} label="Updates to existing" hint={`${c.unchanged} unchanged`} />
        <Stat value={c.invalid + c.duplicates} label="Rows skipped" hint={`${c.invalid} invalid, ${c.duplicates} duplicates`} />
      </div>
      {d.status === "completed" && <p className="notice small">Done: {c.created} created, {c.updated} updated. Priya can recommend them straight away.</p>}
      <div className="row">
        {[["", "All rows"], ["create", "New"], ["update", "Updates"], ["invalid", "Invalid"], ["duplicate", "Duplicates"], ["unchanged", "Unchanged"]].map(([k, t]) => (
          <button key={k} className={`btn small ${action === k ? "primary" : ""}`} onClick={() => { setAction(k); setPage(1); }}>{t}</button>
        ))}
      </div>
      <div className="table-wrap"><table>
        <thead><tr><th>File, row</th><th>Property</th><th>Action</th><th>Details</th></tr></thead>
        <tbody>{d.rows.map((r) => (
          <tr key={`${r.file}-${r.row}`}>
            <td className="small muted num">{r.file}, {r.row}</td>
            <td className="wrap small"><strong>{r.property_id || "—"}</strong> {r.name}{r.city ? `, ${r.city}` : ""}</td>
            <td><Badge tone={ACTION_TONE[r.action]}>{r.action}</Badge></td>
            <td className="wrap tiny">
              {r.errors?.length ? <span style={{ color: "var(--danger)" }}>{r.errors.join("; ")}</span>
                : r.changes?.length ? `Changes: ${r.changes.map((k) => k.replace(/_/g, " ")).join(", ")}` : ""}
            </td>
          </tr>))}</tbody>
      </table></div>
      <Pager page={page} total={d.rows_total} size={50} onPage={setPage} />
    </div>
  );
}

export default function ImportPage() {
  return <Shell title="Import preview"><Suspense><ImportView /></Suspense></Shell>;
}
