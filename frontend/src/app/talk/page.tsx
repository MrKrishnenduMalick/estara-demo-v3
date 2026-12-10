"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { SiteShell } from "@/components/Site";
import { Badge, Temp } from "@/components/ui";
import { api } from "@/lib/api";

type Config = {
  company: string; agent: string;
  voice: { available: boolean; reason?: string; max_call_seconds: number };
};
type Line = { who: "agent" | "me"; text: string; tools?: string[] };
type SimReply = {
  reply: string; done: boolean; tool_calls: { tool: string; status: string }[];
  profile: Record<string, string | boolean | null>; temperature: string | null; summary: string | null;
};

const SUGGESTIONS = [
  "I want to buy a 3 BHK in Kolkata, budget around 1.2 crore",
  "Looking for a 2-bedroom flat in Dubai Marina to rent",
  "Investment apartment in London under £700k",
];

const PROFILE_LABELS: Record<string, string> = {
  name: "Name", locations: "Where", property_types: "Type", for: "For", bedrooms: "Bedrooms",
  budget: "Budget", purpose: "Purpose", timeline: "Timeline", financing: "Financing",
  decision_makers: "Deciding with", status: "Lead stage",
};

function Talk() {
  const about = useSearchParams().get("about");
  const [cfg, setCfg] = useState<Config | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [callId, setCallId] = useState<string | null>(null);
  const [text, setText] = useState(about ? `Tell me about ${about}` : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [profile, setProfile] = useState<SimReply["profile"]>({});
  const [temp, setTemp] = useState<string | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [voice, setVoice] = useState<"idle" | "connecting" | "live" | "ended">("idle");
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const vapiRef = useRef<{ stop: () => void } | null>(null);
  const chatRef = useRef<HTMLDivElement>(null);

  useEffect(() => { api<Config>("/api/public/config").then(setCfg).catch(() => setCfg(null)); }, []);
  useEffect(() => { chatRef.current?.scrollTo({ top: chatRef.current.scrollHeight }); }, [lines]);
  useEffect(() => {
    if (voice !== "live") return;
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [voice]);
  useEffect(() => {
    if (voice === "live" && cfg && seconds >= cfg.voice.max_call_seconds) vapiRef.current?.stop();
  }, [seconds, voice, cfg]);

  async function startSim() {
    setBusy(true); setError(null); setSummary(null); setProfile({}); setTemp(null);
    try {
      const r = await api<{ call_id: string; reply: string }>("/api/public/sim/start", { method: "POST", json: {} });
      setCallId(r.call_id);
      setLines([{ who: "agent", text: r.reply }]);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  async function send(msg: string) {
    const t = msg.trim();
    if (!t || !callId || busy) return;
    setLines((l) => [...l, { who: "me", text: t }]);
    setText(""); setBusy(true); setError(null);
    try {
      const r = await api<SimReply>(`/api/public/sim/${callId}/message`, { method: "POST", json: { text: t } });
      setLines((l) => [...l, { who: "agent", text: r.reply, tools: r.tool_calls.map((x) => x.tool) }]);
      setProfile(r.profile || {}); setTemp(r.temperature);
      if (r.done) { setSummary(r.summary); setCallId(null); }
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  async function endSim() {
    if (!callId) return;
    setBusy(true);
    try {
      const r = await api<{ summary: string | null }>(`/api/public/sim/${callId}/end`, { method: "POST" });
      setSummary(r.summary || "The call ended before any needs were shared.");
    } catch (e) { setError((e as Error).message); }
    setCallId(null); setBusy(false);
  }

  async function startVoice() {
    setVoice("connecting"); setVoiceNote(null); setSeconds(0);
    try {
      const s = await api<{ public_key: string; assistant_id: string }>("/api/public/voice/start", { method: "POST" });
      const { default: Vapi } = await import("@vapi-ai/web");
      const vapi = new Vapi(s.public_key);
      vapiRef.current = vapi;
      vapi.on("call-start", () => setVoice("live"));
      vapi.on("call-end", () => { setVoice("ended"); setVoiceNote("Call ended. Your team now has the summary in the dashboard."); });
      vapi.on("message", (m: { type?: string; role?: string; transcriptType?: string; transcript?: string }) => {
        if (m.type === "transcript" && m.transcriptType === "final" && m.transcript) {
          setLines((l) => [...l, { who: m.role === "user" ? "me" : "agent", text: m.transcript! }]);
        }
      });
      vapi.on("error", (e: unknown) => {
        const msg = JSON.stringify(e).slice(0, 280);
        api("/api/public/voice/error", { method: "POST", json: { message: msg } }).catch(() => {});
        setVoice("ended");
        setVoiceNote("The live call couldn't continue. Try the simulated call below: it uses the same tools and data.");
      });
      setLines([]);
      await vapi.start(s.assistant_id);
    } catch (e) {
      setVoice("idle");
      setVoiceNote(`${(e as Error).message}. The simulated call below works without a microphone.`);
    }
  }

  const agent = cfg?.agent || "Priya";
  const profileRows = Object.entries(profile).filter(([k, v]) => PROFILE_LABELS[k] && v);
  return (
    <div className="container" style={{ paddingTop: 32 }}>
      <div className="stack-s" style={{ marginBottom: 24 }}>
        <h1>Talk to {agent}</h1>
        <p className="muted" style={{ maxWidth: "62ch" }}>
          Tell her what you&apos;re looking for. She searches the demo listings, recommends, compares and
          books a site visit, exactly as she would on a real call. Use fictional details only.
        </p>
      </div>
      <div className="grid g3" style={{ alignItems: "start" }}>
        <div className="stack" style={{ gridColumn: "span 2" }}>
          <section className="card stack-s">
            <div className="between">
              <h2>Voice call</h2>
              {voice === "live" && <Badge tone="ok">Live, {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</Badge>}
            </div>
            {cfg?.voice.available ? (
              <>
                <p className="small muted">Uses your microphone. Calls stop after {Math.round(cfg.voice.max_call_seconds / 60)} minutes on this demo.</p>
                <div className="row">
                  {voice === "live" || voice === "connecting" ? (
                    <button className="btn danger" onClick={() => vapiRef.current?.stop()}>End call</button>
                  ) : (
                    <button className="btn primary" onClick={startVoice}>Start voice call</button>
                  )}
                  {voice === "connecting" && <span className="small muted">Connecting…</span>}
                </div>
              </>
            ) : (
              <p className="small muted">
                {cfg ? `${cfg.voice.reason || "Live voice is off"}. The simulated call runs the same tools on the same data.` : "Checking whether live voice is available…"}
              </p>
            )}
            {voiceNote && <p className="notice small">{voiceNote}</p>}
          </section>

          <section className="card stack">
            <div className="between">
              <h2>Simulated call</h2>
              {callId ? <button className="btn small" onClick={endSim} disabled={busy}>End call</button>
                : <button className="btn primary small" onClick={startSim} disabled={busy || voice === "live"}>{lines.length ? "Start a new call" : "Start simulated call"}</button>}
            </div>
            <div className="chat" ref={chatRef} aria-live="polite">
              {lines.length === 0 && <p className="muted small">Start a call and {agent} will greet you.</p>}
              {lines.map((l, i) => (
                <div key={i} style={{ display: "flex", flexDirection: "column", alignItems: l.who === "me" ? "flex-end" : "flex-start", gap: 4 }}>
                  <div className={`bubble ${l.who}`}>{l.text}</div>
                  {l.tools && l.tools.length > 0 && <span className="toolchip">Looked up: {l.tools.join(", ").replace(/_/g, " ")}</span>}
                </div>
              ))}
              {busy && callId && <span className="toolchip">{agent} is checking the listings…</span>}
            </div>
            {callId && (
              <>
                {lines.length <= 1 && (
                  <div className="row">{SUGGESTIONS.map((s) => <button key={s} className="btn small" onClick={() => send(s)}>{s}</button>)}</div>
                )}
                <form className="row" style={{ flexWrap: "nowrap" }} onSubmit={(e) => { e.preventDefault(); send(text); }}>
                  <label htmlFor="msg" className="sr-only">Your message</label>
                  <input id="msg" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type what you'd say on the phone" autoComplete="off" maxLength={500} />
                  <button className="btn primary" disabled={busy || !text.trim()}>Send</button>
                </form>
              </>
            )}
            {error && <p className="notice bad small" role="alert">{error}</p>}
          </section>
        </div>

        <aside className="stack">
          <section className="card stack-s">
            <div className="between"><h3>What {agent} has understood</h3><Temp t={temp} /></div>
            {profileRows.length ? (
              <dl className="kv">{profileRows.map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt>{PROFILE_LABELS[k]}</dt><dd>{String(v)}</dd></div>)}</dl>
            ) : <p className="small muted">Your needs appear here as you talk: this is what the sales team sees.</p>}
          </section>
          {summary && (
            <section className="card stack-s">
              <h3>Summary for the sales team</h3>
              <p className="small">{summary}</p>
            </section>
          )}
          <section className="card stack-s">
            <h3>Things to try</h3>
            <ul className="small" style={{ margin: 0, paddingLeft: 18, color: "var(--ink-2)" }}>
              <li>&ldquo;Compare the first two&rdquo;</li>
              <li>&ldquo;It feels expensive&rdquo;</li>
              <li>&ldquo;I need to ask my wife&rdquo;</li>
              <li>&ldquo;Can I visit this Saturday?&rdquo;</li>
              <li>&ldquo;Call me back tomorrow evening&rdquo;</li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}

export default function TalkPage() {
  return <SiteShell><Suspense><Talk /></Suspense></SiteShell>;
}
