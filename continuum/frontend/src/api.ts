export type DeliberationStep = {
  agent: string;
  role: string;
  summary: string;
  status: "ok" | "warn" | "blocked" | "info";
  detail?: string | null;
  data?: Record<string, any>;
};

export type LedgerEntry = {
  id: number;
  ts: number;
  status: "acted" | "held" | "proven" | "pending" | "rejected";
  customer_id: string;
  first_name: string;
  segment: string;
  intervention: string | null;
  intervention_label?: string;
  channel: string | null;
  predicted_rel_lift: number;
  predicted_revenue: number;
  cost: number;
  roi?: number;
  message: string | null;
  message_source: string | null;
  reason?: string;
  actual_rel_lift: number | null;
  error: number | null;
  resolved: boolean;
  product_id?: string | null;
  product_name?: string | null;
  occasion_key?: string | null;
  deliberation?: DeliberationStep[];
};

export type Product = {
  id: string;
  name: string;
  category: string;
  tags: string[];
  emoji: string;
  color: string;
  price_inr: number;
  popularity: number;
  slot?: string;
  image_url?: string | null;
};

export type OccasionLite = { key: string; label: string; theme: string; tags?: string[]; kind?: string };
export type TrendItem = { tag: string; score: number; products: Product[] };
export type Campaign = {
  key: string; label: string; theme: string; kind: string; tags: string[];
  hero_products: Product[]; segment_label: string; audience_estimate: number;
  copy: string; copy_source: string; status: string; scheduled_for: string;
};
export type QuickJump = { key: string; label: string; date: string; theme: string; kind?: string };
export type Persona = {
  customer_id: string;
  first_name: string;
  segment: string;
  segment_label: string;
  city?: string;
  preferred_language?: string;
  preferred_tags?: string;
};
export type ForecastItem = { tag: string; current: number; forecast_7d: number; slope: number; direction: "rising" | "falling" | "flat" };
export type BanditArm = { segment: string; intervention: string; mean_reliability: number; trials: number; alpha: number; beta: number };
export type StylistResult = { items: Product[]; rationale: string; source: string };
export type AgentOpsTrace = { step: number; tool: string; args: Record<string, any>; result: any };
export type AgentOpsResponse = { answer: string; trace: AgentOpsTrace[] };
export type SupportCase = {
  case_id: number; customer_id: string; first_name: string; segment_label: string;
  subject: string; body: string; case_type: string; status: string; sentiment: string; intent: string;
  policy: { key: string; title: string; text: string } | null;
  ai_draft: string | null; draft_source: string | null; reply_text: string | null; created_at: number;
  mem0_used?: string[];
};
export type SupportAnalytics = { total: number; by_status: Record<string, number>; by_type: Record<string, number>; by_sentiment: Record<string, number> };

export type Calibration = {
  mae: number | null;
  n: number;
  acted: number;
  held: number;
  pending?: number;
  rejected?: number;
  total_spent?: number;
  total_projected_revenue?: number;
  correction_factors?: Record<string, number>;
};

export type HitlState = { enabled: boolean; pending_count: number; pending: LedgerEntry[] };

export type Meta = {
  segments: { key: string; label: string }[];
  interventions: { key: string; label: string; channel: string; cost_per_contact: number }[];
  concierge_channels: string[];
  guardrails: { max_actions_per_day: number; daily_budget_usd: number; min_rel_lift_to_act: number };
  llm_mode: string;
};

export type CustomerLite = {
  customer_id: string;
  first_name: string;
  segment: string;
  segment_label: string;
  reached_purchase: boolean;
};

export type MemoryMsg = { channel: string; role: "agent" | "customer" | "system"; text: string; ts: number; meta: any };

const BASE = "";

export async function getMeta(): Promise<Meta> {
  return fetch(`${BASE}/api/meta`).then((r) => r.json());
}

