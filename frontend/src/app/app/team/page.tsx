"use client";

import { useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, ErrorBox, Loading, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { Member } from "@/lib/dash";
import { ago } from "@/lib/format";

function AddMember({ done }: { done: () => void }) {
  const [f, setF] = useState({ full_name: "", email: "", role: "agent", password: "", cities: "", title: "" });
  const [err, setErr] = useState<string | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/api/team", { method: "POST", json: { ...f, cities: f.cities.split(",").map((c) => c.trim()).filter(Boolean), title: f.title || null } });
      done();
    } catch (x) { setErr((x as Error).message); }
  }
  return (
    <form className="card filters" onSubmit={save}>
      <div className="field"><label htmlFor="n">Name</label><input id="n" required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></div>
      <div className="field"><label htmlFor="e">Email</label><input id="e" type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
      <div className="field"><label htmlFor="r">Role</label><select id="r" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
        <option value="agent">Sales agent</option><option value="manager">Sales manager</option><option value="admin">Administrator</option></select></div>
      <div className="field"><label htmlFor="c">Cities (comma separated)</label><input id="c" value={f.cities} onChange={(e) => setF({ ...f, cities: e.target.value })} /></div>
      <div className="field"><label htmlFor="p">Temporary password (12+ characters)</label><input id="p" type="password" minLength={12} required value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></div>
      <button className="btn primary">Add member</button>
      {err && <p className="notice bad small" style={{ gridColumn: "1 / -1" }}>{err}</p>}
    </form>
  );
}

function Team() {
  const me = useMe();
  const t = useLoad<Member[]>("/api/team");
  const [adding, setAdding] = useState(false);
  const manage = can(me, "team.manage");
  async function toggle(m: Member) {
    await api(`/api/team/${m.id}`, { method: "PATCH", json: { active: !m.active } }).catch(() => {});
    t.reload();
  }
  if (t.error) return <ErrorBox error={t.error} retry={t.reload} />;
  if (!t.data) return <Loading />;
  return (
    <div className="stack">
      {manage && <div className="row"><button className="btn" onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add a team member"}</button></div>}
      {adding && <AddMember done={() => { setAdding(false); t.reload(); }} />}
      <p className="small muted">New leads go to the agent who covers the buyer&apos;s city, then to whoever has the fewest open leads.</p>
      <div className="table-wrap"><table>
        <thead><tr><th>Name</th><th>Role</th><th>Cities</th><th>Open leads</th><th>Hot</th><th>Visits ahead</th><th>Visits done</th><th>Open follow-ups</th><th>Last sign-in</th><th /></tr></thead>
        <tbody>{t.data.map((m) => (
          <tr key={m.id} style={{ opacity: m.active ? 1 : 0.55 }}>
            <td><div style={{ fontWeight: 600 }}>{m.name}</div><div className="tiny muted">{m.title || m.email}</div></td>
            <td><Badge>{m.role_label}</Badge></td>
            <td className="wrap small">{m.cities.join(", ") || "All"}</td>
            <td className="num">{m.open_leads}</td><td className="num">{m.hot_leads}</td>
            <td className="num">{m.upcoming_visits}</td><td className="num">{m.completed_visits}</td><td className="num">{m.open_tasks}</td>
            <td className="small muted">{ago(m.last_login_at)}</td>
            <td>{manage && m.id !== me?.id && <button className="btn small" onClick={() => toggle(m)}>{m.active ? "Deactivate" : "Reactivate"}</button>}</td>
          </tr>))}</tbody>
      </table></div>
    </div>
  );
}

export default function TeamPage() {
  return <Shell title="Team"><Team /></Shell>;
}
