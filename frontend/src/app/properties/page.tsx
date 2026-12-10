import { Suspense } from "react";
import { SiteShell } from "@/components/Site";
import PropertyBrowser from "@/components/PropertyBrowser";

export default function PublicProperties() {
  return (
    <SiteShell>
      <div className="container stack" style={{ paddingTop: 32 }}>
        <div className="stack-s">
          <h1>Demo properties</h1>
          <p className="muted">Fictional homes, offices and plots that Priya can recommend. Filter, then open one for the full facts.</p>
        </div>
        <Suspense><PropertyBrowser staff={false} /></Suspense>
      </div>
    </SiteShell>
  );
}