export async function getCustomers(limit = 60): Promise<{ customers: CustomerLite[] }> {
  return fetch(`${BASE}/api/customers?limit=${limit}`).then((r) => r.json());
}

export async function getCustomerDetail(id: string) {
  return fetch(`${BASE}/api/customer/${id}`).then((r) => r.json());
}

export async function getLedger(limit = 60): Promise<{ entries: LedgerEntry[]; calibration: Calibration }> {
  return fetch(`${BASE}/api/ledger?limit=${limit}`).then((r) => r.json());
}

export async function getCalibration(): Promise<Calibration> {
  return fetch(`${BASE}/api/calibration`).then((r) => r.json());
}

// ---- Human-in-the-loop ----
export async function getHitlState(): Promise<HitlState> {
  return fetch(`${BASE}/api/hitl/state`).then((r) => r.json());
}
export async function toggleHitl(): Promise<{ enabled: boolean }> {
  return fetch(`${BASE}/api/hitl/toggle`, { method: "POST" }).then((r) => r.json());
}
export async function approveDecision(entryId: number): Promise<LedgerEntry> {
  return fetch(`${BASE}/api/hitl/approve/${entryId}`, { method: "POST" }).then((r) => r.json());
}
export async function rejectDecision(entryId: number): Promise<LedgerEntry> {
  return fetch(`${BASE}/api/hitl/reject/${entryId}`, { method: "POST" }).then((r) => r.json());
}

export async function simStart() {
  return fetch(`${BASE}/api/sim/start`, { method: "POST" }).then((r) => r.json());
}
export async function simPause() {
  return fetch(`${BASE}/api/sim/pause`, { method: "POST" }).then((r) => r.json());
}
export async function simSpeed(speed: number) {
  return fetch(`${BASE}/api/sim/speed`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ speed }),
  }).then((r) => r.json());
}

