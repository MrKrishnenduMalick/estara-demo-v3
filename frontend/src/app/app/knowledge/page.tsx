"use client";

import { Fragment, useState, type FormEvent } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, Empty, ErrorBox, Loading, useLoad } from "@/components/ui";
import { api, qs, upload } from "@/lib/api";
import { day, label, when } from "@/lib/format";

type Doc = {
  id: string; title: string; doc_type: string; category: string | null; source: string; file_name: string | null;
  version: number; status: string; property_code: string | null; city: string | null; locality: string | null;
  review_by: string | null; verified_at: string | null; verification_note: string | null; archived: boolean;
  chunks: number; indexed_at: string | null; updated_at: string; created_at: string; warnings: string[];
};
type Detail = Doc & {
  chunks_preview: { ordinal: number; section: string | null; page: number | null; text: string }[];
  verifications: { version: number; status: string; note: string | null; actor: string; at: string }[];
};
type ListOut = { items: Doc[]; counts: Record<string, number> };
type Passage = { text: string; document: string; doc_type: string; version: number; section: string | null; page: number | null;
  verification: string; verified_at: string | null; relevance: number; coverage: number; freshness_warnings: string[] };
type SearchOut = { status: string; reason?: string; passages?: Passage[]; dynamic_topics: string[];
  authoritative_property_facts?: Record<string, string | null> };

const STATUS_TONE: Record<string, string> = { verified: "ok", pending: "brass", rejected: "bad", outdated: "bad" };
const TYPES = ["brochure", "faq", "policy", "legal", "payment_plan", "project_update", "location_report", "company", "other"];

function UploadForm({ done }: { done: () => void }) {
  const [f, setF] = useState({ title: "", doc_type: "policy", category: "", property_code: "", city: "", review_by: "", text: "" });
  const [file, setFile] = useState<File | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setMsg(null);
    const form = new FormData();
    Object.entries(f).forEach(([k, v]) => { if (v.trim() && (k !== "text" || !file)) form.append(k, v.trim()); });
    if (file) form.append("file", file);
    try {
      const d = await upload<Doc>("/api/knowledge", form);
      setMsg(`Uploaded "${d.title}" (${d.chunks} passages). It is pending until someone verifies it.`);
      setF({ ...f, title: "", text: "" }); setFile(null); done();
    } catch (err) { setMsg((err as Error).message); }
    setBusy(false);
  }
  return (
    <form className="card stack-s" onSubmit={submit}>
      <h2>Add a document</h2>
      <p className="small muted">PDF (with text), .txt, .md or .csv, or paste the text. Uploads are not used by the voice agent until they are verified.</p>
      <div className="grid g2">
        <div className="field"><label htmlFor="kt">Title</label><input id="kt" required maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></div>
        <div className="field"><label htmlFor="ky">Type</label>
          <select id="ky" value={f.doc_type} onChange={(e) => setF({ ...f, doc_type: e.target.value })}>{TYPES.map((t) => <option key={t} value={t}>{label(t)}</option>)}</select></div>
        <div className="field"><label htmlFor="kp">About one property (code, optional)</label><input id="kp" value={f.property_code} placeholder="EST-IN-KOL-0033" onChange={(e) => setF({ ...f, property_code: e.target.value })} /></div>
        <div className="field"><label htmlFor="kc">City (optional)</label><input id="kc" value={f.city} onChange={(e) => setF({ ...f, city: e.target.value })} /></div>
        <div className="field"><label htmlFor="kg">Category (optional)</label><input id="kg" maxLength={48} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} /></div>
        <div className="field"><label htmlFor="kr">Review by (optional)</label><input id="kr" type="date" value={f.review_by} onChange={(e) => setF({ ...f, review_by: e.target.value })} /></div>
      </div>
      <div className="field"><label htmlFor="kf">File</label><input id="kf" type="file" accept=".pdf,.txt,.md,.csv" onChange={(e) => setFile(e.target.files?.[0] || null)} /></div>
      {!file && <div className="field"><label htmlFor="kx">Or paste the text</label><textarea id="kx" value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} style={{ minHeight: 140 }} placeholder={"# Booking process\nUse headings: each section is cited by name."} /></div>}
      <div className="row"><button className="btn primary" disabled={busy || !f.title.trim() || (!file && !f.text.trim())}>{busy ? "Uploading…" : "Upload"}</button></div>
      {msg && <p className="notice small">{msg}</p>}
    </form>
  );
}

