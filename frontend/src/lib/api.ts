// Client for the ESTARA API. The signed-in user's token travels in the Authorization header.
// A sleeping free-tier API takes up to a minute to wake: reads are retried meanwhile.

export const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
const TOKEN = "estara.token";
const USER = "estara.user";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export type Me = {
  id: string; email: string; full_name: string; role: string; role_label: string;
  permissions: string[]; is_demo: boolean;
};

export function getToken(): string | null {
  try { return localStorage.getItem(TOKEN); } catch { return null; }
}

export function getMe(): Me | null {
  try {
    const raw = localStorage.getItem(USER);
    return raw ? (JSON.parse(raw) as Me) : null;
  } catch { return null; }
}

export function saveSession(token: string, me: Me): void {
  try { localStorage.setItem(TOKEN, token); localStorage.setItem(USER, JSON.stringify(me)); } catch {}
}

export function clearSession(): void {
  try { localStorage.removeItem(TOKEN); localStorage.removeItem(USER); } catch {}
}

const WAKING = new Set([502, 503, 504]);
const WAITS = [1500, 3000, 6000, 10000, 15000, 15000, 15000];
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function detail(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
  }
  if (WAKING.has(status)) return "The server is starting up (free plan). Please try again in a minute.";
  return `Request failed (${status})`;
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const retry = method === "GET" || path === "/api/auth/login";
  let res: Response | null = null;
  for (let attempt = 0; ; attempt++) {
    try {
      res = await fetch(API + path, { ...init, method, headers, body, cache: "no-store" });
    } catch {
      res = null;
    }
    const waking = res === null || WAKING.has(res.status);
    if (!waking || !retry || attempt >= WAITS.length) break;
    await sleep(WAITS[attempt] ?? 15000);
  }
  if (!res) throw new ApiError(0, "Could not reach the ESTARA server. Check your connection.");
  if (res.status === 401 && token && !path.startsWith("/api/public") && typeof window !== "undefined") {
    clearSession();
    // Outside React (no router here): a full reload to the sign-in page also clears state.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = "/login/?expired=1";
  }
  const text = await res.text();
  let parsed: unknown = null;
  try { parsed = text ? JSON.parse(text) : null; } catch { parsed = null; }
  if (!res.ok) throw new ApiError(res.status, detail(parsed, res.status));
  return parsed as T;
}

export async function upload<T>(path: string, form: FormData): Promise<T> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(API + path, { method: "POST", headers, body: form });
  const text = await res.text();
  let parsed: unknown = null;
  try { parsed = text ? JSON.parse(text) : null; } catch { parsed = null; }
  if (!res.ok) throw new ApiError(res.status, detail(parsed, res.status));
  return parsed as T;
}

export function qs(params: Record<string, string | number | boolean | undefined | null | string[]>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => u.append(k, x));
    else u.set(k, String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}