export async function sendChat(customer_id: string, channel: string, message: string, display_lang = "en-IN", audio_base64?: string, audio_mime = "audio/ogg; codecs=opus") {
  return fetch(`${BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ customer_id, channel, message, display_lang, audio_base64, audio_mime }),
  }).then((r) => r.json());
}

export async function getDemoPersonas(): Promise<{ personas: Persona[] }> {
  return fetch(`${BASE}/api/demo/personas`).then((r) => r.json());
}

export async function getContext(customerId: string) {
  return fetch(`${BASE}/api/context/${customerId}`).then((r) => r.json());
}

export type Mem0Memory = { id?: string; memory?: string; text?: string; metadata?: Record<string, unknown> };

export async function getMemories(customerId: string): Promise<{ memories: Mem0Memory[] }> {
  return fetch(`${BASE}/api/memories/${customerId}`).then((r) => r.json());
}

export async function getExplain(entryId: number) {
  return fetch(`${BASE}/api/explain/${entryId}`).then((r) => r.json());
}

// ---- Time Machine ----
export async function getClock(): Promise<{ now: string; frozen: boolean; active_occasions: OccasionLite[] }> {
  return fetch(`${BASE}/api/clock`).then((r) => r.json());
}
export async function setClock(iso: string) {
  return fetch(`${BASE}/api/clock/set`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ iso }),
  }).then((r) => r.json());
}
export async function resetClock() {
  return fetch(`${BASE}/api/clock/reset`, { method: "POST" }).then((r) => r.json());
}
export async function getQuickJumps(): Promise<{ targets: QuickJump[] }> {
  return fetch(`${BASE}/api/clock/quick_jumps`).then((r) => r.json());
}

// ---- Occasions & trends ----
export async function getOccasionsActive(): Promise<{ now: string; active: OccasionLite[] }> {
  return fetch(`${BASE}/api/occasions/active`).then((r) => r.json());
}
export async function getTrends(): Promise<{ trending: TrendItem[] }> {
  return fetch(`${BASE}/api/trends`).then((r) => r.json());
}

// ---- CRM ----
export async function getCampaigns(): Promise<{ campaigns: Campaign[] }> {
  return fetch(`${BASE}/api/crm/campaigns`).then((r) => r.json());
}
export async function scheduleCampaign(key: string, scheduled_for?: string) {
  return fetch(`${BASE}/api/crm/campaigns/${key}/schedule`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scheduled_for }),
  }).then((r) => r.json());
}

// ---- Shop ----
export async function getShopHome() {
  return fetch(`${BASE}/api/shop/home`).then((r) => r.json());
}
export async function getShopProducts(category = "all", tag?: string): Promise<{ products: Product[] }> {
  const q = tag ? `?category=${category}&tag=${tag}` : `?category=${category}`;
  return fetch(`${BASE}/api/shop/products${q}`).then((r) => r.json());
}
export async function getShopProduct(id: string): Promise<{ product: Product; similar: Product[] }> {
  return fetch(`${BASE}/api/shop/product/${id}`).then((r) => r.json());
}
export async function getShopState(customerId: string): Promise<{ cart: Product[]; wishlist: Product[]; taste_tags: string[] }> {
  return fetch(`${BASE}/api/shop/state/${customerId}`).then((r) => r.json());
}
export async function postShopEvent(customer_id: string, type: string, product_id?: string) {
  return fetch(`${BASE}/api/shop/event`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ customer_id, type, product_id }),
  }).then((r) => r.json());
}
export async function forceEvaluate(customerId: string) {
  return fetch(`${BASE}/api/shop/force_evaluate/${customerId}`, { method: "POST" }).then((r) => r.json());
}

export async function getForecast(): Promise<{ rising: ForecastItem[] }> {
  return fetch(`${BASE}/api/trends/forecast`).then((r) => r.json());
}
export async function getBanditStatus(): Promise<{ arms: BanditArm[] }> {
  return fetch(`${BASE}/api/bandit/status`).then((r) => r.json());
}
export async function getStylist(customerId: string): Promise<StylistResult> {
  return fetch(`${BASE}/api/shop/stylist/${customerId}`).then((r) => r.json());
}
export async function getRecommended(customerId: string): Promise<{ products: Product[]; has_taste_signal: boolean }> {
  return fetch(`${BASE}/api/shop/recommended/${customerId}`).then((r) => r.json());
}
export async function askAgentOps(question: string): Promise<AgentOpsResponse> {
  return fetch(`${BASE}/api/agent_ops/ask`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }),
  }).then((r) => r.json());
}

// ---- Support inbox ----
export async function getSupportCases(): Promise<{ cases: SupportCase[] }> {
  return fetch(`${BASE}/api/support/cases`).then((r) => r.json());
}
export async function getSupportCase(caseId: number): Promise<SupportCase> {
  return fetch(`${BASE}/api/support/case/${caseId}`).then((r) => r.json());
}
export async function draftSupportReply(caseId: number): Promise<SupportCase> {
  return fetch(`${BASE}/api/support/case/${caseId}/draft`, { method: "POST" }).then((r) => r.json());
}
export async function sendSupportReply(caseId: number, text: string): Promise<SupportCase> {
  return fetch(`${BASE}/api/support/case/${caseId}/reply`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
  }).then((r) => r.json());
}
export async function getSupportAnalytics(): Promise<SupportAnalytics> {
  return fetch(`${BASE}/api/support/analytics`).then((r) => r.json());
}
export async function askCopilot(question: string, caseId?: number, customerId?: string): Promise<AgentOpsResponse> {
  return fetch(`${BASE}/api/support/copilot/ask`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, case_id: caseId, customer_id: customerId }),
  }).then((r) => r.json());
}

export function connectFeed(onMessage: (payload: any) => void): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${window.location.host}/ws/feed`);
  ws.onmessage = (ev) => {
    try {
      onMessage(JSON.parse(ev.data));
    } catch {
      /* ignore */
    }
  };
  return ws;
}