function DocPanel({ id, close, changed }: { id: string; close: () => void; changed: () => void }) {
  const me = useMe();
  const d = useLoad<Detail>(`/api/knowledge/${id}`);
  const [note, setNote] = useState("");
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  async function act(path: string, init: RequestInit & { json?: unknown }, ok: string) {
    setMsg(null);
    try { await api(path, init); setMsg(ok); d.reload(); changed(); } catch (e) { setMsg((e as Error).message); }
  }
  async function newVersion() {
    const form = new FormData(); form.append("text", text);
    try { const r = await api<Doc & { changed: boolean }>(`/api/knowledge/${id}/content`, { method: "PUT", body: form });
      setMsg(r.changed ? `Version ${r.version} saved. It needs verifying again.` : "No change in the text."); setText(""); d.reload(); changed();
    } catch (e) { setMsg((e as Error).message); }
  }
  if (d.error) return <ErrorBox error={d.error} retry={d.reload} />;
  if (!d.data) return <Loading />;
  const x = d.data;
  const manage = can(me, "knowledge.manage"), verify = can(me, "knowledge.verify");
  return (
    <section className="card stack-s">
      <div className="between"><h2>{x.title}</h2><button className="btn small ghost" onClick={close}>Close</button></div>
      <div className="row"><Badge tone={STATUS_TONE[x.status]}>{x.status}</Badge><span className="small muted">Version {x.version}, {label(x.doc_type)}, {x.chunks} passages{x.archived ? ", archived" : ""}</span></div>
      {x.warnings.length > 0 && <p className="notice bad small">May be out of date: {x.warnings.join("; ")}</p>}
      <div className="kv small">
        <span className="muted">Source</span><span>{x.source}{x.file_name ? ` (${x.file_name})` : ""}</span>
        <span className="muted">Applies to</span><span>{[x.property_code, x.locality, x.city].filter(Boolean).join(", ") || "Company-wide"}</span>
        <span className="muted">Verified</span><span>{x.verified_at ? when(x.verified_at) : "Not verified"}{x.verification_note ? `: ${x.verification_note}` : ""}</span>
        <span className="muted">Review by</span><span>{x.review_by ? day(x.review_by) : "—"}</span>
      </div>
      {verify && !x.archived && (
        <div className="stack-s">
          <div className="field"><label htmlFor="vn">Review note</label><input id="vn" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. checked against the signed policy" /></div>
          <div className="row">
            <button className="btn primary small" disabled={x.status === "verified"} onClick={() => act(`/api/knowledge/${id}/verify`, { method: "POST", json: { status: "verified", note } }, "Verified: the voice agent can now use it.")}>Verify</button>
            <button className="btn small" onClick={() => act(`/api/knowledge/${id}/verify`, { method: "POST", json: { status: "outdated", note } }, "Marked outdated: no longer used.")}>Mark outdated</button>
            <button className="btn small danger" onClick={() => act(`/api/knowledge/${id}/verify`, { method: "POST", json: { status: "rejected", note } }, "Rejected: not used.")}>Reject</button>
          </div>
        </div>
      )}
      {manage && (
        <div className="row">
          <button className="btn small" onClick={() => act(`/api/knowledge/${id}/reindex`, { method: "POST" }, "Re-indexed.")}>Re-index</button>
          {x.archived ? <button className="btn small" onClick={() => act(`/api/knowledge/${id}/restore`, { method: "POST" }, "Restored.")}>Restore</button>
            : <button className="btn small" onClick={() => act(`/api/knowledge/${id}/archive`, { method: "POST" }, "Archived: kept, but never used.")}>Archive</button>}
        </div>
      )}
      {msg && <p className="notice small">{msg}</p>}
      {manage && (
        <details><summary className="small">Upload a new version (as text)</summary>
          <textarea value={text} onChange={(e) => setText(e.target.value)} style={{ minHeight: 120, marginTop: 8 }} aria-label="New version text" />
          <button className="btn small" disabled={!text.trim()} onClick={newVersion}>Save new version</button>
        </details>
      )}
      <h3>Verification history</h3>
      {x.verifications.length ? x.verifications.map((v, i) => <div key={i} className="tiny">v{v.version}: <strong>{v.status}</strong> by {v.actor}, {when(v.at)}{v.note ? `: ${v.note}` : ""}</div>) : <p className="tiny muted">None yet.</p>}
      <h3>Passages</h3>
      <div className="stack-s" style={{ maxHeight: 360, overflow: "auto" }}>
        {x.chunks_preview.map((c) => (
          <div key={c.ordinal} className="small" style={{ borderTop: "1px solid var(--line)", paddingTop: 6 }}>
            <div className="tiny muted">#{c.ordinal + 1}{c.section ? `, ${c.section}` : ""}{c.page ? `, page ${c.page}` : ""}</div>{c.text}
          </div>
        ))}
      </div>
    </section>
  );
}

