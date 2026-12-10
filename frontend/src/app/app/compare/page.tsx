"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Shell from "@/components/Shell";
import { Empty, ErrorBox, List, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type Row = Record<string, string | number | null | string[]> & { id: string; name: string; advantages: string[]; disadvantages: string[] };
type Cmp = { properties: Row[]; winners: Record<string, string>; summary: string };

const ROWS: [string, string][] = [
  ["price_display", "Price"], ["where", "Location"], ["type", "Type"], ["bedrooms", "Bedrooms"], ["bathrooms", "Bathrooms"],
  ["size", "Size"], ["price_per_area", "Price per area"], ["vs_locality", "Against the locality"], ["status", "Stage"],
  ["availability", "Availability"], ["transit_km", "Nearest transit (km)"], ["amenities_count", "Amenities"],
  ["rental_yield_pct", "Estimated rental yield (%)"], ["budget_fit", "Budget fit"], ["developer", "Developer"],
];

function Compare() {
  const sp = useSearchParams();
  const ids = (sp.get("ids") || "").split(",").filter(Boolean);
  const lead = sp.get("lead");
  const [d, setD] = useState<Cmp | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (ids.length < 2) return;
    api<Cmp>("/api/properties/compare", { method: "POST", json: { ids: ids.slice(0, 3), lead_id: lead } })
      .then(setD).catch((e: Error) => setErr(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sp]);
  if (ids.length < 2) return <Empty>Pick two or three properties on the <Link href="/app/properties/">Properties</Link> page, then choose Compare.</Empty>;
  if (err) return <ErrorBox error={err} />;
  if (!d) return <Loading rows={8} />;
  const won = (name: string) => Object.entries(d.winners).filter(([, n]) => n === name).map(([k]) => k);
  return (
    <div className="stack">
      <p className="notice">{d.summary}</p>
      <div className="table-wrap"><table>
        <thead><tr><th />{d.properties.map((p) => <th key={p.id} style={{ whiteSpace: "normal" }}><Link href={`/app/property/?id=${p.id}`}>{p.name}</Link></th>)}</tr></thead>
        <tbody>
          {ROWS.map(([k, t]) => (
            <tr key={k}><td className="small muted">{t}</td>{d.properties.map((p) => <td key={p.id} className="wrap">{p[k] == null || p[k] === "" ? "—" : String(p[k])}</td>)}</tr>
          ))}
          <tr><td className="small muted">Wins on</td>{d.properties.map((p) => <td key={p.id} className="wrap small" style={{ color: "var(--verdigris)" }}>{won(p.name).join(", ") || "—"}</td>)}</tr>
          <tr><td className="small muted">Advantages</td>{d.properties.map((p) => <td key={p.id} className="wrap small"><List items={p.advantages} /></td>)}</tr>
          <tr><td className="small muted">Things to know</td>{d.properties.map((p) => <td key={p.id} className="wrap small"><List items={p.disadvantages} /></td>)}</tr>
        </tbody>
      </table></div>
    </div>
  );
}

export default function ComparePage() {
  return <Shell title="Compare properties"><Suspense><Compare /></Suspense></Shell>;
}
