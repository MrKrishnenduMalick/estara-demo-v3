"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, ErrorBox, Loading, Temp, VisitStatus, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { Member, Requirement, Task, Transfer, Visit } from "@/lib/dash";
import type { Card, LeadRow, Rec } from "@/lib/types";
import { ago, duration, label, when } from "@/lib/format";

type Lead = LeadRow & {
  notes: string | null;
  score_factors: { factor: string; points: number; max: number; reason: string }[];
  profile: Record<string, string | boolean | null>;
  timeline: { kind: string; category: string | null; detail: string; actor: string; at: string }[];
  properties: (Card & { relations: string[]; reasons: string[] })[];
  calls: { id: string; channel: string; status: string; started_at: string; duration: number | null; summary: string | null }[];
  visits: Visit[];
  tasks: Task[];
  statuses: { value: string; label: string }[];
  memory: { active: Requirement[]; history: Requirement[]; identity_method: string | null;
    identity_verified_at: string | null; merged_records: number };
  transfers: Transfer[];
};

const PRIORITY_TONE: Record<string, string> = { mandatory: "bad", strong: "brass", flexible: "", exploratory: "" };

function Memory({ m }: { m: Lead["memory"] }) {
  const [all, setAll] = useState(false);
  const order = ["mandatory", "strong", "flexible", "exploratory"];
  const active = [...m.active].sort((a, b) => order.indexOf(a.priority) - order.indexOf(b.priority));
  return (
    <section className="card stack-s">
      <div className="between"><h3>Buyer memory</h3>
        <span className="tiny muted">{m.identity_method ? `Recognised by ${m.identity_method.replace("+", " and ").replace("_", " ")}` : "Known from this record only"}{m.merged_records ? `, ${m.merged_records} call record(s) merged` : ""}</span></div>
      {active.length ? active.map((r) => (
        <div key={r.id} className="between small" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 6 }}>
          <span>{r.label}{r.note ? <span className="tiny muted"> ({r.note})</span> : null}</span>
          <span className="row" style={{ gap: 6, flex: "none" }}>
            {r.source === "inferred" && <Badge tone="warm">inferred</Badge>}
            <Badge tone={PRIORITY_TONE[r.priority]}>{r.priority}</Badge>
          </span>
        </div>
      )) : <p className="small muted">No requirements recorded yet.</p>}
      {m.history.length > 0 && (
        <>
          <button className="btn small ghost" onClick={() => setAll(!all)}>{all ? "Hide" : "Show"} earlier values ({m.history.length})</button>
          {all && m.history.map((r) => (
            <div key={r.id} className="tiny muted">{r.label}, {r.priority}, {r.status} {when(r.superseded_at)}</div>
          ))}
        </>
      )}
    </section>
  );
}

function Handoffs({ list }: { list: Transfer[] }) {
  if (!list.length) return null;
  return (
    <section className="card stack-s">
      <h3>Handoffs to the team</h3>
      {list.map((t) => (
        <div key={t.id} className="stack-s" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
          <div className="between small"><span style={{ fontWeight: 600 }}>{t.reason}</span>
            <Badge tone={t.status === "transferred" ? "ok" : t.status === "failed" ? "bad" : "brass"}>{t.status}</Badge></div>
          <div className="tiny muted">{when(t.at)}{t.destination ? `, ${t.destination}` : ""}{t.detail ? `. ${t.detail}` : ""}</div>
          {typeof t.context?.property === "string" && <div className="tiny">Property: {t.context.property as string}</div>}
          {Array.isArray(t.context?.objections) && (t.context.objections as string[]).length > 0 &&
            <div className="tiny">Concerns: {(t.context.objections as string[]).join("; ")}</div>}
          {Array.isArray(t.context?.unresolved_questions) && (t.context.unresolved_questions as string[]).length > 0 &&
            <div className="tiny">Unanswered: {(t.context.unresolved_questions as string[]).join("; ")}</div>}
        </div>
      ))}
    </section>
  );
}

