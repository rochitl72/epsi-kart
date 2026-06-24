import { useEffect, useState } from "react";
import { ForecastItem, OccasionLite, TrendItem, getForecast, getOccasionsActive, getTrends } from "../api";
import { TrendDown, TrendFlat, TrendUp } from "./Icons";

const DIRECTION_ICON: Record<string, JSX.Element> = { rising: <TrendUp size={14} />, falling: <TrendDown size={14} />, flat: <TrendFlat size={14} /> };
const DIRECTION_COLOR: Record<string, string> = { rising: "text-accent", falling: "text-amber-500 dark:text-amber-400", flat: "text-slate-500" };

export default function OccasionRadar({ refreshKey }: { refreshKey: number }) {
  const [active, setActive] = useState<OccasionLite[]>([]);
  const [trending, setTrending] = useState<TrendItem[]>([]);
  const [forecastList, setForecastList] = useState<ForecastItem[]>([]);

  useEffect(() => {
    getOccasionsActive().then((d) => setActive(d.active));
    getTrends().then((d) => setTrending(d.trending));
    getForecast().then((d) => setForecastList(d.rising));
  }, [refreshKey]);

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      <div className="border border-slate-200 dark:border-line rounded-lg p-4 bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 shadow-sm">
        <h3 className="text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-3">Active occasions (virtual clock)</h3>
        <div className="space-y-2">
          {active.length === 0 && <p className="text-sm text-slate-500">Nothing active for this date.</p>}
          {active.map((o) => (
            <div key={o.key} className="border border-slate-200 dark:border-line rounded-md p-2.5">
              <p className="text-sm font-medium text-slate-800 dark:text-slate-100">{o.label} <span className="text-[10px] text-slate-400 dark:text-slate-500 uppercase">{o.kind}</span></p>
              <p className="text-xs text-accent2">{o.theme}</p>
              <div className="flex flex-wrap gap-1 mt-1">
                {(o.tags ?? []).map((t) => (
                  <span key={t} className="text-[10px] border border-slate-200 dark:border-line rounded-full px-1.5 py-0.5 text-slate-500 dark:text-slate-500">#{t}</span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="border border-slate-200 dark:border-line rounded-lg p-4 bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 shadow-sm">
        <h3 className="text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-3">Trending now (tag engagement × occasion boost)</h3>
        <div className="space-y-2">
          {trending.map((t) => (
            <div key={t.tag} className="flex items-center justify-between text-sm">
              <span className="text-slate-600 dark:text-slate-300">#{t.tag}</span>
              <div className="flex items-center gap-2">
                <span className="text-slate-500 text-xs">{t.products.map((p) => p.emoji).join(" ")}</span>
                <span className="text-accent font-medium text-xs">{t.score}</span>
              </div>
            </div>
          ))}
          {trending.length === 0 && <p className="text-sm text-slate-500">No signal yet.</p>}
        </div>
      </div>

      <div className="border border-slate-200 dark:border-line rounded-lg p-4 bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 shadow-sm md:col-span-2">
        <h3 className="text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-1">Trend forecast (7-day projection)</h3>
        <p className="text-[11px] text-slate-400 dark:text-slate-500 mb-3">
          A linear-trend fit over 30 days of (synthetic) engagement history per tag — the difference between
          "popular right now" and "about to spike." Feeds the Supervisor's forecast_trend tool too.
        </p>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          {forecastList.map((f) => (
            <div key={f.tag} className="border border-slate-200/70 dark:border-line/70 rounded-md p-2">
              <p className="text-xs text-slate-600 dark:text-slate-300">#{f.tag}</p>
              <p className={`text-sm font-semibold flex items-center gap-1 ${DIRECTION_COLOR[f.direction]}`}>
                {DIRECTION_ICON[f.direction]} {f.direction} <span className="text-slate-400 dark:text-slate-500 font-normal">({f.current} → {f.forecast_7d})</span>
              </p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
