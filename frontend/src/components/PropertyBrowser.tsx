"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { qs } from "@/lib/api";
import type { Card, Facets, Page } from "@/lib/types";
import { Empty, ErrorBox, Loading, Pager, PropertyCard, useLoad } from "./ui";

const KEYS = ["q", "country", "city", "type", "listing", "beds_min", "price_max", "currency", "status", "sort", "page"];

export default function PropertyBrowser({ staff, onSelect, selected }: {
  staff: boolean; onSelect?: (p: Card) => void; selected?: string[];
}) {
  const router = useRouter();
  const path = usePathname();
  const sp = useSearchParams();
  const f: Record<string, string> = {};
  KEYS.forEach((k) => { const v = sp.get(k); if (v) f[k] = v; });

  const base = staff ? "/api/properties" : "/api/public/properties";
  const facets = useLoad<Facets>(staff ? "/api/properties/facets" : "/api/public/facets");
  const list = useLoad<Page<Card>>(`${base}${qs({ ...f, page_size: 24 })}`);

  function set(k: string, v: string) {
    const next = { ...f, [k]: v };
    if (k !== "page") delete next.page;
    if (k === "country") delete next.city;
    if (!v) delete next[k];
    router.replace(`${path}${qs(next)}`, { scroll: k === "page" });
  }

  const cities = facets.data
    ? f.country ? facets.data.countries[f.country] || [] : Object.values(facets.data.countries).flat()
    : [];
  return (
    <div className="stack">
      <form className="card filters" role="search" onSubmit={(e) => {
        e.preventDefault();
        set("q", String(new FormData(e.currentTarget).get("q") || "").trim());
      }}>
        <div className="field" style={{ gridColumn: "span 2" }}>
          <label htmlFor="q">Search</label>
          <input id="q" name="q" key={f.q || ""} defaultValue={f.q || ""} placeholder="Project, locality or feature" />
        </div>
        <div className="field">
          <label htmlFor="country">Country</label>
          <select id="country" value={f.country || ""} onChange={(e) => set("country", e.target.value)}>
            <option value="">All countries</option>
            {facets.data && Object.keys(facets.data.countries).map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="city">City</label>
          <select id="city" value={f.city || ""} onChange={(e) => set("city", e.target.value)}>
            <option value="">All cities</option>
            {cities.map((c) => <option key={c.city} value={c.city}>{c.city} ({c.count})</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="type">Type</label>
          <select id="type" value={f.type || ""} onChange={(e) => set("type", e.target.value)}>
            <option value="">All types</option>
            {facets.data?.types.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="listing">For</label>
          <select id="listing" value={f.listing || ""} onChange={(e) => set("listing", e.target.value)}>
            <option value="">Sale or rent</option>
            <option value="sale">Sale</option>
            <option value="rent">Rent</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="beds">Bedrooms</label>
          <select id="beds" value={f.beds_min || ""} onChange={(e) => set("beds_min", e.target.value)}>
            <option value="">Any</option>
            {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}+</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="price_max">Max price</label>
          <div className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
            <select aria-label="Currency" value={f.currency || "USD"} style={{ width: 84 }}
              onChange={(e) => set("currency", e.target.value)}>
              {(facets.data?.currencies || ["USD"]).map((c) => <option key={c}>{c}</option>)}
            </select>
            <input id="price_max" inputMode="numeric" defaultValue={f.price_max || ""} placeholder="Any"
              onBlur={(e) => set("price_max", e.target.value.replace(/[^\d.]/g, ""))} />
          </div>
        </div>
        <div className="field">
          <label htmlFor="status">Stage</label>
          <select id="status" value={f.status || ""} onChange={(e) => set("status", e.target.value)}>
            <option value="">Any stage</option>
            {facets.data && Object.entries(facets.data.statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="sort">Sort</label>
          <select id="sort" value={f.sort || "relevance"} onChange={(e) => set("sort", e.target.value)}>
            <option value="relevance">Available first</option>
            <option value="price_asc">Price, low to high</option>
            <option value="price_desc">Price, high to low</option>
            <option value="area_desc">Largest first</option>
            <option value="newest">Newest</option>
          </select>
        </div>
        <button className="btn primary" type="submit">Search</button>
      </form>

      {list.error ? <ErrorBox error={list.error} retry={list.reload} /> : list.loading && !list.data ? <Loading /> : list.data && (
        <>
          <p className="small muted num">{list.data.total.toLocaleString()} properties</p>
          {list.data.items.length === 0 ? (
            <Empty>No properties match these filters. Remove a filter or raise the price limit.</Empty>
          ) : (
            <div className="prop-grid">
              {list.data.items.map((p) => (
                <div key={p.id} className="stack-s">
                  <PropertyCard p={p} href={staff ? `/app/property/?id=${p.id}` : `/property/?code=${p.code}`} />
                  {onSelect && (
                    <button className="btn small" onClick={() => onSelect(p)} aria-pressed={selected?.includes(p.id)}>
                      {selected?.includes(p.id) ? "Selected for comparison" : "Add to comparison"}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
          <Pager page={Number(f.page || 1)} total={list.data.total} size={24} onPage={(p) => set("page", String(p))} />
        </>
      )}
    </div>
  );
}
