import { useState } from "react";
import { AgentOpsResponse, askAgentOps } from "../api";

const SAMPLE_QUESTIONS = [
  "What should our Diwali strategy be for bargain hunters this week?",
  "Which product tags are trending up right now, and what should we stock more of?",
  "Explain the most recent decision for customer DEMO_AANYA.",
  "Compose an outfit recommendation for DEMO_PRIYA and tell me why it works.",
  "How reliable has the SMS discount intervention been for loyalists so far?",
];

export default function AgentOps() {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AgentOpsResponse | null>(null);
  const [history, setHistory] = useState<{ q: string; r: AgentOpsResponse }[]>([]);

  async function ask(q?: string) {
    const text = q ?? question;
    if (!text.trim()) return;
    setLoading(true);
    setQuestion("");
    const res = await askAgentOps(text);
    setResult(res);
    setHistory((h) => [{ q: text, r: res }, ...h]);
    setLoading(false);
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[1fr_360px] gap-4">
      <div>
        <div className="border border-slate-200 dark:border-line rounded-lg p-4 bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 shadow-sm mb-4">
          <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-1">Ask the Supervisor</h2>
          <p className="text-[11px] text-slate-400 dark:text-slate-500 mb-3">
            A real Groq tool-calling loop over Foresight's own agent tools (causal prediction, trend
            forecasting, CRM drafting, explainability, the AI stylist, the bandit) -- not a hardcoded router.
            The same tools are also exposed externally as an MCP server (backend/mcp_server.py).
          </p>
          <div className="flex gap-2">
            <input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && ask()}
              placeholder="Ask a business question…"
              className="flex-1 bg-white dark:bg-ink border border-slate-300 dark:border-line rounded-md px-3 py-2 text-sm outline-none focus:border-accent text-slate-800 dark:text-slate-100"
            />
            <button onClick={() => ask()} disabled={loading} className="px-4 py-2 rounded-md bg-accent text-ink text-sm font-medium disabled:opacity-50">
              {loading ? "Thinking…" : "Ask"}
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5 mt-3">
            {SAMPLE_QUESTIONS.map((q) => (
              <button key={q} onClick={() => ask(q)} className="text-[11px] border border-slate-300 dark:border-line rounded-full px-2.5 py-1 text-slate-500 dark:text-slate-400 hover:text-accent hover:border-accent">
                {q}
              </button>
            ))}
          </div>
        </div>

        {result && (
          <div className="border border-slate-200 dark:border-line rounded-lg p-4 bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 shadow-sm">
            <p className="text-sm text-slate-800 dark:text-slate-100 mb-3">{result.answer}</p>
            {result.trace.length > 0 && (
              <>
                <h4 className="text-[11px] uppercase text-slate-400 dark:text-slate-500 mb-2">Reasoning trace ({result.trace.length} tool call{result.trace.length > 1 ? "s" : ""})</h4>
                <div className="space-y-2">
                  {result.trace.map((t, i) => (
                    <details key={i} className="border border-slate-200/70 dark:border-line/70 rounded-md p-2 text-xs">
                      <summary className="cursor-pointer text-accent2">
                        step {t.step} · <span className="font-mono">{t.tool}({JSON.stringify(t.args)})</span>
                      </summary>
                      <pre className="text-[10px] text-slate-500 dark:text-slate-400 mt-1.5 whitespace-pre-wrap break-all">
                        {JSON.stringify(t.result, null, 2)}
                      </pre>
                    </details>
                  ))}
                </div>
              </>
            )}
          </div>
        )}
      </div>

      <div className="border border-slate-200 dark:border-line rounded-lg p-3 bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 shadow-sm h-fit">
        <h3 className="text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2">Past questions</h3>
        <div className="space-y-3 max-h-[60vh] overflow-y-auto">
          {history.map((h, i) => (
            <div key={i} className="text-xs border-l-2 border-slate-200 dark:border-line pl-2">
              <p className="text-slate-600 dark:text-slate-300">{h.q}</p>
              <p className="text-slate-400 dark:text-slate-500 mt-0.5">{h.r.trace.length} tool call(s)</p>
            </div>
          ))}
          {history.length === 0 && <p className="text-xs text-slate-500">Nothing asked yet.</p>}
        </div>
      </div>
    </div>
  );
}
