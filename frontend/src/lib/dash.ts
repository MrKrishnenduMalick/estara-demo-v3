export type Analytics = {
  days: number;
  kpis: Record<string, number>;
  by_temperature: Record<string, number>;
  by_status: Record<string, number>;
  by_source: Record<string, number>;
  funnel: { stage: string; count: number }[];
  calls_per_day: { day: string; calls: number }[];
  leads_per_day: { day: string; leads: number }[];
  objections: Record<string, number>;
  recent_activity: { kind: string; detail: string; at: string; lead_id: string | null; actor: string }[];
};

export type Visit = {
  id: string; lead_id: string; lead: string; property: string; property_id: string; city: string;
  when: string; scheduled_at: string | null; status: string; status_label?: string;
  agent: string | null; notes: string | null; created_by: string;
};

export type Notice = {
  id: string; kind: string; title: string; body: string; lead_id: string | null; read: boolean;
  delivered: string | null; at: string;
};

export type Requirement = {
  id: string; key: string; value: unknown; label: string; priority: string; source: string;
  status: string; note: string | null; actor: string; created_at: string; superseded_at: string | null;
};

export type Transfer = {
  id: string; reason: string; status: string; destination: string | null;
  context: Record<string, unknown>; detail: string | null; at: string;
};

export type Task = {
  id: string; lead_id: string; kind: string; status: string; due_at: string | null;
  preferred_time: string | null; note: string | null; created_by: string; overdue: boolean;
  lead: string; phone: string | null; temperature: string;
};

export type CallRow = {
  id: string; vapi_call_id: string | null; channel: string; status: string; started_at: string;
  duration: number | null; ended_reason: string | null; cost_usd: number | null; lead_id: string | null;
  lead: string | null; temperature: string | null; summary: string | null; data_source: string;
};

export type Member = {
  id: string; name: string; email: string; role: string; role_label: string; title: string | null;
  cities: string[]; active: boolean; open_leads: number; hot_leads: number; converted: number;
  upcoming_visits: number; completed_visits: number; open_tasks: number; last_login_at: string | null;
};
