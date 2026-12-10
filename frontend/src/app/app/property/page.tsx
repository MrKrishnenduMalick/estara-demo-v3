"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import Shell, { can, useMe } from "@/components/Shell";
import PropertyDetail from "@/components/PropertyDetail";
import { ErrorBox, Loading, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { Detail } from "@/lib/types";

const AVAIL = [["available", "Available"], ["limited", "Few units left"], ["on_hold", "On hold"], ["sold_out", "Sold out"]];

function Edit({ p, done }: { p: Detail; done: () => void }) {
  const [availability, setA] = useState(p.availability);
  const [price, setPrice] = useState(String(p.price));
  const [msg, setMsg] = useState<string | null>(null);
  async function save() {
    setMsg(null);
    try {
      await api(`/api/properties/${p.id}`, { method: "PATCH", json: { availability, price_amount: Number(price) } });
      setMsg("Saved. Priya uses the new facts on her next lookup."); done();
    } catch (e) { setMsg((e as Error).message); }
  }
  return (
    <div className="card tight filters">
      <div className="field"><label htmlFor="av">Availability</label>
        <select id="av" value={availability} onChange={(e) => setA(e.target.value)}>{AVAIL.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></div>
      <div className="field"><label htmlFor="pr">Price ({p.currency})</label>
        <input id="pr" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value.replace(/[^\d.]/g, ""))} /></div>
      <button className="btn primary" onClick={save}>Save changes</button>
      {msg && <p className="small" style={{ gridColumn: "1 / -1" }}>{msg}</p>}
    </div>
  );
}

function View() {
  const id = useSearchParams().get("id");
  const me = useMe();
  const p = useLoad<Detail>(id ? `/api/properties/${id}` : null);
  if (!id) return <ErrorBox error="No property was chosen." />;
  if (p.error) return <ErrorBox error={p.error} retry={p.reload} />;
  if (!p.data) return <Loading rows={8} />;
  return <PropertyDetail p={p.data} staff actions={can(me, "properties.write") ? <Edit p={p.data} done={p.reload} /> : undefined} />;
}

export default function StaffProperty() {
  return <Shell title="Property"><Suspense><View /></Suspense></Shell>;
}
