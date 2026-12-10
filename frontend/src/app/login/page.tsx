"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Mark } from "@/components/Site";
import { api, saveSession, type Me } from "@/lib/api";

type Cfg = { demo_mode: boolean; demo_accounts: { role: string; email: string }[]; demo_password: string | null };

function Login() {
  const router = useRouter();
  const expired = useSearchParams().get("expired");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(expired ? "Your session ended. Please sign in again." : null);
  const [busy, setBusy] = useState(false);
  const [cfg, setCfg] = useState<Cfg | null>(null);
  useEffect(() => { api<Cfg>("/api/public/config").then(setCfg).catch(() => {}); }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const r = await api<{ token: string; user: Me }>("/api/auth/login", { method: "POST", json: { email, password } });
      saveSession(r.token, r.user);
      router.replace("/app/");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="container" style={{ maxWidth: 440, paddingTop: 64 }}>
      <Link href="/" className="brand" style={{ padding: "0 0 24px" }}><Mark /> ESTARA</Link>
      <form className="card stack" onSubmit={submit}>
        <h1 style={{ fontSize: 24 }}>Sign in to the dashboard</h1>
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {error && <p className="notice bad small" role="alert">{error}</p>}
        <button className="btn primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
      {cfg?.demo_mode && cfg.demo_accounts.length > 0 && (
        <section className="card stack-s" style={{ marginTop: 16 }}>
          <h3>Demo sign-ins</h3>
          <p className="small muted">Fictional staff accounts. Password: <code>{cfg.demo_password}</code></p>
          <div className="row">
            {cfg.demo_accounts.map((a) => (
              <button key={a.email} type="button" className="btn small"
                onClick={() => { setEmail(a.email); setPassword(cfg.demo_password || ""); }}>
                Use {a.role.toLowerCase()}
              </button>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}

export default function LoginPage() {
  return <Suspense><Login /></Suspense>;
}
