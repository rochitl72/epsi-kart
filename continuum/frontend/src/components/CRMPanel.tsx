import { useEffect, useState } from "react";
import { Campaign, getCampaigns, scheduleCampaign } from "../api";

export default function CRMPanel({ refreshKey }: { refreshKey: number }) {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);

  function refresh() {
    getCampaigns().then((d) => setCampaigns(d.campaigns));
  }

  useEffect(() => { refresh(); }, [refreshKey]);

  async function schedule(key: string) {
    await scheduleCampaign(key);
    refresh();
  }

  return (
    <div className="space-y-3">
      <p className="text-[11px] text-slate-400 dark:text-slate-500">
        One auto-drafted campaign per occasion currently active on the Time Machine's date — move the date and this
        list changes. Copy is written live by Groq.
      </p>
      {campaigns.length === 0 && <p className="text-sm text-slate-500">No occasion is active for the current date.</p>}
      {campaigns.map((c) => (
        <div key={c.key} className="border border-slate-200 dark:border-line rounded-lg p-3.5 bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 shadow-sm hover:shadow-md transition-shadow">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">{c.label} <span className="text-[10px] text-slate-400 dark:text-slate-500 uppercase">{c.kind}</span></p>
              <p className="text-xs text-accent2">{c.theme}</p>
            </div>
            <span className={`text-[10px] uppercase font-semibold px-2 py-0.5 rounded-full border ${
              c.status === "sent" ? "border-accent text-accent" : c.status === "scheduled" ? "border-accent2 text-accent2" : "border-slate-400 text-slate-500 dark:border-slate-500 dark:text-slate-400"
            }`}>
              {c.status}
            </span>
          </div>
          <p className="text-xs text-slate-600 dark:text-slate-300 mt-2 whitespace-pre-line border-l-2 border-slate-200 dark:border-line pl-2">{c.copy}</p>
          <div className="flex items-center justify-between mt-2 text-xs text-slate-500 dark:text-slate-500">
            <span>Audience ≈ {c.audience_estimate.toLocaleString()} · target {c.segment_label}</span>
            <span>{c.hero_products.map((p) => p.emoji).join(" ")}</span>
          </div>
          <div className="flex items-center justify-between mt-2">
            <span className="text-[11px] text-slate-400 dark:text-slate-500">Scheduled for {new Date(c.scheduled_for).toLocaleDateString()}</span>
            {c.status === "draft" && (
              <button onClick={() => schedule(c.key)} className="text-[11px] px-2.5 py-1 rounded-md bg-accent text-ink font-medium">
                Schedule
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
