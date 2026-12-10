"use client";

import Link from "next/link";
import { useState } from "react";
import Shell from "@/components/Shell";
import { Badge, Empty, ErrorBox, Loading, Pager, Temp, useLoad } from "@/components/ui";
import { qs } from "@/lib/api";
import type { CallRow } from "@/lib/dash";
import type { Page } from "@/lib/types";
import { duration, label, when } from "@/lib/format";

export default function CallsPage() {
  const [channel, setChannel] = useState("");
  const [page, setPage] = useState(1);
  const calls = useLoad<Page<CallRow>>(`/api/calls${qs({ channel, page })}`);
  return (
    <Shell title="Calls">
      <div className="stack">
        <div className="row">
          {[["", "All"], ["web", "Web voice"], ["phone", "Phone"], ["simulated", "Simulated"]].map(([v, t]) => (
            <button key={v} className={`btn small ${channel === v ? "primary" : ""}`} onClick={() => { setChannel(v); setPage(1); }}>{t}</button>
          ))}
        </div>
        {calls.error ? <ErrorBox error={calls.error} retry={calls.reload} /> : !calls.data ? <Loading /> : calls.data.items.length === 0 ? (
          <Empty>No calls yet. Try the simulated call on the public demo page.</Empty>
        ) : (
          <>
            <div className="table-wrap"><table>
              <thead><tr><th>When</th><th>Caller</th><th>Channel</th><th>Length</th><th>Summary</th><th>Outcome</th></tr></thead>
              <tbody>{calls.data.items.map((c) => (
                <tr key={c.id}>
                  <td><Link href={`/app/call/?id=${c.id}`}>{when(c.started_at)}</Link></td>
                  <td>{c.lead_id ? <Link href={`/app/lead/?id=${c.lead_id}`}>{c.lead || "Unknown caller"}</Link> : "Unknown caller"} <Temp t={c.temperature} /></td>
                  <td><Badge>{label(c.channel)}</Badge></td>
                  <td className="num">{duration(c.duration)}</td>
                  <td className="wrap small" style={{ maxWidth: 420 }}>{c.summary || "—"}</td>
                  <td className="small muted">{c.status === "in_progress" ? "In progress" : label(c.ended_reason)}</td>
                </tr>))}</tbody>
            </table></div>
            <Pager page={page} total={calls.data.total} size={25} onPage={setPage} />
          </>
        )}
      </div>
    </Shell>
  );
}
