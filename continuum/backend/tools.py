"""The canonical tool registry: every capability Foresight's internal agents
have is defined exactly once here, with a name/description/JSON-schema the
same way an LLM tool-calling API expects. Two consumers share this registry
unmodified:

  1. The in-app Supervisor agent (backend/supervisor.py) -- a business user
     asks a free-form question, Groq decides which of these tools to call.
  2. The standalone MCP server (backend/mcp_server.py) -- the same tools,
     exposed over the Model Context Protocol so an external MCP client
     (Claude Desktop, another agent) can call them too.

Keeping one registry instead of two parallel implementations is the point:
whatever the in-app agent can do, the external MCP surface can do, exactly.
"""


from dataclasses import dataclass
from typing import Any, Callable

import catalog
import crm
import explainer
import forecast
import occasions as O
import stylist
from clock import CLOCK


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable[..., Any]


def _customer_brief(ctx: dict, customer_id: str):
    row = ctx["agent_loop"].get_customer(customer_id)
    seg_label = row.segment
    from config import SEGMENTS
    return row, SEGMENTS[row.segment]["label"]


def build_tools(ctx: dict) -> list[Tool]:
    engine = ctx["engine"]
    ledger = ctx["ledger"]
    trend_analyzer = ctx["trend_analyzer"]
    shopper_registry = ctx["shopper_registry"]
    signal_registry = ctx.get("signal_registry")
    bandit = ctx.get("bandit")
    memory = ctx["memory"]
    agent_loop = ctx["agent_loop"]

    def predict_uplift(customer_id: str) -> dict:
        row = agent_loop.get_customer(customer_id)
        preds = engine.predict_for_customer(row)
        preds.sort(key=lambda p: p.expected_roi, reverse=True)
        return {"customer_id": customer_id, "segment": row.segment, "predictions": [
            {"intervention": p.intervention, "predicted_rel_lift": round(p.predicted_rel_lift, 3),
             "expected_revenue": round(p.expected_revenue, 2), "expected_roi": round(p.expected_roi, 2)}
            for p in preds
        ]}

    def forecast_trend(tag: str = "") -> dict:
        # Plain `str` with a "" sentinel rather than `str | None` -- some
        # installed versions of the mcp SDK introspect tool parameters with
        # `issubclass(annotation, Context)`, which raises on a Union/Optional
        # annotation instead of just returning False. Keeping every
        # MCP-registered tool's signature to plain classes avoids depending on
        # exactly which mcp version ends up installed.
        if tag:
            return forecast.forecast_tag(tag)
        return {"rising": forecast.rising_tags(8)}

    def draft_campaign(occasion_key: str) -> dict:
        camps = crm.draft_campaigns(trend_analyzer)
        match = next((c for c in camps if c["key"] == occasion_key), None)
        if not match:
            active_keys = [o.key for o in O.active_occasions(CLOCK.now())]
            return {"error": f"'{occasion_key}' is not an active occasion right now. Active: {active_keys}"}
        return match

    def explain_decision(entry_id: int) -> dict:
        return explainer.explain_entry(ledger, engine, entry_id)

    def summarize_customer(customer_id: str) -> dict:
        from context import summarize_customer as _summarize
        row = agent_loop.get_customer(customer_id)
        from config import SEGMENTS
        return _summarize(customer_id, row.first_name, SEGMENTS[row.segment]["label"], shopper_registry, memory)

    def recommend_look(customer_id: str) -> dict:
        row = agent_loop.get_customer(customer_id)
        from config import SEGMENTS
        profile = shopper_registry.get(customer_id)
        active = O.active_occasions(CLOCK.now())
        headline = O.headline(active)
        occ_tags = set(headline.tags) if headline else set()
        result = stylist.compose_look(profile.events, occ_tags, headline.label if headline else None,
                                       SEGMENTS[row.segment]["label"], row.first_name)
        return {
            "items": [{"name": i["name"], "price_inr": i["price_inr"], "slot": i["slot"]} for i in result["items"]],
            "rationale": result["rationale"], "source": result["source"],
        }

    def bandit_status() -> dict:
        if bandit is None:
            return {"arms": []}
        return {"arms": bandit.status()}

    def get_active_occasions() -> dict:
        active = O.active_occasions(CLOCK.now())
        return {"now": CLOCK.now().isoformat(), "active": [
            {"key": o.key, "label": o.label, "theme": o.theme, "tags": o.tags} for o in active
        ]}

    def list_demo_customers() -> dict:
        import datagen
        return {"customers": datagen.DEMO_PERSONAS}

    def customer_conversation_signal(customer_id: str) -> dict:
        if signal_registry is None:
            return {"intent": "unknown", "sentiment": "unknown"}
        sig = signal_registry.get(customer_id)
        return {"intent": sig.intent, "sentiment": sig.sentiment, "opt_out": sig.opt_out}

    def get_support_cases(customer_id: str = "", status: str = "") -> dict:
        support_store = ctx.get("support_store")
        if support_store is None:
            return {"cases": []}
        cases = support_store.list(customer_id=customer_id or None, status=status or None)
        return {"cases": [
            {"case_id": c.case_id, "customer_id": c.customer_id, "subject": c.subject, "case_type": c.case_type,
             "status": c.status, "sentiment": c.sentiment, "intent": c.intent}
            for c in cases
        ]}

    def search_catalog(tag: str = "", category: str = "all") -> dict:
        products = catalog.by_category(category)
        if tag:
            products = [p for p in products if tag in p["tags"]]
        return {"products": [{"id": p["id"], "name": p["name"], "price_inr": p["price_inr"], "tags": p["tags"]}
                              for p in products[:15]]}

    return [
        Tool("predict_uplift", "Predict the lift of every candidate marketing action for one customer by ID.",
             {"type": "object", "properties": {"customer_id": {"type": "string"}}, "required": ["customer_id"]},
             predict_uplift),
        Tool("forecast_trend",
             "Forecast whether a PRODUCT/STYLE tag's engagement is rising or falling (e.g. 'diwali', 'ipl', "
             "'winter', 'ethnic' -- catalog tags, NOT customer segments like 'bargain_hunter'). "
             "Omit the tag to list the top rising tags overall.",
             {"type": "object", "properties": {"tag": {"type": "string", "description": "A catalog product tag, not a customer segment."}}},
             forecast_trend),
        Tool("draft_campaign", "Get the auto-drafted CRM campaign for a specific active occasion key (e.g. 'diwali', 'ipl_season').",
             {"type": "object", "properties": {"occasion_key": {"type": "string"}}, "required": ["occasion_key"]},
             draft_campaign),
        Tool("explain_decision", "Get the structured factors + plain-English explanation for a specific ledger entry ID.",
             {"type": "object", "properties": {"entry_id": {"type": "integer"}}, "required": ["entry_id"]},
             explain_decision),
        Tool("summarize_customer", "Get an LLM-compacted profile summary of a customer's behavior and conversation history by ID.",
             {"type": "object", "properties": {"customer_id": {"type": "string"}}, "required": ["customer_id"]},
             summarize_customer),
        Tool("recommend_look", "Compose an AI-stylist outfit (hero + layer + accessory) for a customer by ID.",
             {"type": "object", "properties": {"customer_id": {"type": "string"}}, "required": ["customer_id"]},
             recommend_look),
        Tool("bandit_status", "Get the contextual bandit's learned reliability per (segment, intervention) arm.",
             {"type": "object", "properties": {}}, bandit_status),
        Tool("get_active_occasions", "Get the festivals/seasons/sports currently active on the (virtual) clock.",
             {"type": "object", "properties": {}}, get_active_occasions),
        Tool("list_demo_customers", "List the named demo customer personas available in this environment.",
             {"type": "object", "properties": {}}, list_demo_customers),
        Tool("customer_conversation_signal", "Get a customer's latest chat-derived intent/sentiment signal by ID.",
             {"type": "object", "properties": {"customer_id": {"type": "string"}}, "required": ["customer_id"]},
             customer_conversation_signal),
        Tool("search_catalog", "Search the product catalog by tag and/or category.",
             {"type": "object", "properties": {"tag": {"type": "string"}, "category": {"type": "string"}}},
             search_catalog),
        Tool("get_support_cases", "List support inbox cases (email grievances/refunds/questions), optionally filtered by customer_id or status (open/drafted/resolved).",
             {"type": "object", "properties": {"customer_id": {"type": "string"}, "status": {"type": "string"}}},
             get_support_cases),
    ]
