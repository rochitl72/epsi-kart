import { useEffect, useState } from "react";
import { QuickJump, getClock, getQuickJumps, resetClock, setClock } from "../api";
import { Activity, Flag, Gift, Heart, Leaf, PartyStar } from "./Icons";

const KIND_COLOR: Record<string, string> = {
  festival: "#f59e0b", national: "#ef4444", sport: "#3b82f6",
  wedding: "#ec4899", season: "#10b981", party: "#a855f7",
};
const KIND_ICON: Record<string, JSX.Element> = {
  festival: <Gift size={12} />, national: <Flag size={12} />, sport: <Activity size={12} />,
  wedding: <Heart size={12} />, season: <Leaf size={12} />, party: <PartyStar size={12} />,
};

export default function TimeMachine({ onChanged }: { onChanged: () => void }) {
  const [now, setNow] = useState<string>("");
  const [active, setActive] = useState<{ key: string; label: string; theme: string; kind?: string }[]>([]);
  const [frozen, setFrozen] = useState(false);
  const [jumps, setJumps] = useState<QuickJump[]>([]);
  const [draft, setDraft] = useState("");

  function refresh() {
    getClock().then((c) => {
      setNow(c.now);
      setActive(c.active_occasions);
      setFrozen(c.frozen);
      setDraft(c.now.slice(0, 16));
    });
    getQuickJumps().then((d) => setJumps(d.targets));
  }

  useEffect(() => { refresh(); }, []);

  async function apply(iso: string) {
    await setClock(iso);
    refresh();
    onChanged();
  }

  async function reset() {
    await resetClock();
    refresh();
    onChanged();
  }

  return (
    <div className="rounded-xl mb-4 overflow-hidden border border-accent2/30 relative">
      <div className="absolute inset-0 bg-gradient-to-br from-accent2/10 via-white to-accent/5 dark:from-accent2/15 dark:via-panel dark:to-accent/10" />
      <div className="relative p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-xs uppercase tracking-wide text-accent2 mb-1 flex items-center gap-1.5">
              <span className="inline-block w-1.5 h-1.5 rounded-full bg-accent2 animate-pulse" /> Time Machine
            </h3>
            <p className="text-base">
              <span className="font-bold text-slate-800 dark:text-slate-100">{now ? new Date(now).toLocaleString() : "…"}</span>
              {frozen && <span className="text-[11px] text-amber-600 dark:text-amber-400 ml-2 border border-amber-400/30 rounded-full px-2 py-0.5">frozen — not real time</span>}
            </p>
            {active.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mt-2">
                {active.map((o) => {
                  const color = KIND_COLOR[o.kind ?? ""] ?? "#7c83fb";
                  return (
                    <span key={o.key} className="text-[11px] rounded-full px-2.5 py-1 border flex items-center gap-1" style={{ borderColor: `${color}55`, color, background: `${color}15` }}>
                      {KIND_ICON[o.kind ?? ""] ?? null} {o.label}
                    </span>
                  );
                })}
              </div>
            )}
          </div>
          <div className="flex items-center gap-2">
            <input
              type="datetime-local"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              className="bg-white dark:bg-ink/80 border border-slate-300 dark:border-line rounded-md px-2 py-1.5 text-sm text-slate-800 dark:text-slate-100"
            />
            <button onClick={() => apply(draft)} className="text-xs px-3.5 py-1.5 rounded-md bg-gradient-to-r from-accent to-accent2 text-ink font-semibold shadow-lg shadow-accent/20 hover:shadow-accent/40 transition-shadow">
              Jump
            </button>
            <button onClick={reset} className="text-xs px-3 py-1.5 rounded-md border border-slate-300 dark:border-line text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">
              Reset to real time
            </button>
          </div>
        </div>
        <div className="flex flex-wrap gap-1.5 mt-3">
          {jumps.map((j) => {
            const color = KIND_COLOR[j.kind ?? ""] ?? "#7c83fb";
            return (
              <button
                key={j.key}
                onClick={() => apply(`${j.date}T10:00`)}
                className="text-[11px] border rounded-full px-2.5 py-1 text-slate-600 dark:text-slate-300 hover:scale-105 transition-transform flex items-center gap-1"
                style={{ borderColor: "rgba(120,120,120,0.2)" }}
                title={j.theme}
                onMouseEnter={(e) => (e.currentTarget.style.borderColor = `${color}88`)}
                onMouseLeave={(e) => (e.currentTarget.style.borderColor = "rgba(120,120,120,0.2)")}
              >
                <span style={{ color }}>{KIND_ICON[j.kind ?? ""] ?? null}</span>
                {j.label} · {new Date(j.date).toLocaleDateString(undefined, { month: "short", day: "numeric" })}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
