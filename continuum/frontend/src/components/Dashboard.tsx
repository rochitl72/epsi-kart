import { ReactNode, useState } from "react";
import { Meta } from "../api";
import MissionControl from "./MissionControl";
import TimeMachine from "./TimeMachine";
import OccasionRadar from "./OccasionRadar";
import CRMPanel from "./CRMPanel";
import BanditPanel from "./BanditPanel";
import AgentRoom from "./AgentRoom";
import { Bolt, Dice, Mail, Pulse, Radar } from "./Icons";

type InnerTab = "feed" | "room" | "occasions" | "crm" | "bandit";

export default function Dashboard({ meta }: { meta: Meta | null }) {
  const [tab, setTab] = useState<InnerTab>("feed");
  const [refreshKey, setRefreshKey] = useState(0);

  return (
    <div>
      <TimeMachine onChanged={() => setRefreshKey((k) => k + 1)} />

      <div className="flex flex-wrap gap-1.5 mb-5 p-1 bg-white dark:bg-panel/60 border border-slate-200 dark:border-line rounded-xl w-fit">
        {([
          ["feed", <Bolt key="b" size={14} />, "Live Agent Feed"],
          ["room", <Pulse key="p" size={14} />, "Agent Room"],
          ["occasions", <Radar key="r" size={14} />, "Occasion & Trend Radar"],
          ["crm", <Mail key="m" size={14} />, "CRM Campaigns"],
          ["bandit", <Dice key="d" size={14} />, "Bandit & Trust"],
        ] as [InnerTab, ReactNode, string][]).map(([key, icon, label]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`text-sm px-3.5 py-2 rounded-lg flex items-center gap-1.5 transition-all ${
              tab === key
                ? "bg-gradient-to-r from-accent2/25 to-accent/15 text-slate-800 dark:text-slate-100 shadow-inner"
                : "text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 hover:bg-black/5 dark:hover:bg-white/5"
            }`}
          >
            {icon} {label}
          </button>
        ))}
      </div>

      {tab === "feed" && <MissionControl meta={meta} refreshKey={refreshKey} />}
      {tab === "room" && <AgentRoom />}
      {tab === "occasions" && <OccasionRadar refreshKey={refreshKey} />}
      {tab === "crm" && <CRMPanel refreshKey={refreshKey} />}
      {tab === "bandit" && <BanditPanel refreshKey={refreshKey} />}
    </div>
  );
}
