"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import PropertyBrowser from "@/components/PropertyBrowser";
import type { Card } from "@/lib/types";

function Browser() {
  const me = useMe();
  const [picked, setPicked] = useState<Card[]>([]);
  const toggle = (p: Card) =>
    setPicked((x) => x.some((y) => y.id === p.id) ? x.filter((y) => y.id !== p.id) : [...x, p].slice(-3));
  return (
    <div className="stack">
      {picked.length > 0 && (
        <div className="card tight between" style={{ position: "sticky", top: 8, zIndex: 5 }}>
          <span className="small">Comparing: {picked.map((p) => p.name).join(", ")}</span>
          <div className="row">
            <button className="btn small" onClick={() => setPicked([])}>Clear</button>
            <Link className={`btn small primary`} aria-disabled={picked.length < 2}
              href={picked.length >= 2 ? `/app/compare/?ids=${picked.map((p) => p.id).join(",")}` : "#"}>Compare {picked.length}</Link>
          </div>
        </div>
      )}
      <PropertyBrowser staff onSelect={can(me, "properties.read") ? toggle : undefined} selected={picked.map((p) => p.id)} />
    </div>
  );
}

export default function StaffProperties() {
  return (
    <Shell title="Properties" actions={<Link className="btn" href="/app/imports/">Import data</Link>}>
      <Suspense><Browser /></Suspense>
    </Shell>
  );
}
