import { useEffect, useState } from "react";
import {
  Calibration, LedgerEntry, Meta, OccasionLite, connectFeed, getCalibration, getClock, getExplain, getLedger,
  simPause, simSpeed, simStart,
} from "../api";
import { Donut, HBar, Sparkline } from "./Charts";
import { Bolt, Check, Mail, Megaphone, MessageSquare, Rupee, Smartphone, StopCircle, Target, TrendUp } from "./Icons";

function pct(x: number | null | undefined) {
  if (x === null || x === undefined) return "—";
  return `${(x * 100).toFixed(1)}%`;
}
function usd(x: number | null | undefined) {
  if (x === null || x === undefined) return "—";
  return `₹${x.toFixed(2)}`;
}

const CHANNEL_ICON: Record<string, JSX.Element> = {
  email: <Mail size={14} />, sms: <MessageSquare size={14} />, app_push: <Smartphone size={14} />, paid_social: <Megaphone size={14} />,
};

const STATUS_STYLE: Record<string, { border: string; pill: string; label: string }> = {
  acted: { border: "border-l-accent2", pill: "bg-accent2/15 text-accent2 border-accent2/40", label: "ACTED · awaiting proof" },
  held: { border: "border-l-slate-400 dark:border-l-slate-600", pill: "bg-slate-500/10 text-slate-500 dark:text-slate-400 border-slate-400/30 dark:border-slate-500/30", label: "HELD" },
  proven: { border: "border-l-accent", pill: "bg-accent/15 text-accent border-accent/40", label: "PROVEN" },
  pending: { border: "border-l-purple-500", pill: "bg-purple-500/15 text-purple-500 border-purple-500/40", label: "AWAITING APPROVAL" },
  rejected: { border: "border-l-rose-500", pill: "bg-rose-500/10 text-rose-500 border-rose-500/30", label: "REJECTED" },
};

