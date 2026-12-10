"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import type { Card } from "@/lib/types";
import { area, beds } from "@/lib/format";
import Elevation from "./Elevation";

export function useLoad<T>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    if (!path) return;
    let live = true;
    api<T>(path)
      .then((d) => { if (live) { setData(d); setError(null); } })
      .catch((e: Error) => { if (live) setError(e.message); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, tick, ...deps]);
  return { data, error, loading, reload, setData };
}

export function Temp({ t }: { t: string | null | undefined }) {
  if (!t) return null;
  const k = t.toLowerCase();
  return <span className={`badge ${k}`}><span className="dot" />{k.toUpperCase()}</span>;
}

export function Badge({ children, tone }: { children: ReactNode; tone?: string }) {
  return <span className={`badge ${tone || ""}`}>{children}</span>;
}

const VISIT_TONE: Record<string, string> = {
  offered: "", accepted: "warm", requested: "brass", confirmed: "ok", completed: "",
  cancelled: "bad", no_show: "bad", rescheduled: "warm",
};
const VISIT_LABEL: Record<string, string> = { confirmed: "scheduled", no_show: "no-show" };
export function VisitStatus({ s }: { s: string }) {
  return <Badge tone={VISIT_TONE[s]}>{VISIT_LABEL[s] || s.replace(/_/g, " ")}</Badge>;
}

export function Loading({ rows = 4 }: { rows?: number }) {
  return (
    <div className="stack-s" aria-busy="true" aria-label="Loading">
      {[...Array(rows)].map((_, i) => <div key={i} className="skeleton" style={{ width: `${90 - i * 12}%` }} />)}
    </div>
  );
}

export function ErrorBox({ error, retry }: { error: string; retry?: () => void }) {
  return (
    <div className="notice bad row" role="alert">
      <span style={{ flex: 1 }}>{error}</span>
      {retry && <button className="btn small" onClick={retry}>Try again</button>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="notice">{children}</div>;
}

export function Stat({ value, label, hint }: { value: ReactNode; label: string; hint?: string }) {
  return (
    <div className="card tight stat">
      <div className="value num">{value}</div>
      <div className="label">{label}</div>
      {hint && <div className="tiny muted">{hint}</div>}
    </div>
  );
}

export function PropertyCard({ p, href }: { p: Card; href: string }) {
  const facts = [beds(p.bedrooms), area(p.area, p.area_unit), p.status_label].filter(Boolean);
  return (
    <Link href={href} className="prop">
      <div className="art"><Elevation code={p.code} type={p.type} floors={p.floors} height={150} /></div>
      <div className="body">
        <div className="between">
          <span className="price num">{p.price_text}</span>
          {p.availability !== "available" && <Badge tone={p.availability === "sold_out" ? "bad" : "brass"}>{p.availability_label}</Badge>}
        </div>
        {p.currency !== "USD" && <span className="price-usd">{p.price_usd_text}</span>}
        <h3>{p.name}</h3>
        <span className="small muted">{[p.locality, p.city, p.country].filter(Boolean).join(", ")}</span>
        <span className="small">{facts.join(", ")}</span>
        {p.listing_type === "rent" && <span className="tiny muted">For rent</span>}
        <span className="demo-flag" style={{ marginTop: "auto" }}>Fictional demo listing</span>
      </div>
    </Link>
  );
}

export function List({ items }: { items: string[] | null | undefined }) {
  if (!items || !items.length) return <p className="muted small">None listed.</p>;
  return <ul style={{ margin: 0, paddingLeft: 18 }}>{items.map((x, i) => <li key={i}>{x}</li>)}</ul>;
}

export function Pager({ page, total, size, onPage }: { page: number; total: number; size: number;
  onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (pages <= 1) return null;
  return (
    <div className="row" style={{ justifyContent: "center", marginTop: 16 }}>
      <button className="btn small" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span className="small muted num">Page {page} of {pages}</span>
      <button className="btn small" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </div>
  );
}
