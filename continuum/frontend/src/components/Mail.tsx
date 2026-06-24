import { useEffect, useState } from "react";
import {
  Persona, SupportAnalytics, SupportCase, draftSupportReply, getSupportAnalytics, getSupportCases, sendSupportReply,
} from "../api";
import SupportCopilot from "./SupportCopilot";
import { MailMark } from "./BrandMarks";
import { Check, ClipboardList, Pencil, Reply } from "./Icons";
import { LangPicker } from "../App";

const STATUS_LABEL: Record<string, string> = { open: "Inbox", drafted: "Drafted", resolved: "Done" };

const TYPE_LABEL: Record<string, string> = {
  refund_request: "Refund", complaint: "Complaint", shipping_question: "Shipping",
  exchange_request: "Exchange", policy_question: "Policy Q", cancellation: "Cancellation",
};

const AVATAR_COLORS = ["#e91e63", "#3f51b5", "#009688", "#ff9800", "#9c27b0", "#607d8b"];
function avatarColor(name: string) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
}
function timeAgo(ts: number) {
  const mins = Math.floor((Date.now() / 1000 - ts) / 60);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

interface MailProps {
  customerId: string;
  persona?: Persona;
  customerLabel?: string;
  displayLang?: string;
  onLangChange?: (lang: string) => void;
}

export default function Mail({ customerId, persona, customerLabel, displayLang = "en-IN", onLangChange }: MailProps) {
  const [cases, setCases] = useState<SupportCase[]>([]);
  const [analytics, setAnalytics] = useState<SupportAnalytics | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [draftText, setDraftText] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [sending, setSending] = useState(false);
  const [folder, setFolder] = useState<"all" | "open" | "drafted" | "resolved">("all");
  const [filterByCustomer, setFilterByCustomer] = useState(true);
  const [draftRecall, setDraftRecall] = useState<string[]>([]);

  function refresh() {
    return getSupportCases().then((d) => {
      setCases(d.cases);
      return d.cases;
    });
  }

  // Reload + auto-select this persona's first case whenever customer changes
  useEffect(() => {
    refresh().then((all) => {
      getSupportAnalytics().then(setAnalytics);
      const theirs = all.filter((c) => c.customer_id === customerId);
      setFilterByCustomer(true);
      setFolder("all");
      setSelectedId(theirs.length > 0 ? theirs[0].case_id : null);
    });
  }, [customerId]);

  const selected = cases.find((c) => c.case_id === selectedId) ?? null;
  const filteredByStatus = folder === "all" ? cases : cases.filter((c) => c.status === folder);
  const visibleCases = filterByCustomer && customerId
    ? filteredByStatus.filter((c) => c.customer_id === customerId)
    : filteredByStatus;

  const personaCaseCount = cases.filter((c) => c.customer_id === customerId).length;

  useEffect(() => {
    setDraftText(selected?.ai_draft ?? selected?.reply_text ?? "");
    setDraftRecall([]);
  }, [selectedId, selected?.ai_draft, selected?.reply_text]);

  async function generateDraft() {
    if (!selected) return;
    setDrafting(true);
    const updated = await draftSupportReply(selected.case_id);
    setCases((prev) => prev.map((c) => (c.case_id === updated.case_id ? updated : c)));
    setDraftText(updated.ai_draft ?? "");
    setDraftRecall(updated.mem0_used ?? []);
    setDrafting(false);
  }

  async function send() {
    if (!selected || !draftText.trim()) return;
    setSending(true);
    const updated = await sendSupportReply(selected.case_id, draftText);
    setCases((prev) => prev.map((c) => (c.case_id === updated.case_id ? updated : c)));
    setSending(false);
    getSupportAnalytics().then(setAnalytics);
  }

  return (
    <div className="rounded-lg overflow-hidden border border-slate-300 dark:border-line bg-white dark:bg-[#16181c] text-slate-800 dark:text-slate-200">
      {/* Gmail-style top bar */}
      <div className="flex items-center gap-4 px-4 py-2.5 border-b border-slate-200 dark:border-white/10">
        <div className="flex items-center gap-2 shrink-0">
          <MailMark size={26} />
          <span className="text-lg text-slate-600 dark:text-slate-300 font-medium tracking-tight">Mail</span>
        </div>
        <div className="flex-1 max-w-xl">
          <input
            placeholder="Search mail"
            className="w-full bg-slate-100 dark:bg-white/5 rounded-full px-4 py-2 text-sm outline-none focus:bg-white dark:focus:bg-white/10 focus:border focus:border-slate-300 dark:focus:border-white/20 text-slate-800 dark:text-slate-200 placeholder:text-slate-400 dark:placeholder:text-slate-500"
          />
        </div>
        <div className="ml-auto flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 shrink-0">
          <LangPicker value={displayLang} onChange={onLangChange ?? (() => {})} />
          {customerId && (
            <button
              onClick={() => setFilterByCustomer((f) => !f)}
              className={`border rounded-full px-2.5 py-1 transition ${filterByCustomer ? "border-accent2/60 text-accent2 bg-accent2/5" : "border-slate-200 dark:border-white/10"}`}
            >
              {filterByCustomer ? `${persona?.first_name ?? "Customer"} only (${personaCaseCount})` : "All customers"}
            </button>
          )}
          <span className="border border-slate-200 dark:border-white/10 rounded-full px-2.5 py-1">Support Team Inbox</span>
        </div>
      </div>

      <div className="grid grid-cols-[200px_1fr] min-h-[72vh]">
        {/* left sidebar */}
        <div className="border-r border-slate-200 dark:border-white/10 bg-white dark:bg-[#16181c] p-3">
          <button className="flex items-center justify-center gap-2 bg-[#c2e7ff] dark:bg-[#2c3a4a] hover:shadow-lg hover:bg-[#b3e0ff] dark:hover:bg-[#37485c] transition-all rounded-2xl px-4 py-3.5 text-sm font-medium text-slate-700 dark:text-slate-100 mb-4 w-full shadow-sm">
            <Pencil size={15} /> Compose
          </button>
          {([
            ["all", "Inbox", cases.length],
            ["open", "Open", analytics?.by_status.open ?? 0],
            ["drafted", "Drafted", analytics?.by_status.drafted ?? 0],
            ["resolved", "Done", analytics?.by_status.resolved ?? 0],
          ] as [typeof folder, string, number][]).map(([key, label, count]) => (
            <button
              key={key}
              onClick={() => setFolder(key)}
              className={`w-full flex items-center justify-between px-3 py-1.5 rounded-r-full text-sm mb-0.5 ${
                folder === key ? "bg-red-50 dark:bg-red-500/10 text-red-700 dark:text-red-400 font-medium" : "text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-white/5"
              }`}
            >
              <span>{label}</span>
              {count > 0 && <span className="text-xs">{count}</span>}
            </button>
          ))}

          <div className="mt-5 pt-3 border-t border-slate-200 dark:border-white/10">
            <p className="text-[11px] uppercase text-slate-400 dark:text-slate-500 mb-2 px-3">Today</p>
            <div className="grid grid-cols-3 gap-1.5 px-1">
              <MiniStat label="Negative" value={analytics?.by_sentiment.negative ?? 0} />
              <MiniStat label="Refunds" value={analytics?.by_type.refund_request ?? 0} />
              <MiniStat label="Total" value={analytics?.total ?? 0} />
            </div>
          </div>
        </div>

        {/* inbox + reading pane */}
        <div className="flex min-h-0">
          <div className="w-[340px] border-r border-slate-200 dark:border-white/10 overflow-y-auto">
            {visibleCases.map((c) => (
              <button
                key={c.case_id}
                onClick={() => setSelectedId(c.case_id)}
                className={`w-full text-left px-3 py-3 border-b border-slate-100 dark:border-white/5 flex gap-2.5 ${
                  selectedId === c.case_id ? "bg-blue-50 dark:bg-blue-500/10" : "hover:bg-slate-50 dark:hover:bg-white/5"
                }`}
              >
                <div
                  className="w-8 h-8 rounded-full flex items-center justify-center text-white text-xs font-semibold shrink-0"
                  style={{ background: avatarColor(c.first_name) }}
                >
                  {c.first_name[0]}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between">
                    <span className={`text-sm truncate ${c.status === "open" ? "font-semibold text-slate-900 dark:text-slate-100" : "text-slate-600 dark:text-slate-400"}`}>{c.first_name}</span>
                    <span className="text-[10px] text-slate-400 dark:text-slate-500 shrink-0 ml-1">{timeAgo(c.created_at)}</span>
                  </div>
                  <p className={`text-xs truncate ${c.status === "open" ? "font-medium text-slate-800 dark:text-slate-200" : "text-slate-500 dark:text-slate-400"}`}>{c.subject}</p>
                  <p className="text-[11px] text-slate-400 dark:text-slate-500 truncate">{c.body}</p>
                  <span className="inline-block mt-1 text-[9px] uppercase border border-slate-200 dark:border-white/10 rounded-full px-1.5 py-0.5 text-slate-500 dark:text-slate-400">
                    {TYPE_LABEL[c.case_type] ?? c.case_type} · {STATUS_LABEL[c.status]}
                  </span>
                </div>
              </button>
            ))}
            {visibleCases.length === 0 && (
              <div className="text-sm text-slate-400 dark:text-slate-500 p-4 space-y-2">
                <p>No mail in this view.</p>
                {filterByCustomer && personaCaseCount === 0 && customerId && (
                  <p className="text-xs">No support cases seeded for {persona?.first_name ?? customerLabel}. Toggle &quot;All customers&quot; to see the full inbox.</p>
                )}
                {filterByCustomer && personaCaseCount > 0 && folder !== "all" && (
                  <p className="text-xs">Try the <button type="button" className="text-blue-500 underline" onClick={() => setFolder("all")}>All</button> folder — {persona?.first_name} has {personaCaseCount} case(s).</p>
                )}
              </div>
            )}
          </div>

          <div className="flex-1 p-5 overflow-y-auto">
            {!selected ? (
              <p className="text-sm text-slate-400 dark:text-slate-500">Select an email to read it.</p>
            ) : (
              <>
                <h2 className="text-xl text-slate-800 dark:text-slate-100 mb-3">{selected.subject}</h2>
                <div className="flex items-center gap-2.5 mb-4 pb-4 border-b border-slate-100 dark:border-white/10">
                  <div
                    className="w-9 h-9 rounded-full flex items-center justify-center text-white text-sm font-semibold"
                    style={{ background: avatarColor(selected.first_name) }}
                  >
                    {selected.first_name[0]}
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-800 dark:text-slate-200">{selected.first_name} <span className="text-slate-400 dark:text-slate-500 font-normal">({selected.segment_label})</span></p>
                    <p className="text-xs text-slate-400 dark:text-slate-500">to support@mela.in</p>
                  </div>
                  <span className="ml-auto text-[10px] uppercase border border-slate-200 dark:border-white/10 rounded-full px-2 py-0.5 text-slate-500 dark:text-slate-400">
                    {selected.sentiment}
                  </span>
                </div>

                <p className="text-sm text-slate-700 dark:text-slate-300 whitespace-pre-line mb-5">{selected.body}</p>

                {selected.policy && (
                  <div className="border-l-4 border-blue-400 dark:border-blue-500 bg-blue-50 dark:bg-blue-500/10 rounded-r-md p-3 mb-5">
                    <p className="text-xs font-medium text-blue-700 dark:text-blue-300 flex items-center gap-1.5">
                      <ClipboardList size={13} /> Matched policy: {selected.policy.title}
                    </p>
                    <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">{selected.policy.text}</p>
                  </div>
                )}

                <div className="border border-slate-200 dark:border-white/10 rounded-lg p-3 bg-gradient-to-br from-slate-50 to-white dark:from-white/[0.03] dark:to-transparent shadow-sm">
                  <div className="flex items-center justify-between mb-2">
                    <p className="text-xs font-medium text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                      <Reply size={13} /> Reply (AI-assisted, edit before sending)
                    </p>
                    <button onClick={generateDraft} disabled={drafting} className="text-[11px] text-blue-600 dark:text-blue-400 font-medium disabled:opacity-50">
                      {drafting ? "Drafting…" : selected.ai_draft ? "Regenerate" : "Draft with AI"}
                    </button>
                  </div>
                  {draftRecall.length > 0 && (
                    <div className="mb-2 border border-emerald-400/40 rounded-md p-2 bg-emerald-500/[0.06]">
                      <p className="text-[10px] font-semibold text-emerald-600 dark:text-emerald-400 mb-1">
                        Cross-channel memory used in this draft ({draftRecall.length})
                      </p>
                      <ul className="space-y-0.5">
                        {draftRecall.slice(0, 5).map((m, i) => (
                          <li key={i} className="text-[10px] text-slate-600 dark:text-slate-300 border-l-2 border-emerald-400/50 pl-2">
                            {m.slice(0, 120)}{m.length > 120 ? "…" : ""}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  <textarea
                    value={draftText}
                    onChange={(e) => setDraftText(e.target.value)}
                    disabled={selected.status === "resolved"}
                    rows={7}
                    className="w-full border border-slate-200 dark:border-white/10 bg-white dark:bg-black/20 text-slate-800 dark:text-slate-200 rounded-md p-2.5 text-sm outline-none focus:border-blue-400 dark:focus:border-blue-500 disabled:bg-slate-50 dark:disabled:bg-white/5 disabled:opacity-70"
                  />
                  <div className="flex items-center justify-between mt-2">
                    {selected.draft_source && <span className="text-[10px] text-slate-400 dark:text-slate-500">draft source: {selected.draft_source}</span>}
                    {selected.status === "resolved" ? (
                      <span className="text-xs text-emerald-600 dark:text-emerald-400 font-medium ml-auto flex items-center gap-1"><Check size={13} /> Sent</span>
                    ) : (
                      <button onClick={send} disabled={sending || !draftText.trim()} className="ml-auto px-5 py-2 rounded-full bg-[#0b57d0] text-white text-sm font-medium disabled:opacity-50">
                        {sending ? "Sending…" : "Send"}
                      </button>
                    )}
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      </div>

      <SupportCopilot caseId={selected?.case_id} customerId={selected?.customer_id} />
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="border border-slate-200 dark:border-white/10 rounded-md p-1.5 text-center">
      <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">{value}</p>
      <p className="text-[9px] text-slate-400 dark:text-slate-500 leading-tight">{label}</p>
    </div>
  );
}
