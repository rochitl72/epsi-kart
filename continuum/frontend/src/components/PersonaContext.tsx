import { useEffect, useState } from "react";
import { Mem0Memory, Persona, getContext, getMemories } from "../api";
import { LANGUAGES } from "../App";

type ContextPack = {
  summary?: string;
  source?: string;
  taste_tags?: string[];
  cart?: { name: string }[];
  wishlist?: { name: string }[];
};

/** Live persona profile + mem0 facts — refreshes when customerId changes. */
export default function PersonaContext({ persona, compact = false }: { persona: Persona; compact?: boolean }) {
  const [ctx, setCtx] = useState<ContextPack | null>(null);
  const [memories, setMemories] = useState<Mem0Memory[]>([]);

  useEffect(() => {
    if (!persona?.customer_id) return;
    getContext(persona.customer_id).then(setCtx);
    getMemories(persona.customer_id).then((d) => setMemories(d.memories ?? []));
  }, [persona?.customer_id]);

  const langLabel = LANGUAGES.find((l) => l.code === persona.preferred_language)?.label ?? "English";
  const tags = persona.preferred_tags?.split(",").filter(Boolean) ?? ctx?.taste_tags ?? [];

  if (compact) {
    return (
      <div className="text-[11px] text-slate-500 dark:text-slate-400 border border-slate-200 dark:border-line rounded-lg px-3 py-2 bg-slate-50/80 dark:bg-panel/40">
        <span className="font-medium text-slate-700 dark:text-slate-200">{persona.first_name}</span>
        {" · "}{persona.segment_label}{persona.city ? ` · ${persona.city}` : ""}
        {" · "}{langLabel}
        {tags.length > 0 && <span className="ml-1">· likes {tags.slice(0, 3).join(", ")}</span>}
        {memories.length > 0 && (
          <span className="ml-2 text-emerald-600 dark:text-emerald-400">· mem0: {memories.length} facts</span>
        )}
      </div>
    );
  }

  return (
    <div className="border border-slate-200 dark:border-line rounded-lg p-3 bg-gradient-to-br from-slate-50 to-white dark:from-panel/50 dark:to-panel/20 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{persona.first_name}</h3>
          <p className="text-[11px] text-slate-500">
            {persona.segment_label}{persona.city ? ` · ${persona.city}` : ""} · speaks {langLabel}
          </p>
        </div>
        <span className="text-[10px] uppercase tracking-wide border border-emerald-500/40 text-emerald-600 dark:text-emerald-400 rounded-full px-2 py-0.5 shrink-0">
          {memories.length > 0 ? `mem0 · ${memories.length}` : "mem0 · seeding…"}
        </span>
      </div>

      {ctx?.summary && (
        <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">{ctx.summary}</p>
      )}

      {tags.length > 0 && (
        <p className="text-[10px] text-slate-500">
          Taste: {tags.map((t) => (
            <span key={t} className="inline-block mr-1 px-1.5 py-0.5 rounded bg-slate-200/60 dark:bg-white/10">{t}</span>
          ))}
        </p>
      )}

      {(ctx?.cart?.length ?? 0) > 0 && (
        <p className="text-[10px] text-slate-500">Cart: {ctx!.cart!.map((p) => p.name).join(", ")}</p>
      )}

      {memories.length > 0 && (
        <div className="pt-1 border-t border-slate-200 dark:border-line">
          <p className="text-[10px] uppercase text-slate-400 mb-1">Cross-channel memory (mem0)</p>
          <ul className="space-y-1 max-h-28 overflow-y-auto">
            {memories.slice(0, 6).map((m, i) => (
              <li key={m.id ?? i} className="text-[11px] text-slate-600 dark:text-slate-400 border-l-2 border-accent2/50 pl-2">
                {(m.memory ?? m.text ?? "").slice(0, 120)}{(m.memory ?? m.text ?? "").length > 120 ? "…" : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
