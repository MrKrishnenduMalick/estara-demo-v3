"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import Shell, { can, useMe } from "@/components/Shell";
import { Empty, ErrorBox, Loading, Pager, Temp, useLoad } from "@/components/ui";
import { api, qs } from "@/lib/api";
import type { Member } from "@/lib/dash";
import type { LeadRow, Page } from "@/lib/types";
import { ago, label } from "@/lib/format";

const STATUSES = ["new", "contacted", "qualified", "property_recommended", "site_visit_interested", "site_visit_scheduled",
  "site_visit_completed", "follow_up", "negotiation", "converted", "lost"];

function NewLead({ done }: { done: () => void }) {
  const [f, setF] = useState({ full_name: "", phone: "", email: "", city: "" });
  const [err, setErr] = useState<string | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/api/leads", { method: "POST", json: { ...f, phone: f.phone || null, email: f.email || null, city: f.city || null } });
      done();
    } catch (x) { setErr((x as Error).message); }
  }
  return (
    <form className="card filters" onSubmit={save}>
      {(["full_name", "phone", "email", "city"] as const).map((k) => (
        <div className="field" key={k}>
          <label htmlFor={k}>{k === "full_name" ? "Name" : label(k)}</label>
          <input id={k} required={k === "full_name"} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
        </div>
      ))}
      <button className="btn primary">Add lead</button>
      {err && <p className="notice bad small" style={{ gridColumn: "1 / -1" }}>{err}</p>}
    </form>
  );
}

function Leads() {
  const me = useMe();
  const sp = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const [adding, setAdding] = useState(false);
  const f: Record<string, string> = {};
  ["q", "status", "temperature", "agent", "source", "mine", "page"].forEach((k) => { const v = sp.get(k); if (v) f[k] = v; });
  const list = useLoad<Page<LeadRow>>(`/api/leads${qs({ ...f, page_size: 25 })}`);
  const team = useLoad<Member[]>("/api/team");
  const set = (k: string, v: string) => {
    const n = { ...f, [k]: v }; if (!v) delete n[k]; if (k !== "page") delete n.page;
    router.replace(`${path}${qs(n)}`);
  };
  return (
    <div className="stack">
      {can(me, "leads.write") && (
        <div className="row"><button className="btn" onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add a lead"}</button></div>
      )}
      {adding && <NewLead done={() => { setAdding(false); list.reload(); }} />}
      <div className="card filters">
        <div className="field"><label htmlFor="q">Search</label>
          <input id="q" defaultValue={f.q} placeholder="Name, phone or email" onKeyDown={(e) => { if (e.key === "Enter") set("q", (e.target as HTMLInputElement).value); }} onBlur={(e) => set("q", e.target.value)} /></div>
        <div className="field"><label htmlFor="temp">Temperature</label>
          <select id="temp" value={f.temperature || ""} onChange={(e) => set("temperature", e.target.value)}>
            <option value="">All</option><option value="hot">Hot</option><option value="warm">Warm</option><option value="cold">Cold</option>
          </select></div>
        <div className="field"><label htmlFor="status">Stage</label>
          <select id="status" value={f.status || ""} onChange={(e) => set("status", e.target.value)}>
            <option value="">All stages</option>{STATUSES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
          </select></div>
        <div className="field"><label htmlFor="agent">Agent</label>
          <select id="agent" value={f.agent || ""} onChange={(e) => set("agent", e.target.value)}>
            <option value="">Everyone</option>{team.data?.filter((m) => m.role !== "admin").map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select></div>
        <div className="field"><label htmlFor="source">Source</label>
          <select id="source" value={f.source || ""} onChange={(e) => set("source", e.target.value)}>
            <option value="">All sources</option>
            {["web_call", "phone_call", "simulated_call", "website", "import", "manual"].map((s) => <option key={s} value={s}>{label(s)}</option>)}
          </select></div>
        <label className="row small" style={{ gap: 6, margin: 0, alignSelf: "center" }}>
          <input type="checkbox" style={{ width: "auto", minHeight: 0 }} checked={f.mine === "true"} onChange={(e) => set("mine", e.target.checked ? "true" : "")} /> Only my leads
        </label>
      </div>
      {list.error ? <ErrorBox error={list.error} retry={list.reload} /> : !list.data ? <Loading /> : list.data.items.length === 0 ? (
        <Empty>No leads match these filters.</Empty>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Name</th><th>Temperature</th><th>Score</th><th>Stage</th><th>Looking for</th><th>Budget</th><th>Agent</th><th>Last contact</th></tr></thead>
              <tbody>
                {list.data.items.map((l) => (
                  <tr key={l.id}>
                    <td><Link href={`/app/lead/?id=${l.id}`} style={{ fontWeight: 600 }}>{l.name}</Link></td>
                    <td><Temp t={l.temperature} /></td>
                    <td className="num">{l.score}</td>
                    <td>{l.status_label}</td>
                    <td className="wrap small">{[l.property_types, l.locations].filter(Boolean).join(", ") || "—"}</td>
                    <td className="small">{l.budget || "—"}</td>
                    <td className="small">{l.agent || "—"}</td>
                    <td className="small muted">{ago(l.last_contact_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={Number(f.page || 1)} total={list.data.total} size={25} onPage={(p) => set("page", String(p))} />
        </>
      )}
    </div>
  );
}

export default function LeadsPage() {
  return <Shell title="Leads"><Suspense><Leads /></Suspense></Shell>;
}