function BookVisit({ lead, done }: { lead: Lead; done: () => void }) {
  const [pid, setPid] = useState(lead.properties[0]?.id || "");
  const slots = useLoad<{ slot_id: string; time: string; left: number }[]>(pid ? `/api/visits/slots/${pid}` : null);
  const [err, setErr] = useState<string | null>(null);
  async function book(slot: string) {
    setErr(null);
    try { await api("/api/visits", { method: "POST", json: { lead_id: lead.id, property_id: pid, slot_id: slot } }); done(); }
    catch (e) { setErr((e as Error).message); }
  }
  if (!lead.properties.length) return <p className="small muted">Recommend or link a property first.</p>;
  return (
    <div className="stack-s">
      <div className="field"><label htmlFor="vp">Property</label>
        <select id="vp" value={pid} onChange={(e) => setPid(e.target.value)}>
          {lead.properties.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select></div>
      {slots.error && <p className="small muted">{slots.error}</p>}
      <div className="row">{slots.data?.slice(0, 8).map((s) => (
        <button key={s.slot_id} className="btn small" onClick={() => book(s.slot_id)}>{s.time}</button>
      ))}</div>
      {err && <p className="notice bad small">{err}</p>}
    </div>
  );
}

function LeadView() {
  const id = useSearchParams().get("id");
  const me = useMe();
  const lead = useLoad<Lead>(id ? `/api/leads/${id}` : null);
  const team = useLoad<Member[]>("/api/team");
  const [note, setNote] = useState("");
  const [recs, setRecs] = useState<Rec[] | null>(null);
  const [relaxed, setRelaxed] = useState<string[]>([]);
  const [booking, setBooking] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const write = can(me, "leads.write");

  async function patch(body: Record<string, unknown>) {
    setErr(null);
    try { await api(`/api/leads/${id}`, { method: "PATCH", json: body }); lead.reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function addNote() {
    if (!note.trim()) return;
    try { await api(`/api/leads/${id}/notes`, { method: "POST", json: { text: note.trim() } }); setNote(""); lead.reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function recommend() {
    try {
      const r = await api<{ results: Rec[]; relaxed: string[] }>("/api/properties/recommend", { method: "POST", json: { lead_id: id } });
      setRecs(r.results); setRelaxed(r.relaxed || []);
    } catch (e) { setErr((e as Error).message); }
  }
  async function visitStatus(v: string, status: string) {
    try { await api(`/api/visits/${v}`, { method: "PATCH", json: { status } }); lead.reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function taskDone(t: string) {
    try { await api(`/api/tasks/${t}`, { method: "PATCH", json: { status: "done" } }); lead.reload(); }
    catch (e) { setErr((e as Error).message); }
  }

  if (!id) return <ErrorBox error="No lead was chosen." />;
  if (lead.error) return <ErrorBox error={lead.error} retry={lead.reload} />;
  if (!lead.data) return <Loading rows={8} />;
  const l = lead.data;
  const profile = Object.entries(l.profile).filter(([k, v]) => v && !["name", "has_phone", "temperature", "status"].includes(k));
  return (
    <div className="stack">
      <div className="between">
        <div className="stack-s">
          <div className="row"><h2 style={{ fontSize: 24 }}>{l.name}</h2><Temp t={l.temperature} /><span className="num muted">score {l.score}</span>
            {l.data_source === "demo" && <Badge>Demo lead</Badge>}</div>
          <p className="small muted">{[l.phone, l.email].filter(Boolean).join(", ") || "No contact details yet"}. Source: {label(l.source)}. Created {ago(l.created_at)}.</p>
        </div>
        <div className="row">
          <Link className="btn" href={`/app/compare/?lead=${l.id}&ids=${l.properties.slice(0, 3).map((p) => p.id).join(",")}`}>Compare its properties</Link>
          <button className="btn" onClick={recommend}>Recommend properties</button>
          {can(me, "visits.write") && <button className="btn primary" onClick={() => setBooking(!booking)}>Book a visit</button>}
        </div>
      </div>
      {err && <ErrorBox error={err} />}
      {booking && <section className="card"><h3 style={{ marginBottom: 8 }}>Book a site visit</h3><BookVisit lead={l} done={() => { setBooking(false); lead.reload(); }} /></section>}
      {recs && (
        <section className="card stack-s">
          <h3>Recommended now</h3>
          {relaxed.length > 0 && <p className="notice small">No exact match: these widen the {relaxed.join(" and ")}.</p>}
          {recs.length === 0 && <p className="small muted">No available property fits these needs.</p>}
          <div className="grid g3">{recs.map((r) => (
            <div key={r.property_id} className="card tight stack-s">
              <Badge tone="warm">{r.label}</Badge>
              <Link href={`/app/property/?id=${(r as Rec & { id: string }).id}`} style={{ fontWeight: 650 }}>{r.name}</Link>
              <div className="small">{r.where}, {r.price}</div>
              <div className="tiny">Fits: {r.why_it_fits.join(", ")}</div>
              <div className="tiny muted">To know: {r.limitation}</div>
            </div>
          ))}</div>
        </section>
      )}

      <div className="grid g3" style={{ alignItems: "start" }}>
        <div className="stack" style={{ gridColumn: "span 2" }}>
          <section className="card">
            <h3 style={{ marginBottom: 10 }}>What they want</h3>
            {profile.length ? <dl className="kv">{profile.map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt>{label(k)}</dt><dd>{String(v)}</dd></div>)}</dl>
              : <p className="small muted">Nothing captured yet.</p>}
          </section>
          <section className="card">
            <h3 style={{ marginBottom: 10 }}>Properties</h3>
            {l.properties.length ? (
              <div className="table-wrap"><table><tbody>{l.properties.map((p) => (
                <tr key={p.id}>
                  <td className="wrap"><Link href={`/app/property/?id=${p.id}`}>{p.name}</Link><div className="tiny muted">{p.reasons?.[0]}</div></td>
                  <td className="num">{p.price_text}</td>
                  <td>{p.relations.map((r) => <Badge key={r}>{r}</Badge>)}</td>
                </tr>))}</tbody></table></div>
            ) : <p className="small muted">No properties discussed yet.</p>}
          </section>
          <section className="card">
            <h3 style={{ marginBottom: 10 }}>Calls</h3>
            {l.calls.length ? l.calls.map((c) => (
              <div key={c.id} className="stack-s" style={{ borderBottom: "1px solid var(--line)", padding: "8px 0" }}>
                <div className="between"><Link href={`/app/call/?id=${c.id}`}>{when(c.started_at)}, {label(c.channel)} call</Link><span className="small muted num">{duration(c.duration)}</span></div>
                {c.summary && <p className="small" style={{ color: "var(--ink-2)" }}>{c.summary}</p>}
              </div>
            )) : <p className="small muted">No calls.</p>}
          </section>
          <section className="card">
            <h3 style={{ marginBottom: 10 }}>History</h3>
            <ul className="timeline">{l.timeline.map((e, i) => (
              <li key={i} className={e.category || e.kind}>
                <div className="small">{e.detail}</div>
                <div className="tiny muted">{label(e.kind)}{e.category ? `, ${label(e.category)}` : ""}, {e.actor.replace(/^staff:/, "")}, {when(e.at)}</div>
              </li>))}</ul>
          </section>
        </div>

        <aside className="stack">
          <section className="card stack-s">
            <h3>Stage and owner</h3>
            <div className="field"><label htmlFor="st">Stage</label>
              <select id="st" disabled={!write} value={l.status} onChange={(e) => patch({ status: e.target.value })}>
                {l.statuses.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
              </select></div>
            <div className="field"><label htmlFor="ag">Agent</label>
              <select id="ag" disabled={!write} value={l.agent_id || ""} onChange={(e) => patch({ assigned_to: e.target.value })}>
                <option value="" disabled>Unassigned</option>
                {team.data?.filter((m) => m.active && m.role !== "admin").map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </select></div>
            <div className="field"><label htmlFor="na">Next action</label>
              <input id="na" disabled={!write} defaultValue={l.next_action || ""} key={l.next_action || ""} onBlur={(e) => e.target.value !== (l.next_action || "") && patch({ next_action: e.target.value })} /></div>
          </section>
          <Memory m={l.memory} />
          <Handoffs list={l.transfers} />
          <section className="card stack-s">
            <h3>Why this score</h3>
            {l.score_factors.map((f) => (
              <div key={f.factor} className="stack-s" style={{ marginTop: 6 }}>
                <div className="between small"><span>{f.factor}</span><span className="num muted">{f.points}/{f.max}</span></div>
                <div className="bar"><span style={{ width: `${(f.points / Math.max(1, f.max)) * 100}%` }} /></div>
                <div className="tiny muted">{f.reason}</div>
              </div>
            ))}
          </section>
          <section className="card stack-s">
            <h3>Site visits</h3>
            {l.visits.length ? l.visits.map((v) => (
              <div key={v.id} className="stack-s" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
                <div className="between"><span className="small" style={{ fontWeight: 600 }}>{v.when}</span><VisitStatus s={v.status} /></div>
                <div className="tiny muted">{v.property}</div>
                {can(me, "visits.write") && ["requested", "rescheduled"].includes(v.status) && (
                  <div className="row"><button className="btn small primary" onClick={() => visitStatus(v.id, "confirmed")}>Confirm</button>
                    <button className="btn small" onClick={() => visitStatus(v.id, "cancelled")}>Cancel</button></div>
                )}
                {can(me, "visits.write") && v.status === "confirmed" && (
                  <div className="row"><button className="btn small" onClick={() => visitStatus(v.id, "completed")}>Mark completed</button>
                    <button className="btn small" onClick={() => visitStatus(v.id, "no_show")}>No-show</button></div>
                )}
              </div>
            )) : <p className="small muted">None yet.</p>}
          </section>
          <section className="card stack-s">
            <h3>Follow-ups</h3>
            {l.tasks.length ? l.tasks.map((t) => (
              <div key={t.id} className="between small">
                <span>{label(t.kind)}{t.preferred_time ? `, ${t.preferred_time}` : ""} <span className="muted">({t.status})</span></span>
                {write && t.status === "open" && <button className="btn small" onClick={() => taskDone(t.id)}>Done</button>}
              </div>
            )) : <p className="small muted">None.</p>}
          </section>
          {write && (
            <section className="card stack-s">
              <h3>Add a note</h3>
              <textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} aria-label="Note" />
              <button className="btn" onClick={addNote} disabled={!note.trim()}>Save note</button>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}

export default function LeadPage() {
  return <Shell title="Lead"><Suspense><LeadView /></Suspense></Shell>;
}
