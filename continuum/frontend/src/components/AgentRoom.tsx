import { useEffect, useMemo, useRef, useState } from "react";
import {
  DeliberationStep, LedgerEntry, approveDecision, connectFeed, getHitlState, getLedger,
  rejectDecision, toggleHitl,
} from "../api";
import { Brain, Check, Close, Gauge, Pulse, Send, Shield } from "./Icons";

/** Visual identity for each agent voice in the room. */
const AGENT: Record<string, { color: string; role: string; icon: JSX.Element }> = {
  Orchestrator: { color: "#7c83fb", role: "Router", icon: <Pulse size={13} /> },
  Strategist: { color: "#34e0a1", role: "Causal uplift", icon: <Brain size={13} /> },
  Guardrail: { color: "#f59e0b", role: "Responsible AI", icon: <Shield size={13} /> },
  Execution: { color: "#38bdf8", role: "Copywriter", icon: <Send size={13} /> },
  Critic: { color: "#ec4899", role: "Self-correction", icon: <Gauge size={13} /> },
  Human: { color: "#a855f7", role: "Reviewer", icon: <Check size={13} /> },
};

const STATUS_DOT: Record<string, string> = {
  ok: "bg-accent", warn: "bg-amber-400", blocked: "bg-rose-500", info: "bg-slate-400",
};

const ENTRY_PILL: Record<string, { label: string; cls: string }> = {
  pending: { label: "AWAITING APPROVAL", cls: "bg-purple-500/15 text-purple-500 border-purple-500/40 animate-pulse" },
  acted: { label: "ACTED", cls: "bg-accent2/15 text-accent2 border-accent2/40" },
  proven: { label: "PROVEN", cls: "bg-accent/15 text-accent border-accent/40" },
  held: { label: "HELD", cls: "bg-slate-500/10 text-slate-500 border-slate-400/30" },
  rejected: { label: "REJECTED", cls: "bg-rose-500/10 text-rose-500 border-rose-500/30" },
};

function pct(x: number | null | undefined) {
  return x === null || x === undefined ? "—" : `${(x * 100).toFixed(1)}%`;
}

function CandidateBars({ step }: { step: DeliberationStep }) {
  const cands: any[] = step.data?.candidates ?? [];
  if (cands.length === 0) return null;
  const max = Math.max(...cands.map((c) => Math.abs(c.predicted_rel_lift)), 0.01);
  return (
    <div className="mt-2 space-y-1.5">
      {cands.map((c, i) => (
        <div key={c.intervention} className="flex items-center gap-2">
          <span className={`text-[10px] w-3 ${i === 0 ? "text-accent font-bold" : "text-slate-400"}`}>{i + 1}</span>
          <span className="text-[10px] text-slate-500 dark:text-slate-400 w-32 truncate">{c.label}</span>
          <div className="flex-1 h-1.5 rounded-full bg-black/5 dark:bg-white/5 overflow-hidden">
            <div
              className={`h-full rounded-full ${i === 0 ? "bg-accent" : "bg-slate-400/60"}`}
              style={{ width: `${Math.max(4, (Math.abs(c.predicted_rel_lift) / max) * 100)}%` }}
            />
          </div>
          <span className="text-[10px] tabular-nums text-slate-500 dark:text-slate-400 w-24 text-right">
            {(c.predicted_rel_lift * 100).toFixed(1)}% · rel {c.bandit_reliability?.toFixed(2)}
          </span>
        </div>
      ))}
    </div>
  );
}

function Bubble({ step }: { step: DeliberationStep }) {
  const meta = AGENT[step.agent] ?? { color: "#94a3b8", role: step.role, icon: null };
  const [open, setOpen] = useState(false);
  const hasMore = !!step.detail || (step.data?.candidates?.length ?? 0) > 0;
  return (
    <div className="flex gap-2.5">
      <div
        className="shrink-0 w-7 h-7 rounded-full flex items-center justify-center text-white shadow-sm mt-0.5"
        style={{ background: meta.color }}
        title={`${step.agent} · ${meta.role}`}
      >
        {meta.icon}
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] font-semibold" style={{ color: meta.color }}>{step.agent}</span>
          <span className="text-[9px] uppercase tracking-wide text-slate-400">{meta.role}</span>
          <span className={`w-1.5 h-1.5 rounded-full ${STATUS_DOT[step.status]}`} />
        </div>
        <p className="text-[12px] text-slate-700 dark:text-slate-200 leading-snug mt-0.5">{step.summary}</p>
        {hasMore && (
          <button onClick={() => setOpen((o) => !o)} className="text-[10px] text-accent2 hover:underline mt-0.5">
            {open ? "hide" : "details"}
          </button>
        )}
        {open && (
          <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400 border-l-2 border-slate-200 dark:border-line pl-2">
            {step.detail && <p className="italic leading-snug">{step.detail}</p>}
            <CandidateBars step={step} />
          </div>
        )}
      </div>
    </div>
  );
}

