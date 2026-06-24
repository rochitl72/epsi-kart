import { useEffect, useRef, useState } from "react";
import { MemoryMsg, Persona, getCustomerDetail, getMemories, sendChat } from "../api";
import { WhatsAppMark } from "./BrandMarks";
import { ArrowLeft, Brain, CheckDouble, Paperclip, Phone, Send, Video } from "./Icons";
import PersonaContext from "./PersonaContext";
import { useTheme } from "../ThemeContext";
import { LangPicker, LANGUAGES } from "../App";

function timeLabel(ts: number) {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
function dayLabel(ts: number) {
  const d = new Date(ts * 1000);
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return "Today";
  return d.toLocaleDateString([], { day: "numeric", month: "short" });
}

function wallpaper(strokeColor: string) {
  return `data:image/svg+xml;utf8,${encodeURIComponent(`
<svg xmlns="http://www.w3.org/2000/svg" width="220" height="220">
  <g fill="none" stroke="${strokeColor}" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">
    <path d="M20 30c4-8 14-8 16 0c2 8-6 14-8 20c-2-6-12-12-8-20z"/>
    <path d="M120 25l14 5l-5 14l-14-5z"/>
    <circle cx="170" cy="60" r="7"/>
    <circle cx="170" cy="60" r="2.2" fill="${strokeColor}"/>
    <path d="M30 110 l18 -18 l6 6 l-18 18z M40 100 l8 8"/>
    <path d="M90 130c0-10 8-10 8 0c0 6-8 8-8 14c0-6-8-8-8-14c0-10 8-10 8 0"/>
    <path d="M150 140l10 10m0-10l-10 10"/>
    <path d="M60 170c6-10 18-10 18 2c0 9-9 13-18 20c-1-9-6-13-6-20c0-2 1-2 6-2z"/>
    <path d="M190 170l12 4l-4 12l-12-4z"/>
  </g>
</svg>`)}`;
}
const WALLPAPER_DARK  = wallpaper("rgba(255,255,255,0.045)");
const WALLPAPER_LIGHT = wallpaper("rgba(0,0,0,0.05)");

function MicIcon({ size = 15 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="1" width="6" height="12" rx="3" />
      <path d="M5 10a7 7 0 0014 0M12 19v4M8 23h8" />
    </svg>
  );
}
function MicOffIcon({ size = 15 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <line x1="1" y1="1" x2="23" y2="23" />
      <path d="M9 9v3a3 3 0 005.12 2.12M15 9.34V4a3 3 0 00-5.94-.6" />
      <path d="M17 16.95A7 7 0 015 10v-1m14 0v1a7 7 0 01-.11 1.23M12 19v4M8 23h8" />
    </svg>
  );
}

interface Props {
  customerId: string;
  customerLabel: string;
  persona: Persona;
  displayLang: string;
  onLangChange: (lang: string) => void;
}

export default function WhatsAppSkin({ customerId, customerLabel, persona, displayLang, onLangChange }: Props) {
  const [history, setHistory]             = useState<MemoryMsg[]>([]);
  const [draft, setDraft]                 = useState("");
  const [showMemory, setShowMemory]       = useState(true);
  const [mem0Count, setMem0Count]         = useState(0);
  const [signal, setSignal]               = useState<{ intent: string; sentiment: string; opt_out: boolean } | null>(null);
  const [lastRecall, setLastRecall]       = useState<string[]>([]);
  const [recording, setRecording]         = useState(false);
  const [recordingTime, setRecordingTime] = useState(0);
  const [sending, setSending]             = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const pollRef   = useRef<number | null>(null);
  const mediaRef  = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef  = useRef<number | null>(null);
  const { theme } = useTheme();
  const dark      = theme === "dark";

  function refresh() {
    getCustomerDetail(customerId).then((d) => setHistory(d.history));
    getMemories(customerId).then((d) => setMem0Count((d.memories ?? []).length));
  }

  useEffect(() => {
    refresh();
    pollRef.current = window.setInterval(refresh, 2500);
    return () => { if (pollRef.current) window.clearInterval(pollRef.current); };
  }, [customerId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [history, customerId]);

  const thread = history.filter((m) => m.channel === "whatsapp");

  const palette = dark
    ? { chatBg: "#0b141a", header: "#1f2c34", outgoing: "#005c4b", incoming: "#202c33", text: "#e9edef", subtext: "#8696a0", wallpaper: WALLPAPER_DARK }
    : { chatBg: "#efeae2", header: "#f0f2f5", outgoing: "#d9fdd3", incoming: "#ffffff",  text: "#111b21", subtext: "#667781", wallpaper: WALLPAPER_LIGHT };

  async function send(overrideText?: string, audioBase64?: string, audioMime?: string) {
    const text = overrideText ?? draft.trim();
    if (!text && !audioBase64) return;
    setDraft("");
    setSending(true);
    try {
      const res = await sendChat(customerId, "whatsapp", text || "[voice note]", displayLang, audioBase64, audioMime);
      setHistory(res.history);
      if (res.signal) setSignal(res.signal);
      setLastRecall(res.mem0_used ?? []);
      if (res.reply_lang && res.reply_lang !== displayLang) {
        onLangChange(res.reply_lang);
      }
      getMemories(customerId).then((d) => setMem0Count((d.memories ?? []).length));
    } finally {
      setSending(false);
    }
  }

  async function startRecording() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime   = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "audio/ogg";
      const mr     = new MediaRecorder(stream, { mimeType: mime });
      chunksRef.current = [];
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob      = new Blob(chunksRef.current, { type: mime });
        const arrayBuf  = await blob.arrayBuffer();
        const uint8     = new Uint8Array(arrayBuf);
        let binary      = "";
        for (let i = 0; i < uint8.length; i++) binary += String.fromCharCode(uint8[i]);
        const base64 = btoa(binary);
        await send("[voice note]", base64, mime);
      };
      mr.start();
      mediaRef.current = mr;
      setRecording(true);
      setRecordingTime(0);
      timerRef.current = window.setInterval(() => setRecordingTime((t) => t + 1), 1000);
    } catch {
      alert("Microphone access denied. Please allow microphone access to send voice notes.");
    }
  }

  function stopRecording() {
    if (mediaRef.current && mediaRef.current.state !== "inactive") mediaRef.current.stop();
    setRecording(false);
    if (timerRef.current) { window.clearInterval(timerRef.current); timerRef.current = null; }
  }

  const langLabel = LANGUAGES.find((l) => l.code === displayLang)?.label ?? "EN";
  const crossChannel = history.filter((m) => m.channel !== "whatsapp").slice(-8);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-4">
      <div className="border border-slate-300 dark:border-line rounded-lg overflow-hidden flex flex-col h-[72vh]" style={{ background: palette.chatBg }}>
        <div className="flex items-center gap-3 px-3 py-2.5 border-b" style={{ background: palette.header, borderColor: dark ? "rgba(0,0,0,0.3)" : "rgba(0,0,0,0.08)" }}>
          <span style={{ color: palette.subtext }}><ArrowLeft size={18} /></span>
          <WhatsAppMark size={36} />
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium truncate" style={{ color: palette.text }}>Epsi Kart · {persona.first_name}</p>
            <p className="text-[11px] text-emerald-500 truncate">{customerLabel} · replies in {langLabel}</p>
          </div>
          {signal && (
            <span className={`text-[10px] border rounded-full px-2 py-0.5 shrink-0 ${signal.opt_out ? "border-red-500/50 text-red-400" : signal.sentiment === "negative" ? "border-amber-500/50 text-amber-400" : "border-slate-400/30"}`}
              style={!signal.opt_out && signal.sentiment !== "negative" ? { color: palette.subtext } : undefined}>
              {signal.opt_out ? "opted out" : `${signal.intent} · ${signal.sentiment}`}
            </span>
          )}
          <LangPicker value={displayLang} onChange={onLangChange} />
          <button onClick={() => setShowMemory((s) => !s)} className="text-[11px] border rounded-full px-2.5 py-1 flex items-center gap-1 shrink-0"
            style={{ color: palette.subtext, borderColor: dark ? "rgba(255,255,255,0.15)" : "rgba(0,0,0,0.15)" }}>
            <Brain size={12} /> mem0 ({mem0Count})
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-4 py-3 space-y-1"
          style={{ backgroundColor: palette.chatBg, backgroundImage: `url("${palette.wallpaper}")`, backgroundSize: "220px 220px" }}>
          {thread.length === 0 && (
            <p className="text-xs text-center mt-8" style={{ color: palette.subtext }}>
              No WhatsApp history for {persona.first_name} yet. Each demo persona has a unique seeded thread — try switching personas.
            </p>
          )}
          {thread.map((m, i) => {
            const prev     = thread[i - 1];
            const showDate = !prev || dayLabel(prev.ts) !== dayLabel(m.ts);
            return (
              <div key={`${m.ts}-${i}`}>
                {showDate && (
                  <div className="flex justify-center my-2">
                    <span className="text-[10px] rounded-md px-2.5 py-1 uppercase tracking-wide" style={{ background: palette.header, color: palette.subtext }}>
                      {dayLabel(m.ts)}
                    </span>
                  </div>
                )}
                <div className={`flex ${m.role === "customer" ? "justify-end" : "justify-start"}`}>
                  <div className="max-w-[75%] rounded-lg px-3 py-1.5 text-sm shadow"
                    style={{ background: m.role === "customer" ? palette.outgoing : palette.incoming, color: dark ? "#e9edef" : "#111b21", whiteSpace: "pre-wrap" }}>
                    {m.text}
                    <div className="flex items-center justify-end gap-1 mt-0.5">
                      <span className="text-[10px]" style={{ color: palette.subtext }}>{timeLabel(m.ts)}</span>
                      {m.role === "customer" && <span className="text-sky-500"><CheckDouble size={12} /></span>}
                      {m.meta?.agent && <span className="text-[9px] opacity-60">{m.meta.agent}</span>}
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
          {sending && (
            <div className="flex justify-start">
              <div className="rounded-lg px-3 py-2 text-sm" style={{ background: palette.incoming, color: palette.subtext }}>
                <span className="animate-pulse">typing…</span>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <div className="flex items-center gap-2.5 px-3 py-2.5 border-t" style={{ background: palette.header, borderColor: dark ? "rgba(0,0,0,0.3)" : "rgba(0,0,0,0.08)" }}>
          <span style={{ color: palette.subtext }}><Paperclip size={18} /></span>
          {recording ? (
            <div className="flex-1 flex items-center gap-2 rounded-full px-4 py-2 text-sm"
              style={{ background: dark ? "#2a3942" : "#ffffff", border: "1px solid rgba(220,38,38,0.5)" }}>
              <span className="text-red-500 animate-pulse">●</span>
              <span style={{ color: palette.subtext }}>Recording {recordingTime}s… tap mic to stop</span>
            </div>
          ) : (
            <input
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && send()}
              placeholder={`Message ${persona.first_name} in ${langLabel}…`}
              className="flex-1 rounded-full px-4 py-2 text-sm outline-none"
              style={{ background: dark ? "#2a3942" : "#ffffff", color: palette.text, border: `1px solid ${dark ? "rgba(0,0,0,0.2)" : "rgba(0,0,0,0.1)"}` }}
            />
          )}
          <button onClick={recording ? stopRecording : startRecording}
            className={`w-9 h-9 rounded-full flex items-center justify-center text-white transition ${recording ? "bg-red-500" : "bg-slate-500 hover:bg-slate-400"}`}>
            {recording ? <MicOffIcon size={15} /> : <MicIcon size={15} />}
          </button>
          <button onClick={() => send()} disabled={sending || (!draft.trim() && !recording)}
            className="w-9 h-9 rounded-full bg-emerald-600 flex items-center justify-center text-white disabled:opacity-40 transition">
            <Send size={15} />
          </button>
        </div>
      </div>

      <div className="space-y-3">
        {lastRecall.length > 0 && (
          <div className="border border-accent/40 rounded-lg p-3 bg-accent/[0.06]">
            <h3 className="text-xs font-semibold text-accent flex items-center gap-1.5 mb-1.5">
              <Brain size={13} /> Memory recalled for the last reply
            </h3>
            <p className="text-[10px] text-slate-500 dark:text-slate-400 mb-2">
              The agent semantically retrieved these cross-channel facts from mem0 before answering.
            </p>
            <ul className="space-y-1">
              {lastRecall.slice(0, 6).map((m, i) => (
                <li key={i} className="text-[11px] text-slate-600 dark:text-slate-300 border-l-2 border-accent/50 pl-2">
                  {m.slice(0, 130)}{m.length > 130 ? "…" : ""}
                </li>
              ))}
            </ul>
          </div>
        )}
        <PersonaContext persona={persona} />
        {showMemory && (
          <div className="border border-slate-200 dark:border-line rounded-lg p-3 bg-white dark:bg-panel/40">
            <h3 className="text-xs uppercase tracking-wide text-slate-500 mb-2">All-channel thread (what the agent sees)</h3>
            <div className="space-y-1.5 max-h-[28vh] overflow-y-auto">
              {history.slice(-20).map((m, i) => (
                <div key={i} className="text-[11px] border-l-2 border-slate-200 dark:border-line pl-2">
                  <span className="text-accent2">[{m.channel}]</span>{" "}
                  <span className="text-slate-500">{m.role}:</span>{" "}
                  <span className="text-slate-700 dark:text-slate-300">{m.text.slice(0, 100)}{m.text.length > 100 ? "…" : ""}</span>
                </div>
              ))}
              {history.length === 0 && <p className="text-slate-500 text-xs">Loading history…</p>}
            </div>
            {crossChannel.length > 0 && (
              <p className="text-[10px] text-emerald-600 dark:text-emerald-400 mt-2">
                Agent can reference {crossChannel.length} shop/email events from other tabs.
              </p>
            )}
          </div>
        )}
        <p className="text-[10px] text-slate-400">
          Language dropdown (top bar or header) sets reply language immediately. Switch personas to see different seeded chats — Aanya (Hindi), Rohan (English), Priya (Tamil), etc.
        </p>
      </div>
    </div>
  );
}
