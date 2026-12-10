"use client";

import Link from "next/link";
import { useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Empty, ErrorBox, Loading, VisitStatus, useLoad } from "@/components/ui";
import { api, qs } from "@/lib/api";
import type { Visit } from "@/lib/dash";

function Visits() {
  const me = useMe();
  const [status, setStatus] = useState("");
  const v = useLoad<Visit[]>(`/api/visits${qs({ status, days: 28 })}`);
  const [err, setErr] = useState<string | null>(null);
  async function set(id: string, s: string) {
    setErr(null);
    try { await api(`/api/visits/${id}`, { method: "PATCH", json: { status: s } }); v.reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  const days = new Map<string, Visit[]>();
  (v.data || []).forEach((x) => {
    const d = x.scheduled_at
      ? new Date(x.scheduled_at).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })
      : "Discussed on a call, no time booked yet";
    days.set(d, [...(days.get(d) || []), x]);
  });
  const write = can(me, "visits.write");
  return (
    <div className="stack">
      <div className="row">
        {[["", "All"], ["offered", "Offered"], ["accepted", "Accepted"], ["requested", "Awaiting confirmation"], ["confirmed", "Scheduled"], ["rescheduled", "Rescheduled"], ["completed", "Completed"], ["no_show", "No-show"], ["cancelled", "Cancelled"]].map(([k, t]) => (
          <button key={k} className={`btn small ${status === k ? "primary" : ""}`} onClick={() => setStatus(k)}>{t}</button>
        ))}
      </div>
      <p className="small muted">The AI records a visit as offered, accepted, then requested once a time is chosen. Only a signed-in team member schedules (confirms) it.</p>
      {err && <ErrorBox error={err} />}
      {v.error ? <ErrorBox error={v.error} retry={v.reload} /> : !v.data ? <Loading /> : v.data.length === 0 ? <Empty>No visits in this period.</Empty> : (
        [...days.entries()].map(([d, list]) => (
          <section key={d} className="stack-s">
            <h3>{d}</h3>
            <div className="table-wrap"><table><tbody>{list.map((x) => (
              <tr key={x.id}>
                <td className="num" style={{ width: 110 }}>{x.scheduled_at ? new Date(x.scheduled_at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : "—"}</td>
                <td><Link href={`/app/lead/?id=${x.lead_id}`} style={{ fontWeight: 600 }}>{x.lead}</Link></td>
                <td className="wrap small"><Link href={`/app/property/?id=${x.property_id}`}>{x.property}</Link><div className="tiny muted">{x.scheduled_at ? `${x.when} local time, ${x.city}` : x.when}</div></td>
                <td className="small">{x.agent || "—"}</td>
                <td><VisitStatus s={x.status} /></td>
                <td style={{ textAlign: "right" }}>
                  {write && ["requested", "rescheduled"].includes(x.status) && <><button className="btn small primary" onClick={() => set(x.id, "confirmed")}>Confirm</button> <button className="btn small" onClick={() => set(x.id, "cancelled")}>Cancel</button></>}
                  {write && x.status === "confirmed" && <><button className="btn small" onClick={() => set(x.id, "completed")}>Completed</button> <button className="btn small" onClick={() => set(x.id, "no_show")}>No-show</button></>}
                </td>
              </tr>))}</tbody></table></div>
          </section>
        ))
      )}
    </div>
  );
}

export default function VisitsPage() {
  return <Shell title="Site visits"><Visits /></Shell>;
}
