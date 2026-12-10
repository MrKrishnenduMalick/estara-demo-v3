"use client";

import Link from "next/link";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, Empty, ErrorBox, Loading, Temp, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import type { Task } from "@/lib/dash";
import { label, when } from "@/lib/format";

function Tasks() {
  const me = useMe();
  const t = useLoad<Task[]>("/api/tasks");
  async function set(id: string, status: string) {
    await api(`/api/tasks/${id}`, { method: "PATCH", json: { status } }).catch(() => {});
    t.reload();
  }
  if (t.error) return <ErrorBox error={t.error} retry={t.reload} />;
  if (!t.data) return <Loading />;
  if (!t.data.length) return <Empty>No follow-ups. Callbacks and promised details appear here.</Empty>;
  return (
    <div className="table-wrap"><table>
      <thead><tr><th>Lead</th><th>What</th><th>Due</th><th>Preferred time</th><th>Created by</th><th>Status</th><th /></tr></thead>
      <tbody>{t.data.map((x) => (
        <tr key={x.id}>
          <td><Link href={`/app/lead/?id=${x.lead_id}`} style={{ fontWeight: 600 }}>{x.lead}</Link> <Temp t={x.temperature} /></td>
          <td>{label(x.kind)}{x.note && <div className="tiny muted">{x.note}</div>}</td>
          <td className="small">{when(x.due_at)} {x.overdue && x.status === "open" && <Badge tone="bad">Overdue</Badge>}</td>
          <td className="small">{x.preferred_time || "—"}</td>
          <td className="small muted">{x.created_by === "ai" ? "AI agent" : x.created_by}</td>
          <td className="small">{label(x.status)}</td>
          <td style={{ textAlign: "right" }}>{can(me, "leads.write") && x.status === "open" && <button className="btn small" onClick={() => set(x.id, "done")}>Mark done</button>}</td>
        </tr>))}</tbody>
    </table></div>
  );
}

export default function TasksPage() {
  return <Shell title="Follow-ups"><Tasks /></Shell>;
}
