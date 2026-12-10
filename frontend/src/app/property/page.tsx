"use client";

import Link from "next/link";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { SiteShell } from "@/components/Site";
import PropertyDetail from "@/components/PropertyDetail";
import { ErrorBox, Loading, useLoad } from "@/components/ui";
import type { Detail } from "@/lib/types";

function View() {
  const code = useSearchParams().get("code");
  const p = useLoad<Detail>(code ? `/api/public/properties/${encodeURIComponent(code)}` : null);
  if (!code) return <ErrorBox error="No property was chosen." />;
  if (p.error) return <ErrorBox error={p.error} retry={p.reload} />;
  if (!p.data) return <Loading rows={6} />;
  return (
    <PropertyDetail p={p.data} actions={
      <div className="row">
        <Link className="btn primary" href={`/talk/?about=${encodeURIComponent(p.data.code)}`}>Ask Priya about this home</Link>
        <Link className="btn" href="/properties/">Back to properties</Link>
      </div>
    } />
  );
}

export default function PublicProperty() {
  return (
    <SiteShell>
      <div className="container" style={{ paddingTop: 32 }}><Suspense><View /></Suspense></div>
    </SiteShell>
  );
}