function DecisionThread({ entry, onApprove, onReject, busy }: {
  entry: LedgerEntry; onApprove: (id: number) => void; onReject: (id: number) => void; busy: boolean;
}) {
  const pill = ENTRY_PILL[entry.status] ?? ENTRY_PILL.held;
  const steps = entry.deliberation ?? [];
  return (
    <div className={`rounded-xl border bg-white/70 dark:bg-panel/50 backdrop-blur-sm overflow-hidden transition-all ${
      entry.status === "pending" ? "border-purple-500/50 shadow-lg shadow-purple-500/10" : "border-slate-200 dark:border-line"
    }`}>
      <div className="flex items-center justify-between gap-2 px-4 py-2.5 border-b border-slate-200/70 dark:border-line/70 bg-gradient-to-r from-slate-50 to-transparent dark:from-white/5">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-semibold text-sm text-slate-800 dark:text-slate-100">{entry.first_name}</span>
          <span className="text-[11px] text-slate-400">{entry.segment}</span>
          {entry.occasion_key && (
            <span className="text-[10px] text-accent2 border border-accent2/30 rounded-full px-1.5 truncate">{entry.occasion_key}</span>
          )}
        </div>
        <span className={`text-[9px] font-bold tracking-wide uppercase px-2 py-0.5 rounded-full border shrink-0 ${pill.cls}`}>{pill.label}</span>
      </div>

      <div className="px-4 py-3 space-y-3">
        {steps.length === 0 && <p className="text-xs text-slate-400">No deliberation recorded.</p>}
        {steps.map((s, i) => <Bubble key={i} step={s} />)}
      </div>

      {(entry.intervention_label || entry.actual_rel_lift !== null) && (
        <div className="px-4 py-2 border-t border-slate-200/70 dark:border-line/70 flex items-center justify-between text-[11px] bg-slate-50/60 dark:bg-white/[0.02]">
          <span className="text-slate-500 dark:text-slate-400">
            {entry.intervention_label ?? "no action"}
            {entry.predicted_rel_lift > 0 && <> · pred {pct(entry.predicted_rel_lift)}</>}
          </span>
          {entry.actual_rel_lift !== null && (
            <span className={(entry.error ?? 1) < 0.08 ? "text-accent" : "text-amber-500"}>
              actual {pct(entry.actual_rel_lift)} · err {((entry.error ?? 0) * 100).toFixed(1)}pp
            </span>
          )}
        </div>
      )}

      {entry.status === "pending" && (
        <div className="px-4 py-3 border-t border-purple-500/30 bg-purple-500/[0.04] flex items-center gap-2">
          <span className="text-[11px] text-purple-500 font-medium flex-1">Human approval required before sending</span>
          <button
            disabled={busy}
            onClick={() => onReject(entry.id)}
            className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-md border border-rose-400/40 text-rose-500 hover:bg-rose-500/10 disabled:opacity-50"
          >
            <Close size={13} /> Reject
          </button>
          <button
            disabled={busy}
            onClick={() => onApprove(entry.id)}
            className="flex items-center gap-1 text-xs px-3.5 py-1.5 rounded-md bg-gradient-to-r from-accent to-accent2 text-ink font-semibold shadow hover:shadow-accent/30 disabled:opacity-50"
          >
            <Check size={13} /> Approve & send
          </button>
        </div>
      )}
    </div>
  );
}

