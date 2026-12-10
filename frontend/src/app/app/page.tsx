"use client";

import Link from "next/link";
import Shell from "@/components/Shell";
import { ErrorBox, Loading, Stat, Temp, VisitStatus, useLoad } from "@/components/ui";
import { useState } from "react";
import { api } from "@/lib/api";
import type { Analytics, Notice, Task, Visit } from "@/lib/dash";
import type { LeadRow, Page } from "@/lib/types";
import { ago, duration, label } from "@/lib/format";

export default function Overview() {
  const a = useLoad<Analytics>("/api/analytics?days=30");
  const hot = useLoad<Page<LeadRow>>("/api/leads?temperature=hot&page_size=6");
  const visits = useLoad<Visit[]>("/api/visits?days=14");
  const tasks = useLoad<Task[]>("/api/tasks");
  const notes = useLoad<Notice[]>("/api/notifications?unread=true&limit=8");
  const [hidden, setHidden] = useState<string[]>([]);
  const k = a.data?.kpis;
  const upcoming = (visits.data || []).filter((v) => ["requested", "confirmed", "rescheduled"].includes(v.status) && v.scheduled_at && new Date(v.scheduled_at) > new Date()).slice(0, 6);
  const unread = (notes.data || []).filter((n) => !hidden.includes(n.id));
  async function markRead(id: string) {
    setHidden([...hidden, id]);
    try { await api(`/api/notifications/${id}/read`, { method: "POST" }); } catch { /* shown again on reload */ }
  }
  return (
    <Shell title="Overview" actions={<Link className="btn primary" href="/talk/">Try a call</Link>}>
      <div className="stack">
        {a.error && <ErrorBox error={a.error} retry={a.reload} />}
        <div className="grid g4">
          <Stat value={k ? k.total_leads : "—"} label="Total leads" />
          <Stat value={k ? k.new_leads : "—"} label="New enquiries, 30 days" />
          <Stat value={k ? k.qualified : "—"} label="Qualified leads" />
          <Stat value={k ? k.active_buyers : "—"} label="Active buyers, 30 days" />
          <Stat value={k ? k.upcoming_visits : "—"} label="Upcoming site visits" />
          <Stat value={k ? k.visits_completed : "—"} label="Completed visits, 30 days" />
          <Stat value={k ? `${k.conversion_rate}%` : "—"} label="Converted" hint={k ? `${k.converted} buyers` : undefined} />
          <Stat value={k ? duration(k.avg_call_seconds) : "—"} label="Average call length" hint={k ? `${k.calls} calls in 30 days` : undefined} />
        </div>
        {unread.length > 0 && (
          <section className="card stack-s" aria-label="Needs attention">
            <div className="section-title"><h2>Needs attention</h2>
              <span className="small muted">{k ? `${k.handoffs} handoffs, ${k.unanswered_questions} unanswered questions in 30 days` : ""}</span></div>
            {unread.map((n) => (
              <div key={n.id} className="between" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
                <div>
                  <div className="small" style={{ fontWeight: 600 }}>{n.title}</div>
                  <div className="tiny muted">{n.body} {ago(n.at)}{n.lead_id && <>, <Link href={`/app/lead/?id=${n.lead_id}`}>open lead</Link></>}</div>
                </div>
                <button className="btn small" onClick={() => markRead(n.id)}>Done</button>
              </div>
            ))}
          </section>
        )}
        <div className="grid g2" style={{ alignItems: "start" }}>
          <section className="card">
            <div className="section-title"><h2>Hot leads</h2><Link href="/app/leads/?temperature=hot" className="small">All hot leads</Link></div>
            {hot.loading ? <Loading /> : hot.data?.items.length ? (
              <div className="stack-s">
                {[...hot.data.items].sort((x, y) => y.score - x.score).map((l) => (
                  <div key={l.id} style={{ borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
                    <div className="between">
                      <Link href={`/app/lead/?id=${l.id}`} style={{ fontWeight: 650 }}>{l.name}</Link>
                      <span className="row" style={{ gap: 8 }}><span className="small num">{l.score}</span><Temp t={l.temperature} /></span>
                    </div>
                    <div className="small muted">{[l.property_types, l.locations, l.budget].filter(Boolean).join(", ")}</div>
                    <div className="tiny muted">{l.status_label}, {l.agent || "unassigned"}</div>
                  </div>
                ))}
              </div>
            ) : <p className="muted small">No hot leads yet.</p>}
          </section>
          <section className="card">
            <div className="section-title"><h2>Coming up</h2><Link href="/app/visits/" className="small">All visits</Link></div>
            {visits.loading ? <Loading /> : upcoming.length ? (
              <div className="stack-s">
                {upcoming.map((v) => (
                  <div key={v.id} className="between" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
                    <div>
                      <div style={{ fontWeight: 600 }}>{v.when}</div>
                      <div className="small muted"><Link href={`/app/lead/?id=${v.lead_id}`}>{v.lead}</Link>, {v.property}</div>
                    </div>
                    <span style={{ flex: "none" }}><VisitStatus s={v.status} /></span>
                  </div>
                ))}
              </div>
            ) : <p className="muted small">No visits in the next two weeks.</p>}
            <h3 style={{ margin: "20px 0 8px" }}>Follow-ups due</h3>
            {(tasks.data || []).filter((t) => t.status === "open").slice(0, 5).map((t) => (
              <div key={t.id} className="between small" style={{ padding: "4px 0" }}>
                <span><Link href={`/app/lead/?id=${t.lead_id}`}>{t.lead}</Link>: {label(t.kind)}</span>
                <span className={t.overdue ? "badge bad" : "muted"}>{t.overdue ? "Overdue" : t.preferred_time || ""}</span>
              </div>
            ))}
          </section>
        </div>
        <section className="card">
          <h2 style={{ marginBottom: 12 }}>Recent activity</h2>
          {a.data ? (
            <ul className="timeline">
              {a.data.recent_activity.slice(0, 10).map((e, i) => (
                <li key={i} className={e.kind}>
                  <div className="small">{e.detail}</div>
                  <div className="tiny muted">{label(e.kind)}, {ago(e.at)}{e.lead_id && <> , <Link href={`/app/lead/?id=${e.lead_id}`}>open lead</Link></>}</div>
                </li>
              ))}
            </ul>
          ) : <Loading />}
        </section>
      </div>
    </Shell>
  );
}
