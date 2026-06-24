import { useEffect, useState } from "react";
import { CustomerLite, MemoryMsg, Meta, getCustomerDetail, getCustomers, sendChat } from "../api";

const CHANNEL_LABEL: Record<string, string> = {
  web_chat: "Web Chat",
  whatsapp: "WhatsApp",
  email_support: "Email Support",
};

export default function Concierge({ meta }: { meta: Meta | null }) {
  const [customers, setCustomers] = useState<CustomerLite[]>([]);
  const [customerId, setCustomerId] = useState<string>("");
  const [channel, setChannel] = useState<string>("web_chat");
  const [history, setHistory] = useState<MemoryMsg[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [showMemory, setShowMemory] = useState(false);

  useEffect(() => {
    getCustomers(40).then((d) => {
      setCustomers(d.customers);
      if (d.customers.length) setCustomerId(d.customers[0].customer_id);
    });
  }, []);

  useEffect(() => {
    if (!customerId) return;
    getCustomerDetail(customerId).then((d) => setHistory(d.history));
  }, [customerId]);

  const channels = meta?.concierge_channels ?? ["web_chat", "whatsapp", "email_support"];
  const visibleThread = history.filter((m) => m.channel === channel);
  const customer = customers.find((c) => c.customer_id === customerId);

  async function send() {
    if (!draft.trim() || !customerId) return;
    setSending(true);
    const text = draft;
    setDraft("");
    const res = await sendChat(customerId, channel, text);
    setHistory(res.history);
    setSending(false);
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[260px_1fr_300px] gap-4">
      <div className="border border-line rounded-lg p-3 bg-panel/60">
        <h3 className="text-xs uppercase tracking-wide text-slate-400 mb-2">Pick a customer</h3>
        <div className="space-y-1 max-h-[65vh] overflow-y-auto">
          {customers.map((c) => (
            <button
              key={c.customer_id}
              onClick={() => setCustomerId(c.customer_id)}
              className={`w-full text-left px-2.5 py-1.5 rounded-md text-sm border ${
                c.customer_id === customerId ? "border-accent text-accent bg-accent/10" : "border-transparent text-slate-300 hover:bg-line"
              }`}
            >
              {c.first_name} <span className="text-slate-500 text-xs">· {c.segment_label}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="border border-line rounded-lg bg-panel/60 flex flex-col h-[70vh]">
        <div className="flex border-b border-line">
          {channels.map((ch) => (
            <button
              key={ch}
              onClick={() => setChannel(ch)}
              className={`flex-1 text-sm py-2.5 border-b-2 transition ${
                channel === ch ? "border-accent text-accent" : "border-transparent text-slate-500 hover:text-slate-300"
              }`}
            >
              {CHANNEL_LABEL[ch] ?? ch}
            </button>
          ))}
        </div>
        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {visibleThread.length === 0 && (
            <p className="text-sm text-slate-500">
              No messages on {CHANNEL_LABEL[channel]} yet for {customer?.first_name ?? "this customer"}. Try
              switching channels — the agent's memory carries over even though this thread is empty.
            </p>
          )}
          {visibleThread.map((m, i) => (
            <div key={i} className={`flex ${m.role === "customer" ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[80%] rounded-xl px-3 py-2 text-sm ${
                  m.role === "customer" ? "bg-accent2/20 text-slate-100" : "bg-line text-slate-200"
                }`}
              >
                {m.text}
              </div>
            </div>
          ))}
        </div>
        <div className="p-3 border-t border-line flex gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && send()}
            placeholder={`Message on ${CHANNEL_LABEL[channel]}…`}
            className="flex-1 bg-ink border border-line rounded-md px-3 py-2 text-sm outline-none focus:border-accent"
          />
          <button
            onClick={send}
            disabled={sending}
            className="px-4 py-2 rounded-md bg-accent text-ink text-sm font-medium disabled:opacity-50"
          >
            Send
          </button>
        </div>
      </div>

      <div className="border border-line rounded-lg p-3 bg-panel/60">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-xs uppercase tracking-wide text-slate-400">Agent's real memory</h3>
          <button onClick={() => setShowMemory((s) => !s)} className="text-[11px] text-accent2">
            {showMemory ? "hide" : "reveal"}
          </button>
        </div>
        <p className="text-[11px] text-slate-500 mb-2">
          One thread across every channel — this is what the agent actually sees, even though each tab on the
          left only shows its own surface, just like the customer's real apps would.
        </p>
        {showMemory && (
          <div className="space-y-1.5 max-h-[55vh] overflow-y-auto">
            {history.map((m, i) => (
              <div key={i} className="text-[11px] border-l-2 border-line pl-2">
                <span className="text-accent2">[{CHANNEL_LABEL[m.channel] ?? m.channel}]</span>{" "}
                <span className="text-slate-500">{m.role}:</span> <span className="text-slate-300">{m.text}</span>
              </div>
            ))}
            {history.length === 0 && <p className="text-slate-500 text-xs">No history yet.</p>}
          </div>
        )}
      </div>
    </div>
  );
}
