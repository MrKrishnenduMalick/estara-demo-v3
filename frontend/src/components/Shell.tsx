"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, clearSession, getMe, getToken, type Me } from "@/lib/api";
import { Mark } from "./Site";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);
export const can = (me: Me | null, p: string) => !!me?.permissions.includes(p);

const NAV: { group?: string; items: [string, string, string?][] }[] = [
  { items: [["/app/", "Overview"], ["/app/leads/", "Leads", "leads.read"], ["/app/pipeline/", "Pipeline", "leads.read"],
    ["/app/tasks/", "Follow-ups", "leads.read"], ["/app/visits/", "Site visits", "visits.read"], ["/app/calls/", "Calls", "calls.read"]] },
  { group: "Listings", items: [["/app/properties/", "Properties", "properties.read"], ["/app/compare/", "Compare", "properties.read"],
    ["/app/imports/", "Import data", "imports.manage"]] },
  { group: "Team and agent", items: [["/app/analytics/", "Analytics", "analytics.read"], ["/app/team/", "Team", "team.read"],
    ["/app/agent/", "AI agent", "agent.read"], ["/app/integrations/", "Vapi integration", "agent.read"],
    ["/app/knowledge/", "Knowledge", "knowledge.read"], ["/app/tools/", "Voice tools", "agent.read"], ["/app/settings/", "Settings", "agent.read"]] },
];

export default function Shell({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!getToken()) { router.replace("/login/"); return; }
    // Signed-in user lives in localStorage, which only exists in the browser.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMe(getMe());
    api<Me>("/api/auth/me").then(setMe).catch(() => {});
  }, [router]);
  useEffect(() => { document.title = `${title} — ESTARA`; }, [title]);
  if (!me) return <div className="container" style={{ paddingTop: 80 }}><p className="muted">Loading…</p></div>;
  return (
    <MeContext.Provider value={me}>
      <div className="shell">
        <nav className={`rail ${open ? "open" : ""}`} aria-label="Dashboard">
          <Link href="/app/" className="brand"><Mark /> ESTARA</Link>
          {NAV.map((g, i) => (
            <div key={i}>
              {g.group && <div className="nav-group">{g.group}</div>}
              {g.items.filter(([, , p]) => !p || can(me, p)).map(([href, label]) => {
                const active = href === "/app/" ? path === "/app" || path === "/app/" : path.startsWith(href.replace(/\/$/, ""));
                return <Link key={href} href={href} onClick={() => setOpen(false)} className={`nav-link ${active ? "active" : ""}`} aria-current={active ? "page" : undefined}>{label}</Link>;
              })}
            </div>
          ))}
          <div style={{ marginTop: "auto", paddingTop: 20 }} className="stack-s">
            <div className="small" style={{ padding: "0 10px" }}>
              <div style={{ fontWeight: 650 }}>{me.full_name}</div>
              <div className="muted tiny">{me.role_label}{me.is_demo ? ", demo account" : ""}</div>
            </div>
            <Link href="/talk/" className="nav-link">Open the public demo</Link>
            <button className="nav-link btn ghost" style={{ justifyContent: "flex-start", width: "100%" }}
              onClick={() => { clearSession(); router.replace("/login/"); }}>Sign out</button>
          </div>
        </nav>
        <div className="main">
          <header className="topbar">
            <div className="row" style={{ flexWrap: "nowrap" }}>
              <button className="btn menu-btn" aria-label="Open menu" aria-expanded={open} onClick={() => setOpen(!open)}>Menu</button>
              <h1>{title}</h1>
            </div>
            {actions && <div className="row">{actions}</div>}
          </header>
          {children}
        </div>
        {open && <div onClick={() => setOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 20 }} aria-hidden="true" />}
      </div>
    </MeContext.Provider>
  );
}
