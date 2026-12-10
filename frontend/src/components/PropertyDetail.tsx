"use client";

import type { ReactNode } from "react";
import type { Detail } from "@/lib/types";
import { area, beds, day } from "@/lib/format";
import Elevation from "./Elevation";
import { Badge, List } from "./ui";

export default function PropertyDetail({ p, actions, staff }: { p: Detail; actions?: ReactNode; staff?: boolean }) {
  const yieldPct = p.investment?.estimated_gross_rental_yield_pct;
  const rent = p.investment?.estimated_monthly_rent;
  const facts: [string, ReactNode][] = [
    ["Type", p.type_label],
    ["Bedrooms", beds(p.bedrooms) ?? "—"],
    ["Bathrooms", p.bathrooms ?? "—"],
    ["Area", area(p.area, p.area_unit) ?? "—"],
    ["Carpet area", area(p.carpet_area, p.area_unit) ?? "—"],
    ["Floor", p.floor != null ? (p.floor === 0 ? "Ground" : `${p.floor} of ${p.total_floors ?? "?"}`) : "—"],
    ["Furnishing", p.furnishing ? p.furnishing.replace(/_/g, " ") : "—"],
    ["Parking", p.parking ?? "—"],
    ["Stage", p.status_label + (p.possession_date ? `, possession ${day(p.possession_date)}` : "")],
    ["Price per area", p.price_per_area_text ?? "—"],
    ["Developer", p.developer ?? "—"],
    ["Project", p.project ?? "—"],
  ];
  return (
    <div className="stack">
      <div className="grid g2" style={{ alignItems: "start" }}>
        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          <div style={{ background: "var(--mist)" }}>
            <Elevation code={p.code} type={p.type} floors={p.total_floors ?? p.floors} floor={p.floor} height={300}
              label={`Elevation drawing of ${p.name}${p.floor ? `, unit on floor ${p.floor} highlighted` : ""}`} />
          </div>
          <p className="tiny muted" style={{ padding: "8px 14px" }}>
            Illustration generated from the listing data. {p.floor ? "The highlighted row is this unit's floor." : ""}
          </p>
        </div>
        <div className="stack">
          <div className="stack-s">
            <div className="row">
              <Badge tone={p.availability === "available" ? "ok" : p.availability === "sold_out" ? "bad" : "brass"}>{p.availability_label}</Badge>
              <Badge>{p.listing_type === "rent" ? "For rent" : "For sale"}</Badge>
              <span className="tiny muted">{p.code}</span>
            </div>
            <h1>{p.name}</h1>
            <p className="muted">{p.address || [p.locality, p.city, p.country].filter(Boolean).join(", ")}</p>
          </div>
          <div>
            <div className="price num" style={{ fontSize: 30 }}>{p.price_text}</div>
            {p.currency !== "USD" && <div className="price-usd">{p.price_usd_text} (approximate, fixed demo rate)</div>}
          </div>
          {actions}
          <p style={{ color: "var(--ink-2)" }}>{p.description}</p>
          <p className="notice small">{p.demo_status || "Fictional demo listing"}: not a real property or offer.</p>
        </div>
      </div>

      <div className="grid g3">
        <section className="card" style={{ gridColumn: "span 2" }}>
          <h2 style={{ marginBottom: 12 }}>Facts</h2>
          <dl className="kv">{facts.map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        </section>
        <section className="card stack-s">
          <h2>As an investment</h2>
          {yieldPct != null ? (
            <>
              <div className="stat"><div className="value num">{yieldPct}%</div><div className="label">estimated gross rental yield</div></div>
              {rent != null && <p className="small">Estimated rent about {Number(rent).toLocaleString()} {p.currency} a month.</p>}
              <p className="tiny muted">{String(p.investment?.note || "An estimate from demo data, not a promise of returns.")}</p>
            </>
          ) : <p className="muted small">No investment estimate in the data.</p>}
        </section>
      </div>

      <div className="grid g3">
        <section className="card stack-s"><h3>Highlights</h3><List items={p.features} /></section>
        <section className="card stack-s"><h3>Amenities</h3><List items={p.amenities} /></section>
        <section className="card stack-s"><h3>Getting around</h3><List items={p.connectivity} /></section>
        <section className="card stack-s"><h3>Advantages</h3><List items={p.advantages} /></section>
        <section className="card stack-s"><h3>Things to know</h3><List items={p.disadvantages} /></section>
        <section className="card stack-s"><h3>Nearby</h3><List items={p.landmarks} /></section>
        {staff && <section className="card stack-s"><h3>Talking points for the team</h3><List items={p.talking_points} /></section>}
        {staff && <section className="card stack-s"><h3>Who it suits</h3><List items={p.buyer_profiles} /></section>}
        {staff && <section className="card stack-s"><h3>Unique selling points</h3><List items={p.usps} /></section>}
      </div>
    </div>
  );
}