function SearchBox() {
  const [q, setQ] = useState("");
  const [code, setCode] = useState("");
  const [preview, setPreview] = useState(false);
  const [out, setOut] = useState<SearchOut | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function run(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { setOut(await api<SearchOut>("/api/knowledge/search", { method: "POST", json: { question: q, property_code: code || null, include_unverified: preview } })); }
    catch (x) { setErr((x as Error).message); }
  }
  return (
    <section className="card stack-s">
      <h2>Test a question</h2>
      <p className="small muted">See exactly what the voice agent would find. It only ever uses verified documents; if nothing covers the question, it says it will check with the team.</p>
      <form className="row" onSubmit={run}>
        <div className="field" style={{ flex: 2, minWidth: 220 }}><label htmlFor="sq">Question</label><input id="sq" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <div className="field" style={{ flex: 1, minWidth: 140 }}><label htmlFor="sc">Property code (optional)</label><input id="sc" value={code} onChange={(e) => setCode(e.target.value)} /></div>
        <label className="row small"><input type="checkbox" checked={preview} onChange={(e) => setPreview(e.target.checked)} />Include pending (preview only)</label>
        <button className="btn primary" disabled={q.trim().length < 2}>Search</button>
      </form>
      {err && <ErrorBox error={err} />}
      {out && (
        <div className="stack-s">
          <div className="row"><Badge tone={out.status === "verified" ? "ok" : out.status === "preview" ? "brass" : "bad"}>{out.status.replace("_", " ")}</Badge>
            {out.reason && <span className="small muted">{out.reason}</span>}
            {out.dynamic_topics.length > 0 && <span className="small">Asks about {out.dynamic_topics.join(", ")}: answered from the property database, not documents.</span>}</div>
          {out.authoritative_property_facts && <div className="kv small">{Object.entries(out.authoritative_property_facts).map(([k, v]) => <Fragment key={k}><span className="muted">{label(k)}</span><span>{v || "—"}</span></Fragment>)}</div>}
          {(out.passages || []).map((p, i) => (
            <div key={i} className="notice small">
              <div className="tiny muted">{p.document} v{p.version}{p.section ? `, ${p.section}` : ""}{p.page ? `, page ${p.page}` : ""} · {p.verification} · covers {Math.round(p.coverage * 100)}% of the question</div>
              {p.text}
              {p.freshness_warnings.length > 0 && <div className="tiny" style={{ color: "var(--bad)" }}>{p.freshness_warnings.join("; ")}</div>}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Knowledge() {
  const me = useMe();
  const [status, setStatus] = useState("");
  const [archived, setArchived] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const list = useLoad<ListOut>(`/api/knowledge${qs({ status, archived })}`);
  const review = useLoad<(Doc & { reasons: string[] })[]>("/api/knowledge/review");
  const reload = () => { list.reload(); review.reload(); };
  const c = list.data?.counts || {};
  return (
    <div className="stack">
      <div className="row">
        {[["", "All"], ["verified", `Verified (${c.verified || 0})`], ["pending", `Pending (${c.pending || 0})`], ["outdated", `Outdated (${c.outdated || 0})`], ["rejected", `Rejected (${c.rejected || 0})`]].map(([k, t]) => (
          <button key={k} className={`btn small ${status === k && !archived ? "primary" : ""}`} onClick={() => { setStatus(k); setArchived(false); }}>{t}</button>
        ))}
        <button className={`btn small ${archived ? "primary" : ""}`} onClick={() => setArchived(!archived)}>Archived</button>
      </div>
      {review.data && review.data.length > 0 && (
        <section className="card stack-s">
          <h2>Needs review ({review.data.length})</h2>
          {review.data.slice(0, 8).map((d) => (
            <div key={d.id} className="between small"><button className="btn ghost small" onClick={() => setOpen(d.id)}>{d.title}</button><span className="muted">{d.reasons.join("; ")}</span></div>
          ))}
        </section>
      )}
      <div className="grid g2" style={{ alignItems: "start" }}>
        <div className="stack">
          {list.error ? <ErrorBox error={list.error} retry={list.reload} /> : !list.data ? <Loading /> : list.data.items.length === 0 ? <Empty>No documents here yet.</Empty> : (
            <div className="table-wrap"><table>
              <thead><tr><th>Document</th><th>Status</th><th>Updated</th></tr></thead>
              <tbody>{list.data.items.map((d) => (
                <tr key={d.id} onClick={() => setOpen(d.id)} style={{ cursor: "pointer" }}>
                  <td><strong>{d.title}</strong><div className="tiny muted">{label(d.doc_type)}, v{d.version}, {d.chunks} passages{d.property_code ? `, ${d.property_code}` : ""}</div></td>
                  <td><Badge tone={STATUS_TONE[d.status]}>{d.status}</Badge>{d.warnings.length > 0 && <div className="tiny" style={{ color: "var(--bad)" }}>review due</div>}</td>
                  <td className="small">{when(d.updated_at)}</td>
                </tr>))}</tbody>
            </table></div>
          )}
          <SearchBox />
        </div>
        <div className="stack">
          {open && <DocPanel key={open} id={open} close={() => setOpen(null)} changed={reload} />}
          {can(me, "knowledge.manage") && <UploadForm done={reload} />}
        </div>
      </div>
    </div>
  );
}

export default function KnowledgePage() {
  return <Shell title="Knowledge"><Knowledge /></Shell>;
}