function EntryRow({ e }: { e: LedgerEntry }) {
  const isHold = e.status === "held";
  const error = e.error;
  const errOk = error !== null && error !== undefined && error < 0.08;
  const [explain, setExplain] = useState<{ factors: Record<string, any>; narrative: string; source: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const style = STATUS_STYLE[e.status];

  async function toggleExplain() {
    if (explain) { setExplain(null); return; }
    setLoading(true);
    const res = await getExplain(e.id);
    setExplain(res);
    setLoading(false);
  }

  return (
    <div className={`border border-slate-200 dark:border-line ${style.border} border-l-[3px] rounded-lg p-3.5 bg-gradient-to-br from-white to-slate-50 dark:from-panel/80 dark:to-panel/40 backdrop-blur-sm hover:shadow-md dark:hover:from-panel dark:hover:to-panel/60 transition-all`}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-medium text-slate-800 dark:text-slate-100">{e.first_name}</span>
          <span className="text-xs text-slate-500 dark:text-slate-500">{e.segment}</span>
          <span className={`text-[10px] font-semibold tracking-wide uppercase px-2 py-0.5 rounded-full border ${style.pill}`}>{style.label}</span>
          {e.occasion_key && <span className="text-[10px] text-accent2 border border-accent2/30 rounded-full px-1.5">{e.occasion_key}</span>}
        </div>
        <div className="flex items-center gap-2">
          {e.channel && <span className="text-slate-400 dark:text-slate-500" title={e.channel}>{CHANNEL_ICON[e.channel]}</span>}
          <button onClick={toggleExplain} className="text-[10px] text-accent2 border border-accent2/30 rounded-full px-2 py-0.5 hover:bg-accent2/10">
            {loading ? "…" : explain ? "hide" : "explain"}
          </button>
        </div>
      </div>

      {isHold ? (
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-1.5">{e.reason}</p>
      ) : (
        <>
          <p className="text-sm text-slate-700 dark:text-slate-200 mt-1.5">
            <span className="text-accent2 font-medium">{e.intervention_label}</span> · predicted{" "}
            <span className="font-semibold">{pct(e.predicted_rel_lift)}</span> lift · {usd(e.predicted_revenue)} rev ·
            cost {usd(e.cost)}
            {e.product_name && <span className="text-slate-500 dark:text-slate-500"> · re: {e.product_name}</span>}
          </p>
          {e.message && (
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 italic border-l-2 border-slate-200 dark:border-line pl-2">
              "{e.message}" <span className="text-slate-400 dark:text-slate-600">({e.message_source})</span>
            </p>
          )}
          <div className="mt-2">
            {e.actual_rel_lift === null ? (
              <span className="text-xs text-slate-500 dark:text-slate-500">resolving…</span>
            ) : (
              <div>
                <div className="flex items-center justify-between text-[11px] mb-1">
                  <span className="text-slate-500 dark:text-slate-500">predicted {pct(e.predicted_rel_lift)}</span>
                  <span className={errOk ? "text-accent" : "text-amber-500 dark:text-amber-400"}>
                    actual {pct(e.actual_rel_lift)} · error {((error ?? 0) * 100).toFixed(1)}pp {errOk ? "(on target)" : "(correcting)"}
                  </span>
                </div>
                <div className="h-1.5 rounded-full bg-black/5 dark:bg-white/5 relative overflow-hidden">
                  <div
                    className="absolute top-0 h-full w-0.5 bg-slate-400"
                    style={{ left: `${Math.min(100, Math.max(0, (e.predicted_rel_lift ?? 0) * 150))}%` }}
                  />
                  <div
                    className={`h-full rounded-full ${errOk ? "bg-accent" : "bg-amber-400"}`}
                    style={{ width: `${Math.min(100, Math.max(0, (e.actual_rel_lift ?? 0) * 150))}%` }}
                  />
                </div>
              </div>
            )}
          </div>
        </>
      )}

      {explain && (
        <div className="mt-2.5 pt-2.5 border-t border-slate-200 dark:border-line">
          <p className="text-xs text-slate-600 dark:text-slate-300 mb-2">{explain.narrative} <span className="text-slate-400 dark:text-slate-600">({explain.source})</span></p>
          <div className="grid grid-cols-2 gap-1 text-[11px]">
            {Object.entries(explain.factors).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-2 border border-slate-200/70 dark:border-line/60 rounded px-1.5 py-0.5">
                <span className="text-slate-500 dark:text-slate-500">{k.replace(/_/g, " ")}</span>
                <span className="text-slate-700 dark:text-slate-300">{String(v)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function KPICard({ icon, label, value, sub, accent, sparkValues }: {
  icon: JSX.Element; label: string; value: string; sub?: string; accent: string; sparkValues?: number[];
}) {
  return (
    <div className="rounded-xl border border-slate-200 dark:border-line bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 p-3.5 relative overflow-hidden">
      <div className="absolute -top-6 -right-6 w-20 h-20 rounded-full opacity-20" style={{ background: `radial-gradient(circle, ${accent}, transparent 70%)` }} />
      <div className="flex items-center justify-between">
        <span style={{ color: accent }}>{icon}</span>
        {sparkValues && sparkValues.length > 1 && <Sparkline values={sparkValues} width={64} height={24} color={accent} />}
      </div>
      <p className="text-2xl font-bold text-slate-800 dark:text-slate-100 mt-2 leading-none">{value}</p>
      <p className="text-[11px] text-slate-500 dark:text-slate-500 mt-1">{label}</p>
      {sub && <p className="text-[10px] mt-0.5" style={{ color: accent }}>{sub}</p>}
    </div>
  );
}

export default function MissionControl({ meta, refreshKey = 0 }: { meta: Meta | null; refreshKey?: number }) {
  const [entries, setEntries] = useState<LedgerEntry[]>([]);
  const [cal, setCal] = useState<Calibration | null>(null);
  const [running, setRunning] = useState(true);
  const [speed, setSpeedState] = useState(4);
  const [clock, setClock] = useState<{ now: string; active: OccasionLite[] } | null>(null);

  // React to Time Machine jumps: re-pull the ledger snapshot + the clock's
  // active occasions so the feed visibly reflects the new "now".
  useEffect(() => {
    getClock().then((c) => setClock({ now: c.now, active: c.active_occasions }));
    getLedger(60).then((d) => { setEntries(d.entries); setCal(d.calibration); });
    getCalibration().then(setCal);
  }, [refreshKey]);

  useEffect(() => {
    getLedger(60).then((d) => {
      setEntries(d.entries);
      setCal(d.calibration);
    });
    const ws = connectFeed((payload) => {
      if (payload.type === "backlog") {
        setEntries(payload.entries);
        setCal((prev) => ({ ...(prev ?? {}), ...payload.calibration }));
        getCalibration().then(setCal);
      } else if (payload.type === "decision") {
        setEntries((prev) => [payload.entry, ...prev].slice(0, 80));
        getCalibration().then(setCal);
      } else if (payload.type === "resolution") {
        setEntries((prev) => prev.map((e) => (e.id === payload.entry.id ? payload.entry : e)));
        setCal((prev) => (prev ? { ...prev, ...payload.calibration } : payload.calibration));
      }
    });
    const poll = setInterval(() => getCalibration().then(setCal), 6000);
    return () => { ws.close(); clearInterval(poll); };
  }, []);

  const resolvedErrors = entries
    .filter((e) => e.error !== null && e.error !== undefined)
    .slice(0, 20)
    .reverse()
    .map((e) => (e.error as number) * 100);

  const acted = cal?.acted ?? 0;
  const held = cal?.held ?? 0;
  const pending = cal?.pending ?? 0;

  return (
    <div>
      {clock && (
        <div className="flex flex-wrap items-center gap-2 mb-4 text-xs">
          <span className="text-slate-500 dark:text-slate-400">
            Agents are reasoning as of{" "}
            <span className="font-semibold text-slate-700 dark:text-slate-200">{new Date(clock.now).toLocaleString()}</span>
          </span>
          {clock.active.length > 0 ? (
            <span className="flex flex-wrap gap-1.5">
              {clock.active.map((o) => (
                <span key={o.key} className="text-[11px] rounded-full px-2 py-0.5 border border-accent2/40 text-accent2 bg-accent2/10">
                  {o.label}
                </span>
              ))}
            </span>
          ) : (
            <span className="text-[11px] text-slate-400">no active occasion — jump the Time Machine to see context shift</span>
          )}
          {pending > 0 && (
            <span className="ml-auto text-[11px] rounded-full px-2 py-0.5 border border-purple-500/40 text-purple-500 bg-purple-500/10 animate-pulse">
              {pending} awaiting approval — see Agent Room
            </span>
          )}
        </div>
      )}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-4">
        <KPICard icon={<Bolt size={18} />} label="Acted" value={String(acted)} accent="#7c83fb" />
        <KPICard icon={<StopCircle size={18} />} label="Held (guardrail/threshold)" value={String(held)} accent="#64748b" />
        <KPICard icon={<Target size={18} />} label="Calibration error" value={cal?.mae != null ? `${(cal.mae * 100).toFixed(1)}pp` : "—"}
          accent="#f59e0b" sparkValues={resolvedErrors} sub={resolvedErrors.length > 1 ? "rolling, last 20" : undefined} />
        <KPICard icon={<Rupee size={18} />} label="Spend so far" value={usd(cal?.total_spent)} accent="#34e0a1" />
        <KPICard icon={<TrendUp size={18} />} label="Projected revenue" value={usd(cal?.total_projected_revenue)} accent="#34e0a1" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-4">
        <div>
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Live agent feed</h2>
            <div className="flex items-center gap-2">
              <button
                onClick={async () => { if (running) { await simPause(); setRunning(false); } else { await simStart(); setRunning(true); } }}
                className="text-xs px-3 py-1.5 rounded-md border border-slate-300 dark:border-line bg-white dark:bg-panel hover:bg-slate-50 dark:hover:bg-line transition"
              >
                {running ? "Pause" : "Resume"}
              </button>
              {[2, 4, 8].map((s) => (
                <button
                  key={s}
                  onClick={async () => { await simSpeed(s); setSpeedState(s); }}
                  className={`text-xs px-2.5 py-1.5 rounded-md border ${speed === s ? "border-accent text-accent" : "border-slate-300 dark:border-line text-slate-500 dark:text-slate-400"}`}
                >
                  {s}x
                </button>
              ))}
            </div>
          </div>
          <div className="space-y-2.5 max-h-[70vh] overflow-y-auto pr-1">
            {entries.map((e) => (
              <EntryRow key={e.id} e={e} />
            ))}
            {entries.length === 0 && <p className="text-sm text-slate-500">Waiting for the first event…</p>}
          </div>
        </div>

        <div className="space-y-3">
          <div className="rounded-xl border border-slate-200 dark:border-line bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 p-4 flex items-center gap-4">
            <Donut
              segments={[
                { label: "Acted", value: acted, color: "#7c83fb" },
                { label: "Held", value: held, color: "#94a3b8" },
              ]}
              centerLabel={String(acted + held)} centerSub="decisions"
            />
            <div className="space-y-1.5 text-xs">
              <div className="flex items-center gap-1.5 text-slate-600 dark:text-slate-300"><span className="w-2.5 h-2.5 rounded-full bg-accent2" /> Acted <span className="text-slate-400 dark:text-slate-500">({acted})</span></div>
              <div className="flex items-center gap-1.5 text-slate-600 dark:text-slate-300"><span className="w-2.5 h-2.5 rounded-full bg-slate-400 dark:bg-slate-600" /> Held <span className="text-slate-400 dark:text-slate-500">({held})</span></div>
              <p className="text-[10px] text-slate-400 dark:text-slate-500 pt-1">share of decisions the agent chose to act on vs. suppress</p>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-line bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 p-4">
            <h3 className="text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-1">Self-correction (live policy)</h3>
            <p className="text-[11px] text-slate-400 dark:text-slate-500 mb-3">
              Multiplier on each intervention's predicted lift, nudged by every resolved outcome — 1.00× is neutral.
            </p>
            <div className="space-y-2.5">
              {cal?.correction_factors && Object.entries(cal.correction_factors).map(([k, v]) => (
                <HBar key={k} label={meta?.interventions.find((i) => i.key === k)?.label ?? k} value={v} max={2} color="#7c83fb" suffix="×" />
              ))}
              {!cal?.correction_factors && <p className="text-xs text-slate-500">Waiting for the first resolved outcome…</p>}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-line bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 p-4">
            <h3 className="text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2">Guardrails active</h3>
            <ul className="text-xs text-slate-600 dark:text-slate-300 space-y-1.5">
              <li className="flex items-center gap-1.5"><Check size={13} className="text-accent" /> Max {meta?.guardrails.max_actions_per_day} actions / customer</li>
              <li className="flex items-center gap-1.5"><Check size={13} className="text-accent" /> ₹{meta?.guardrails.daily_budget_usd} daily budget cap</li>
              <li className="flex items-center gap-1.5"><Check size={13} className="text-accent" /> Hold below {((meta?.guardrails.min_rel_lift_to_act ?? 0) * 100).toFixed(0)}% predicted lift</li>
              <li className="flex items-center gap-1.5"><Check size={13} className="text-accent" /> Brand-safety filter on drafted copy</li>
            </ul>
            <p className="text-[11px] text-slate-400 dark:text-slate-500 mt-3 pt-2 border-t border-slate-200 dark:border-line">LLM mode: <span className="text-accent2">{meta?.llm_mode}</span></p>
          </div>
        </div>
      </div>
    </div>
  );
}
