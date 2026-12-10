"use client";

import Link from "next/link";
import { SiteShell } from "@/components/Site";
import { Street } from "@/components/Elevation";
import { PropertyCard, useLoad } from "@/components/ui";
import type { Card, Page } from "@/lib/types";

const SKYLINE = [
  { code: "EST-VILLA-2", type: "villa" },
  { code: "EST-TOWER-9", type: "luxury_apartment", floors: 34, floor: 27 },
  { code: "EST-TOWN-4", type: "townhouse" },
];

const STEPS = [
  ["A buyer calls or chats", "Priya answers at any hour, in plain language, and asks what they need: city, budget, size, timeline."],
  ["She recommends from your listings", "Every price and date she says comes from your approved property data, never from guesswork."],
  ["She handles the doubts", "Price, location, timing or family approval: she answers with facts and records each objection."],
  ["She books the site visit", "The buyer picks a slot; your team confirms it and gets a clear summary of the call."],
];

export default function Home() {
  const stats = useLoad<{ properties: number; cities: number; countries: number }>("/api/public/stats");
  const featured = useLoad<Page<Card>>("/api/public/properties?page_size=6&sort=newest");
  return (
    <SiteShell>
      <section className="container hero">
        <div className="grid g2" style={{ alignItems: "end", gap: 32 }}>
          <div>
            <h1>Every property enquiry answered, and the good ones walked to a site visit.</h1>
            <p className="lead">
              Priya is ESTARA&apos;s AI sales assistant. She talks to buyers, recommends homes from your
              own listings, answers objections honestly and hands your team a qualified lead with a
              booked visit.
            </p>
            <div className="row" style={{ marginTop: 28 }}>
              <Link className="btn primary" href="/talk/">Talk to Priya</Link>
              <Link className="btn" href="/properties/">Browse demo properties</Link>
            </div>
            <p className="small muted" style={{ marginTop: 14 }}>
              {stats.data
                ? `${stats.data.properties.toLocaleString()} fictional properties in ${stats.data.cities} cities across ${stats.data.countries} countries.`
                : "Fictional demo properties across eight countries."}
            </p>
          </div>
          <figure style={{ margin: 0 }}>
            <Street items={SKYLINE} height={360} />
            <figcaption className="tiny muted" style={{ marginTop: 8 }}>
              Every listing is drawn from its own data. The brass window is the unit for sale.
            </figcaption>
          </figure>
        </div>
      </section>

      <section className="container" style={{ marginTop: 32 }}>
        <h2 style={{ marginBottom: 16 }}>How a call goes</h2>
        <ol className="grid g4" style={{ listStyle: "none", padding: 0, margin: 0 }}>
          {STEPS.map(([t, d], i) => (
            <li key={t} className="card">
              <div className="small muted num">Step {i + 1}</div>
              <h3 style={{ margin: "6px 0 8px" }}>{t}</h3>
              <p className="small" style={{ color: "var(--ink-2)" }}>{d}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="container" style={{ marginTop: 48 }}>
        <div className="between" style={{ marginBottom: 16 }}>
          <h2>Recently added</h2>
          <Link href="/properties/">See all properties</Link>
        </div>
        {featured.data ? (
          <div className="prop-grid">
            {featured.data.items.map((p) => <PropertyCard key={p.id} p={p} href={`/property/?code=${p.code}`} />)}
          </div>
        ) : featured.error ? (
          <p className="notice">The demo server is waking up (free plan). Refresh in a minute to see properties.</p>
        ) : (
          <p className="muted">Loading properties…</p>
        )}
      </section>

      <section className="container" style={{ marginTop: 48 }}>
        <div className="card grid g2" style={{ alignItems: "center" }}>
          <div className="stack-s">
            <h2>For the sales team</h2>
            <p style={{ color: "var(--ink-2)" }}>
              The dashboard shows every lead, call summary, objection and visit request, with a
              pipeline, follow-ups and analytics. Demo sign-ins are on the sign-in page.
            </p>
          </div>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <Link className="btn primary" href="/login/">Open the dashboard</Link>
          </div>
        </div>
      </section>
    </SiteShell>
  );
}
