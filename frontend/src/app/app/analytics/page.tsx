"use client";

import { useState } from "react";
import Shell from "@/components/Shell";
import { ErrorBox, Loading, Stat, useLoad } from "@/components/ui";
import type { Analytics } from "@/lib/dash";
import { duration, label } from "@/lib/format";

function Bars({ rows, tone }: { rows: [string, number][]; tone?: string }) {
  const max = Math.max(1, ...rows.map(([, v]) => v));
  return (
    <div className="stack-s">
      {rows.map(([k, v]) => (
        <div key={k}>
          <div className="between small"><span>{k}</span><span className="num">{v}</span></div>
          <div className="bar" role="img" aria-label={`${k}: ${v}`}><span style={{ width: `${(v / max) * 100}%`, background: tone }} /></div>
        </div>
      ))}
    </div>
  );
}

function Columns({ rows }: { rows: { day: string; value: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  const fmt = (d?: string) => (d ? new Date(d).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "");
  return (
    <div>
    <div role="img" aria-label={`Daily counts: ${rows.map((r) => `${r.day} ${r.value}`).join(", ")}`}
      style={{ display: "flex", alignItems: "flex-end", gap: 3, height: 140, borderBottom: "1px solid var(--line-2)" }}>
      {rows.map((r) => (
        <div key={r.day} title={`${r.day}: ${r.value}`} style={{ flex: 1, height: `${(r.value / max) * 100}%`, minHeight: r.value ? 2 : 0,
          background: "var(--verdigris)", borderRadius: "3px 3px 0 0" }} />
      ))}
    </div>
    <div className="between tiny muted" style={{ marginTop: 4 }}><span>{fmt(rows[0]?.day)}</span><span>peak {max}</span><span>{fmt(rows[rows.length - 1]?.day)}</span></div>
    </div>
  );
}

export default function AnalyticsPage() {
  const [days, setDays] = useState(30);
  const a = useLoad<Analytics>(`/api/analytics?days=${days}`);
  const k = a.data?.kpis;
  return (
    <Shell title="Analytics" actions={
      <div className="row">{[7, 30, 90].map((d) => <button key={d} className={`btn small ${days === d ? "primary" : ""}`} onClick={() => setDays(d)}>{d} days</button>)}</div>
    }>
      {a.error ? <ErrorBox error={a.error} retry={a.reload} /> : !a.data || !k ? <Loading rows={8} /> : (
        <div className="stack">
          <div className="grid g4">
            <Stat value={k.total_leads} label="Leads" />
            <Stat value={k.calls} label="Calls" hint={`Average ${duration(k.avg_call_seconds)}`} />
            <Stat value={k.visits_booked} label="Site visits booked" />
            <Stat value={`${k.conversion_rate}%`} label="Converted" hint={`${k.converted} leads`} />
          </div>
          <div className="grid g2" style={{ alignItems: "start" }}>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Funnel</h3>
              <Bars rows={a.data.funnel.map((f) => [f.stage, f.count])} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Objections heard</h3>
              <Bars rows={Object.entries(a.data.objections).map(([x, v]) => [label(x), v])} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Calls per day</h3>
              <Columns rows={a.data.calls_per_day.map((r) => ({ day: r.day, value: r.calls }))} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>New leads per day</h3>
              <Columns rows={a.data.leads_per_day.map((r) => ({ day: r.day, value: r.leads }))} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Lead temperature</h3>
              <Bars rows={(["hot", "warm", "cold"] as const).map((t) => [t.toUpperCase(), a.data!.by_temperature[t] || 0])} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Where leads came from</h3>
              <Bars rows={Object.entries(a.data.by_source).map(([x, v]) => [label(x), v])} /></section>
          </div>
        </div>
      )}
    </Shell>
  );
}