export default function AgentRoom() {
  const [entries, setEntries] = useState<LedgerEntry[]>([]);
  const [hitl, setHitl] = useState(false);
  const [busy, setBusy] = useState(false);
  const [onlyPending, setOnlyPending] = useState(false);
  const seen = useRef<Set<number>>(new Set());

  function upsert(entry: LedgerEntry) {
    setEntries((prev) => {
      const idx = prev.findIndex((e) => e.id === entry.id);
      if (idx === -1) return [entry, ...prev].slice(0, 60);
      const next = [...prev];
      next[idx] = entry;
      return next;
    });
  }

  // Pull all currently-pending decisions straight from the HITL queue — these
  // must always be visible even if the fast simulator has pushed them out of
  // the recent-ledger window.
  function syncHitl() {
    getHitlState().then((s) => {
      setHitl(s.enabled);
      s.pending.forEach(upsert);
    });
  }

  useEffect(() => {
    getLedger(40).then((d) => {
      const withTrace = d.entries.filter((e) => (e.deliberation?.length ?? 0) > 0);
      setEntries(withTrace);
      withTrace.forEach((e) => seen.current.add(e.id));
    });
    syncHitl();
    const poll = setInterval(syncHitl, 5000);
    const ws = connectFeed((payload) => {
      if (payload.type === "decision" || payload.type === "resolution") {
        const e: LedgerEntry = payload.entry;
        if ((e.deliberation?.length ?? 0) > 0) upsert(e);
      } else if (payload.type === "backlog") {
        (payload.entries as LedgerEntry[]).filter((e) => (e.deliberation?.length ?? 0) > 0).forEach(upsert);
      }
    });
    return () => { ws.close(); clearInterval(poll); };
  }, []);

  async function onToggle() {
    const r = await toggleHitl();
    setHitl(r.enabled);
  }
  async function onApprove(id: number) {
    setBusy(true);
    try { upsert(await approveDecision(id)); } finally { setBusy(false); }
  }
  async function onReject(id: number) {
    setBusy(true);
    try { upsert(await rejectDecision(id)); } finally { setBusy(false); }
  }

  const pending = useMemo(() => entries.filter((e) => e.status === "pending"), [entries]);
  // Pending decisions float to the top; everything else stays newest-first.
  const ordered = useMemo(() => {
    const rank = (e: LedgerEntry) => (e.status === "pending" ? 0 : 1);
    return [...entries].sort((a, b) => rank(a) - rank(b) || b.id - a.id);
  }, [entries]);
  const shown = onlyPending ? pending : ordered;

  return (
    <div>
      <div className="rounded-xl border border-slate-200 dark:border-line bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 p-4 mb-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-200">The Agent Room</h2>
            <p className="text-[11px] text-slate-400 dark:text-slate-500 mt-0.5 max-w-xl">
              Every autonomous decision, shown as a transcript between the specialist agents — Orchestrator routes,
              Strategist reasons over causal uplift, Guardrail enforces policy, Execution drafts, Critic proves it.
            </p>
          </div>
          <div className="flex items-center gap-4">
            <div className="flex items-center gap-2">
              <span className="text-[11px] text-slate-500 dark:text-slate-400">Human-in-the-loop</span>
              <button
                onClick={onToggle}
                className={`relative w-11 h-6 rounded-full transition-colors ${hitl ? "bg-purple-500" : "bg-slate-300 dark:bg-line"}`}
                title="When ON, every action waits for your approval before sending"
              >
                <span className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${hitl ? "translate-x-5" : ""}`} />
              </button>
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 mt-3">
          {Object.entries(AGENT).map(([name, m]) => (
            <span key={name} className="flex items-center gap-1.5 text-[10px] text-slate-500 dark:text-slate-400 border border-slate-200 dark:border-line rounded-full pl-1 pr-2 py-0.5">
              <span className="w-4 h-4 rounded-full flex items-center justify-center text-white" style={{ background: m.color }}>{m.icon}</span>
              {name}
            </span>
          ))}
          <button
            onClick={() => setOnlyPending((v) => !v)}
            className={`ml-auto text-[11px] px-2.5 py-1 rounded-full border ${onlyPending ? "border-purple-500 text-purple-500" : "border-slate-300 dark:border-line text-slate-500"}`}
          >
            {onlyPending ? "Showing pending only" : `Pending queue (${pending.length})`}
          </button>
        </div>
      </div>

      {hitl && pending.length === 0 && (
        <div className="text-[12px] text-purple-500 border border-purple-500/30 bg-purple-500/[0.04] rounded-lg px-3 py-2 mb-3">
          Human-in-the-loop is ON for the demo personas. To create an action awaiting approval, go to the Shop tab,
          add something to the cart as the selected persona and leave it — the agent will draft an intervention and
          park it here. (The synthetic background population keeps flowing autonomously in the Live Feed.)
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        {shown.map((e) => (
          <DecisionThread key={e.id} entry={e} onApprove={onApprove} onReject={onReject} busy={busy} />
        ))}
        {shown.length === 0 && (
          <p className="text-sm text-slate-500">Waiting for the agents to deliberate on the first decision…</p>
        )}
      </div>
    </div>
  );
}
