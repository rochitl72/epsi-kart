import { ReactNode, useEffect, useState } from "react";
import { Meta, Persona, getDemoPersonas, getMeta } from "./api";
import Shop from "./components/Shop";
import WhatsAppSkin from "./components/WhatsAppSkin";
import Mail from "./components/Mail";
import Dashboard from "./components/Dashboard";
import AgentOps from "./components/AgentOps";
import PersonaContext from "./components/PersonaContext";
import { MailMark, WhatsAppMark } from "./components/BrandMarks";
import { Bag, Gauge, Moon, Puzzle, Sun } from "./components/Icons";
import { useTheme } from "./ThemeContext";

type Tab = "shop" | "whatsapp" | "mail" | "dashboard" | "agentops";

export const LANGUAGES = [
  { code: "en-IN", label: "English" },
  { code: "hi-IN", label: "हिन्दी" },
  { code: "ta-IN", label: "தமிழ்" },
  { code: "te-IN", label: "తెలుగు" },
  { code: "kn-IN", label: "ಕನ್ನಡ" },
  { code: "mr-IN", label: "मराठी" },
  { code: "bn-IN", label: "বাংলা" },
  { code: "gu-IN", label: "ગુજરાતી" },
  { code: "ml-IN", label: "മലയാളം" },
  { code: "pa-IN", label: "ਪੰਜਾਬੀ" },
];

/** Compact language selector used in every tab */
export function LangPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      title="Display / reply language"
      className="bg-white dark:bg-panel border border-slate-300 dark:border-line rounded-md text-xs px-2 py-1 text-slate-700 dark:text-slate-200"
    >
      {LANGUAGES.map((l) => (
        <option key={l.code} value={l.code}>{l.label}</option>
      ))}
    </select>
  );
}

export default function App() {
  const [tab, setTab] = useState<Tab>("shop");
  const [meta, setMeta] = useState<Meta | null>(null);
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [personaId, setPersonaId] = useState<string>("");
  const [displayLang, setDisplayLang] = useState<string>("en-IN");
  const { theme, toggle } = useTheme();

  useEffect(() => {
    getMeta().then(setMeta);
    getDemoPersonas().then((d) => {
      setPersonas(d.personas);
      if (d.personas.length) {
        setPersonaId(d.personas[0].customer_id);
        // Auto-set language to first persona's preferred language
        const first = d.personas[0] as any;
        if (first.preferred_language) setDisplayLang(first.preferred_language);
      }
    });
  }, []);

  // When persona changes, switch display language to their preferred language
  function handlePersonaChange(id: string) {
    setPersonaId(id);
    const p = personas.find((x) => x.customer_id === id) as any;
    if (p?.preferred_language) setDisplayLang(p.preferred_language);
  }

  const persona = personas.find((p) => p.customer_id === personaId) as any;
  const personaLabel = persona
    ? `${persona.first_name} · ${persona.segment_label}${persona.city ? ` · ${persona.city}` : ""}`
    : "…";

  return (
    <div className="min-h-screen bg-white dark:bg-ink text-slate-800 dark:text-slate-100 transition-colors">
      {/* Chrome-style top tab bar */}
      <div className="bg-slate-100 dark:bg-[#0d1220] border-b border-slate-200 dark:border-line px-3 pt-2 flex items-end gap-1">
        {([
          ["shop",      <Bag key="bag" size={15} />,        "Epsi Kart — Shop"],
          ["whatsapp",  <WhatsAppMark key="wa" size={16} />, "Epsi Kart — WhatsApp"],
          ["mail",      <MailMark key="ml" size={16} />,     "Mail — Support"],
          ["dashboard", <Gauge key="ga" size={15} />,        "Foresight — Dashboard"],
          ["agentops",  <Puzzle key="pz" size={15} />,       "Agent Ops"],
        ] as [Tab, ReactNode, string][]).map(([key, icon, label]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`text-sm px-4 py-2.5 rounded-t-lg border-t border-l border-r transition flex items-center gap-1.5 ${
              tab === key
                ? "bg-white dark:bg-ink border-slate-200 dark:border-line text-slate-800 dark:text-slate-100 relative top-px"
                : "bg-slate-50 dark:bg-[#0a0e1a] border-transparent text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
            }`}
          >
            {icon} {label}
          </button>
        ))}
        <div className="flex-1" />
        <div className="flex items-center gap-3 pb-2 pr-1">
          <button
            onClick={toggle}
            title={theme === "dark" ? "Switch to light" : "Switch to dark"}
            className="w-8 h-8 flex items-center justify-center rounded-full border border-slate-300 dark:border-line text-slate-500 dark:text-slate-400 hover:text-accent2 hover:border-accent2/50 transition"
          >
            {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
          </button>
          {/* Global language picker */}
          <LangPicker value={displayLang} onChange={setDisplayLang} />
          {/* Global customer switcher */}
          <span className="text-[11px] text-slate-500">Viewing as</span>
          <select
            value={personaId}
            onChange={(e) => handlePersonaChange(e.target.value)}
            className="bg-white dark:bg-panel border border-slate-300 dark:border-line rounded-md text-xs px-2 py-1 text-slate-700 dark:text-slate-200 max-w-[200px]"
          >
            {personas.map((p: any) => (
              <option key={p.customer_id} value={p.customer_id}>
                {p.first_name} · {p.segment_label}{p.city ? ` · ${p.city}` : ""}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="px-6 py-5 max-w-[1400px] mx-auto space-y-4">
        {persona && tab !== "dashboard" && tab !== "agentops" && (
          <PersonaContext persona={persona} compact />
        )}
        {tab === "shop"      && personaId && <Shop      key={personaId} customerId={personaId} persona={persona} customerLabel={personaLabel} displayLang={displayLang} onLangChange={setDisplayLang} />}
        {tab === "whatsapp"  && personaId && <WhatsAppSkin key={personaId} customerId={personaId} persona={persona} customerLabel={personaLabel} displayLang={displayLang} onLangChange={setDisplayLang} />}
        {tab === "mail"      && personaId && <Mail       key={personaId} customerId={personaId} persona={persona} customerLabel={personaLabel} displayLang={displayLang} onLangChange={setDisplayLang} />}
        {tab === "dashboard" &&              <Dashboard  meta={meta} />}
        {tab === "agentops"  &&              <AgentOps />}
      </div>
    </div>
  );
}
