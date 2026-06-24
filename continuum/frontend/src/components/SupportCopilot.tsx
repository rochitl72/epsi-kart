import { useState } from "react";
import { AgentOpsResponse, askCopilot } from "../api";
import { Close, Wand } from "./Icons";

const QUICK_ACTIONS = (caseId?: number) => [
  "Summarize this customer's entire history with us",
  "Have they had any other complaints recently?",
  "What's our policy that applies here?",
  caseId ? "Is there anything in their other cases I should know before replying?" : "Which open cases need attention most urgently?",
];

export default function SupportCopilot({ caseId, customerId }: { caseId?: number; customerId?: string }) {
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AgentOpsResponse | null>(null);

  async function ask(q?: string) {
    const text = q ?? question;
    if (!text.trim()) return;
    setLoading(true);
    setQuestion("");
    const res = await askCopilot(text, caseId, customerId);
    setResult(res);
    setLoading(false);
  }

  return (
    <div className="fixed bottom-5 right-5 z-50">
      {open && (
        <div className="w-80 mb-2 border border-accent2/40 rounded-lg bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/60 shadow-2xl flex flex-col max-h-[70vh] backdrop-blur-sm">
          <div className="flex items-center justify-between px-3 py-2 border-b border-slate-200 dark:border-line bg-accent2/10 rounded-t-lg">
            <span className="text-xs font-semibold text-accent2 flex items-center gap-1.5"><Wand size={13} /> Support Copilot</span>
            <button onClick={() => setOpen(false)} className="text-slate-400 dark:text-slate-400"><Close size={13} /></button>
          </div>
          <div className="p-3 overflow-y-auto flex-1">
            <p className="text-[11px] text-slate-500 dark:text-slate-500 mb-2">
              {customerId || caseId
                ? `Context: ${customerId ? `customer ${customerId}` : ""}${caseId ? ` · case #${caseId}` : ""}`
                : "Ask anything about a customer's history while you handle their case."}
            </p>
            {result ? (
              <div className="text-xs text-slate-700 dark:text-slate-200 space-y-2">
                <p>{result.answer}</p>
                {result.trace.length > 0 && (
                  <p className="text-[10px] text-slate-400 dark:text-slate-500">
                    used: {result.trace.map((t) => t.tool).join(", ")}
                  </p>
                )}
              </div>
            ) : (
              <div className="space-y-1.5">
                {QUICK_ACTIONS(caseId).map((q) => (
                  <button key={q} onClick={() => ask(q)} className="block w-full text-left text-[11px] border border-slate-200 dark:border-line rounded-md px-2 py-1.5 text-slate-500 dark:text-slate-400 hover:text-accent2 hover:border-accent2">
                    {q}
                  </button>
                ))}
              </div>
            )}
            {loading && <p className="text-[11px] text-slate-500 mt-2">Thinking…</p>}
          </div>
          <div className="flex gap-1.5 p-2 border-t border-slate-200 dark:border-line">
            <input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && ask()}
              placeholder="Ask the copilot…"
              className="flex-1 bg-white dark:bg-ink border border-slate-300 dark:border-line rounded-md px-2 py-1.5 text-xs outline-none focus:border-accent2 text-slate-800 dark:text-slate-100"
            />
            <button onClick={() => ask()} className="px-2.5 py-1.5 rounded-md bg-accent2 text-ink text-xs font-medium">Ask</button>
            {result && (
              <button onClick={() => setResult(null)} className="px-2 py-1.5 rounded-md border border-slate-300 dark:border-line text-xs text-slate-500 dark:text-slate-400">new</button>
            )}
          </div>
        </div>
      )}
      <button
        onClick={() => setOpen((o) => !o)}
        className="w-12 h-12 rounded-full bg-accent2 text-ink shadow-xl flex items-center justify-center hover:scale-105 transition"
        title="Support Copilot"
      >
        <Wand size={20} />
      </button>
    </div>
  );
}
