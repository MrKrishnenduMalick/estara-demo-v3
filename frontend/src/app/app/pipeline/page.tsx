"use client";

import Link from "next/link";
import Shell from "@/components/Shell";
import { ErrorBox, Loading, Temp, useLoad } from "@/components/ui";
import type { LeadRow } from "@/lib/types";

type Pipe = { columns: { status: string; label: string; count: number; leads: LeadRow[] }[] };

export default function PipelinePage() {
  const p = useLoad<Pipe>("/api/pipeline");
  return (
    <Shell title="Pipeline">
      {p.error ? <ErrorBox error={p.error} retry={p.reload} /> : !p.data ? <Loading /> : (
        <div className="board">
          {p.data.columns.map((c) => (
            <section key={c.status} className="col" aria-label={c.label}>
              <div className="between small" style={{ fontWeight: 650 }}><span>{c.label}</span><span className="num muted">{c.count}</span></div>
              {c.leads.map((l) => (
                <Link key={l.id} href={`/app/lead/?id=${l.id}`} className="col-card">
                  <div className="between"><span style={{ fontWeight: 600 }}>{l.name}</span><Temp t={l.temperature} /></div>
                  <div className="tiny muted">{[l.property_types, l.locations].filter(Boolean).join(", ") || "Needs not captured"}</div>
                  <div className="tiny">{l.budget || ""}</div>
                </Link>
              ))}
            </section>
          ))}
        </div>
      )}
    </Shell>
  );
}
