"""Multi-agent orchestration for the Foresight AI concierge.

Architecture
────────────
                        ┌──────────────────────┐
  inbound message  ───▶ │  OrchestratorAgent   │
                        │  (intent classify +  │
                        │   mem0-aware routing) │
                        └──────────┬───────────┘
               ┌───────────────────┼──────────────────────────┐
               ▼                   ▼                          ▼
     ┌──────────────┐   ┌──────────────────┐   ┌─────────────────────┐
     │ ShoppingAgent │   │  StyleAgent      │   │  SupportAgent       │
     │               │   │  (outfits, look  │   │  (complaints, refund│
     │ product search│   │   composition,   │   │   policy, escalation│
     │ cart help     │   │   occasion tips) │   │   to human)         │
     │ sizing advice │   └──────────────────┘   └─────────────────────┘
     └──────────────┘               ▼                          ▼
               ▼          ┌──────────────────┐   ┌─────────────────────┐
     ┌──────────────────┐  │  OrderAgent      │   │  ConciergeAgent     │
     │ ProactiveAgent   │  │  (tracking,      │   │  (greetings, general│
     │ (cart recovery,  │  │   shipping,      │   │   chit-chat, catch- │
     │  occasion offers,│  │   delivery ETA)  │   │   all fallback)     │
     │  win-back)       │  └──────────────────┘   └─────────────────────┘
     └──────────────────┘

Design principles
─────────────────
1. Confidence-based routing: every agent returns a confidence score 0-1.
   The orchestrator picks the highest-confidence agent, with a minimum
   threshold (0.35) below which it falls back to ConciergeAgent.

2. mem0-aware pre-routing: the orchestrator searches mem0 for the
   customer's history to boost routing confidence for returning customers
   (e.g. "this customer always asks about returns" → SupportAgent weight ↑).

3. Agent handoff: any agent can return `handoff_to` (another agent's name)
   with context to transfer. The orchestrator re-routes once (no infinite
   loops).

4. Shared tool access: all agents share the same MemoryStore, mem0, catalog,
   and LLM layer — there's no duplicated infrastructure.

5. Graceful degradation: every agent has a deterministic fallback that
   returns something sensible without the LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

import catalog
import config as C
import llm
import nlp
import occasions as O
from chat_memory import chat_memory_mgr


# ═══════════════════════════════════════════════════════════════════════════
# Data contracts
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class AgentContext:
    """Everything an agent needs to compose a reply."""
    customer_id:  str
    channel:      str
    user_message: str
    first_name:   str
    segment:      str          # e.g. "loyalist"
    segment_label: str         # e.g. "Loyalist"
    mem0_context:  str         # semantic cross-channel memories
    raw_context:   str         # recent conversation lines
    intent:        str         # from nlp.classify_message
    sentiment:     str
    active_occasions: list     # from occasions.active_occasions(now)
    meta:          dict = field(default_factory=dict)


@dataclass
class AgentResponse:
    reply:       str
    agent_name:  str
    confidence:  float
    handoff_to:  str | None = None   # agent name to hand off to with context
    handoff_note: str | None = None  # extra context passed to next agent
    flags:       list[str] = field(default_factory=list)
    source:      str = "ai"          # "ai" | "template" | "handoff"


# ═══════════════════════════════════════════════════════════════════════════
# Base agent
# ═══════════════════════════════════════════════════════════════════════════

class BaseAgent:
    name: str = "base"
    description: str = ""
    trigger_intents: list[str] = []    # NLP intents that route here
    trigger_keywords: list[str] = []   # fast keyword pre-filter

    def confidence(self, ctx: AgentContext) -> float:
        """Return 0–1 confidence that this agent should handle the message."""
        score = 0.0
        if ctx.intent in self.trigger_intents:
            score += 0.55
        msg_lower = ctx.user_message.lower()
        for kw in self.trigger_keywords:
            if kw in msg_lower:
                score = min(1.0, score + 0.15)
        return round(min(1.0, score), 3)

    def respond(self, ctx: AgentContext) -> AgentResponse:
        raise NotImplementedError


# ═══════════════════════════════════════════════════════════════════════════
# Specialist agents
# ═══════════════════════════════════════════════════════════════════════════

class ShoppingAgent(BaseAgent):
    """Handles product discovery, cart questions, sizing, and availability.

    This agent knows the full catalog, can do real-time product search,
    and tailors recommendations based on the customer's taste profile
    from mem0 (e.g. "customer prefers blue kurtas in cotton").
    """
    name = "shopping"
    description = "Product discovery, recommendations, cart help, sizing advice"
    trigger_intents = ["browsing"]
    trigger_keywords = [
        "product", "show me", "find", "recommend", "cart", "add",
        "what do you have", "looking for", "outfit", "collection",
        "price", "kurta", "saree", "lehenga", "sherwani", "jacket",
        "cotton", "silk", "size", "fit", "available", "stock", "new",
        "trending", "diwali", "wedding", "festive", "summer",
    ]

    def confidence(self, ctx: AgentContext) -> float:
        base = super().confidence(ctx)
        # Boost if mem0 shows shopping history
        if "cart" in ctx.mem0_context.lower() or "wishlist" in ctx.mem0_context.lower():
            base = min(1.0, base + 0.1)
        return base

    def respond(self, ctx: AgentContext) -> AgentResponse:
        # Build occasion context for the prompt
        occ_line = ""
        if ctx.active_occasions:
            from occasions import headline
            occ = headline(ctx.active_occasions)
            if occ:
                occ_line = f"Active occasion: {occ.label} — {occ.theme}. "

        system = (
            "You are Epsi Kart's Shopping Assistant — an Indian fashion e-commerce brand ONLY. "
            "You help customers discover products from the Epsi Kart catalog block in context. "
            "Recommend ONLY items listed there by exact name. Never mention Patagonia, Nike, Zara, "
            "or any brand outside Epsi Kart. If nothing in the catalog fits, say it's not available "
            "and offer to notify them when it's back. Be concise (2-3 sentences)."
        )
        user = (
            f"Customer: {ctx.first_name} ({ctx.segment_label})\n"
            f"{occ_line}"
            f"Cross-channel context:\n{ctx.mem0_context or 'No prior history'}\n"
            f"Recent conversation:\n{ctx.raw_context or 'First message'}\n\n"
            f"Customer says: {ctx.user_message}"
        )
        reply = llm._chat(system, user, max_tokens=180, priority=True)
        if reply:
            return AgentResponse(reply=reply, agent_name=self.name, confidence=self.confidence(ctx))
        q = ctx.user_message.strip()
        if q:
            fallback = (
                f"Hi {ctx.first_name}! For \"{q}\" — I'd start with our festive saree & kurta edit "
                f"(silk, cotton, and fusion styles). Tell me your preferred colour or budget and I'll narrow it down."
            )
        else:
            fallback = (
                f"Hi {ctx.first_name}! I'd love to help you find something. "
                f"Are you looking for ethnic wear, western wear, or a specific occasion?"
            )
        return AgentResponse(reply=fallback, agent_name=self.name, confidence=self.confidence(ctx), source="template")


class StyleAgent(BaseAgent):
    """AI fashion stylist — outfit composition, occasion dressing, style tips.

    Collaborates with the vector recommender to compose hero + layer +
    accessory looks. Uses mem0 to recall stated style preferences.
    """
    name = "style"
    description = "Outfit composition, occasion styling, fashion advice"
    trigger_intents = ["browsing"]
    trigger_keywords = [
        "outfit", "look", "style", "what should i wear", "what to wear",
        "combination", "pair with", "match", "coordinate", "occasion",
        "diwali look", "wedding outfit", "party wear", "trend",
        "fashion", "stylist", "suggest a look", "capsule",
    ]

    def respond(self, ctx: AgentContext) -> AgentResponse:
        occ_labels = [o.label for o in ctx.active_occasions]
        occ_str = ", ".join(occ_labels) if occ_labels else "general styling"
        system = (
            "You are Epsi Kart's AI Stylist. You compose complete looks (hero item + layering + accessories) "
            "for Indian fashion shoppers. Reference the customer's stated preferences from memory. "
            "Be warm, specific, and inspiring. Keep it to 3-4 sentences max. "
            "If an occasion is active, tailor the look to it. Never invent brand names outside Epsi Kart."
        )
        user = (
            f"Customer: {ctx.first_name} ({ctx.segment_label})\n"
            f"Active occasions: {occ_str}\n"
            f"Style preferences from memory:\n{ctx.mem0_context or 'No stated preferences yet'}\n"
            f"Recent chat:\n{ctx.raw_context or ''}\n\n"
            f"Customer says: {ctx.user_message}"
        )
        reply = llm._chat(system, user, max_tokens=200, priority=True)
        if reply:
            return AgentResponse(reply=reply, agent_name=self.name, confidence=self.confidence(ctx))
        return AgentResponse(
            reply=f"Great question, {ctx.first_name}! For {occ_str}, I'd suggest starting with an ethnic hero piece — a kurta or anarkali set works beautifully. Add a dupatta and some jhumkas to complete the look.",
            agent_name=self.name, confidence=self.confidence(ctx), source="template",
        )


class OrderAgent(BaseAgent):
    """Handles order tracking, shipping questions, delivery ETA queries.

    In the demo, orders are synthetic — the agent acknowledges queries
    and routes to support when an actual order resolution is needed.
    """
    name = "order"
    description = "Order tracking, shipping, delivery queries"
    trigger_intents = ["complaint", "browsing"]
    trigger_keywords = [
        "order", "tracking", "delivery", "shipped", "where is", "when will",
        "dispatch", "courier", "package", "arrive", "status", "delayed",
        "not arrived", "still waiting", "days", "track my",
    ]

    def respond(self, ctx: AgentContext) -> AgentResponse:
        # Check if mem0 has prior order complaint context
        has_complaint = "complaint" in ctx.mem0_context.lower() or "shipping" in ctx.mem0_context.lower()

        system = (
            "You are Epsi Kart's Order Support agent. You help with order tracking and delivery questions. "
            "You don't have real-time logistics access in this demo, so acknowledge the query warmly, "
            "give a realistic ETA range (3-7 business days standard), and if the customer is frustrated "
            "(indicated by sentiment), offer to escalate to the support team. Be empathetic and brief."
        )
        user = (
            f"Customer: {ctx.first_name} ({ctx.segment_label}) — sentiment: {ctx.sentiment}\n"
            f"Prior context:\n{ctx.mem0_context or 'No prior order history'}\n"
            f"Customer says: {ctx.user_message}\n"
            f"{'Note: customer has a prior shipping complaint in their history.' if has_complaint else ''}"
        )
        reply = llm._chat(system, user, max_tokens=160, priority=True)
        if reply:
            # If sentiment is negative and we have a complaint, suggest escalation
            if ctx.sentiment == "negative":
                return AgentResponse(
                    reply=reply, agent_name=self.name, confidence=self.confidence(ctx),
                    handoff_to="support" if "escalate" in reply.lower() else None,
                )
            return AgentResponse(reply=reply, agent_name=self.name, confidence=self.confidence(ctx))

        fallback = (
            f"Hi {ctx.first_name}, I can see your concern about the delivery. "
            f"Standard orders typically take 3-7 business days. "
            f"I'll flag this to our support team to check your specific order — you'll hear back shortly!"
        )
        return AgentResponse(reply=fallback, agent_name=self.name, confidence=self.confidence(ctx), source="template")


class SupportAgent(BaseAgent):
    """Handles complaints, refund requests, policy questions, and escalations.

    Knows the policy KB. If the customer is severely frustrated or asks
    for a human, triggers handoff flag for the support team dashboard.
    """
    name = "support"
    description = "Complaints, refunds, policy, returns, escalation"
    trigger_intents = ["complaint", "opt_out", "price_objection"]
    trigger_keywords = [
        "refund", "return", "complaint", "terrible", "worst", "angry",
        "escalate", "human", "manager", "speak to", "cancel", "exchange",
        "broken", "damaged", "wrong", "disappointed", "unacceptable",
        "money back", "compensation", "policy", "consumer", "grievance",
    ]

    # Escalation threshold: if any of these patterns appear + negative sentiment
    _ESCALATION_TRIGGERS = re.compile(
        r'\b(human|agent|manager|escalat|call me|call back|phone|not acceptable|legal|consumer forum)\b',
        re.I,
    )

    def confidence(self, ctx: AgentContext) -> float:
        base = super().confidence(ctx)
        if ctx.sentiment == "negative":
            base = min(1.0, base + 0.20)
        return base

    def respond(self, ctx: AgentContext) -> AgentResponse:
        import policies
        # Match a policy to the query
        policy = policies.match_policy(ctx.intent)
        policy_block = (
            f"Applicable policy ({policy['title']}): {policy['text']}"
            if policy else "No specific policy matched — use general empathy and offer escalation."
        )

        should_escalate = bool(self._ESCALATION_TRIGGERS.search(ctx.user_message)) and ctx.sentiment == "negative"

        system = (
            "You are Epsi Kart's Customer Support agent. You handle complaints, refunds, returns, "
            "and policy questions. Be empathetic, clear, and ground your reply in the policy provided. "
            "Do NOT invent refund amounts or timelines not in the policy. If the customer asks for a "
            "human or is very upset, acknowledge it and say a human support agent will follow up."
        )
        user = (
            f"Customer: {ctx.first_name} ({ctx.segment_label}) — sentiment: {ctx.sentiment}\n"
            f"Customer history:\n{ctx.mem0_context or 'No prior history'}\n"
            f"{policy_block}\n\n"
            f"Customer says: {ctx.user_message}"
        )
        reply = llm._chat(system, user, max_tokens=200, priority=True)
        if not reply:
            reply = (
                f"I'm really sorry to hear that, {ctx.first_name}. "
                "Our team will look into this and get back to you within 24 hours. "
                "Could you share your order number so we can resolve this quickly?"
            )

        flags = ["escalation_requested"] if should_escalate else []
        return AgentResponse(
            reply=reply,
            agent_name=self.name,
            confidence=self.confidence(ctx),
            flags=flags,
            handoff_to="human_support" if should_escalate else None,
        )


class ProactiveAgent(BaseAgent):
    """Handles outbound proactive messaging: cart recovery, occasion offers, win-back.

    This agent is NOT invoked by inbound messages — it is called by the
    ExecutionAgent when the causal model decides to reach out. It generates
    the opening line for a WhatsApp conversation the bot is starting.
    """
    name = "proactive"
    description = "Cart recovery, occasion offers, proactive win-back"
    trigger_intents = []
    trigger_keywords = []

    def confidence(self, ctx: AgentContext) -> float:
        return 0.0   # never auto-selected by orchestrator

    def respond(self, ctx: AgentContext) -> AgentResponse:
        trigger = ctx.meta.get("trigger", "cart_recovery")
        product_name = ctx.meta.get("product_name")
        occ_theme = ctx.meta.get("occasion_theme")

        system = (
            "You write a short, warm, non-pushy WhatsApp opening message from Epsi Kart's AI assistant. "
            "1-2 sentences. No hype words. Use the customer's name. Reference the specific trigger."
        )
        extra = f" The item: {product_name}." if product_name else ""
        occ = f" Occasion: {occ_theme}." if occ_theme else ""
        user = (
            f"Customer: {ctx.first_name} ({ctx.segment_label}). "
            f"Trigger: {trigger}.{extra}{occ} "
            f"Customer memory: {ctx.mem0_context[:200] if ctx.mem0_context else 'No history yet'}"
        )
        reply = llm._chat(system, user, max_tokens=80, priority=True)
        if reply:
            return AgentResponse(reply=reply, agent_name=self.name, confidence=1.0)
        item_ref = f" the {product_name}" if product_name else " something you were looking at"
        return AgentResponse(
            reply=f"Hi {ctx.first_name}! Noticed you left{item_ref} behind — still interested?",
            agent_name=self.name, confidence=1.0, source="template",
        )


class ConciergeAgent(BaseAgent):
    """General-purpose fallback: greetings, chit-chat, ambiguous queries.

    Always available as the catch-all. Also handles opt-out messages
    gracefully by acknowledging and updating the signal registry.
    """
    name = "concierge"
    description = "Greetings, general queries, cross-channel continuity, catch-all"
    trigger_intents = ["browsing", "positive"]
    trigger_keywords = ["hi", "hello", "hey", "namaste", "help", "thanks", "thank you"]

    def confidence(self, ctx: AgentContext) -> float:
        # ConciergeAgent is a catch-all — baseline 0.3 so it always beats nothing
        return 0.3

    def respond(self, ctx: AgentContext) -> AgentResponse:
        system = (
            "You are Epsi Kart's Style Concierge — warm AI assistant for an Indian fashion brand ONLY. "
            "Use the Epsi Kart catalog in context; never invent products or external brands. "
            "If asked for something not in the catalog, apologise and say you'll notify when available. "
            "Be brief (2-3 sentences) and reply in the same language the customer used."
        )
        user = (
            f"Customer: {ctx.first_name} ({ctx.segment_label})\n"
            f"Channel: {ctx.channel}\n"
            f"Cross-channel context:\n{ctx.mem0_context or 'New customer — no history'}\n"
            f"Recent conversation:\n{ctx.raw_context or ''}\n\n"
            f"Customer says: {ctx.user_message}"
        )
        reply = llm._chat(system, user, max_tokens=160, priority=True)
        if reply:
            return AgentResponse(reply=reply, agent_name=self.name, confidence=self.confidence(ctx))
        q = ctx.user_message.strip()
        if q:
            fallback = (
                f"Hi {ctx.first_name}! You asked: \"{q}\" — I'm your Epsi Kart style assistant. "
                f"Ask me about outfits, orders, sizing, or what's trending this season."
            )
        else:
            fallback = (
                f"Hi {ctx.first_name}! Welcome to Epsi Kart — I'm your AI style assistant. "
                f"Ask me about outfits, your order, or what's trending this season!"
            )
        return AgentResponse(
            reply=fallback, agent_name=self.name, confidence=self.confidence(ctx), source="template",
        )


# ═══════════════════════════════════════════════════════════════════════════
# Orchestrator
# ═══════════════════════════════════════════════════════════════════════════

class OrchestratorAgent:
    """Routes inbound messages to the best specialist agent.

    Routing logic
    ─────────────
    1. NLP classifies intent + sentiment (fast, 60ms)
    2. Each agent reports its confidence score (pure Python, 1ms)
    3. mem0 customer history boosts confidence for the agent that handled
       this customer's dominant past intent (5ms cache hit / 300ms miss)
    4. Highest-confidence agent above MIN_CONFIDENCE threshold wins
    5. Agent responds; if it returns handoff_to, orchestrator re-routes once
    6. Output guardrail on the final reply

    MIN_CONFIDENCE = 0.35 — below this, ConciergeAgent handles everything
    """

    MIN_CONFIDENCE = 0.35

    def __init__(self):
        self.agents: list[BaseAgent] = [
            ShoppingAgent(),
            StyleAgent(),
            OrderAgent(),
            SupportAgent(),
            ConciergeAgent(),    # last — catch-all
        ]
        self._by_name: dict[str, BaseAgent] = {a.name: a for a in self.agents}
        # Separate proactive agent (not in normal routing)
        self.proactive = ProactiveAgent()

    def _mem0_boost(self, customer_id: str) -> dict[str, float]:
        """Read mem0 to infer dominant past intent and boost that agent."""
        boosts: dict[str, float] = {}
        try:
            ctx = chat_memory_mgr.cache.get(customer_id, "_agent_routing_")
            if ctx is None:
                from mem0_memory import mem0_store
                ctx = mem0_store.search(customer_id, "customer history preferences complaints orders", top_k=3)
                chat_memory_mgr.cache.set(customer_id, "_agent_routing_", ctx or "")
            if not ctx:
                return boosts
            ctx_lower = ctx.lower()
            if any(w in ctx_lower for w in ["cart", "wishlist", "browsed", "purchased", "product"]):
                boosts["shopping"] = 0.08
            if any(w in ctx_lower for w in ["outfit", "look", "style", "wearing"]):
                boosts["style"] = 0.08
            if any(w in ctx_lower for w in ["complaint", "refund", "return", "damaged", "support case"]):
                boosts["support"] = 0.10
            if any(w in ctx_lower for w in ["order", "shipping", "delivery", "tracking"]):
                boosts["order"] = 0.08
        except Exception:
            pass
        return boosts

    def route(
        self,
        customer_id: str,
        channel: str,
        user_message: str,
        first_name: str,
        segment: str,
        segment_label: str,
        mem0_context: str = "",
        raw_context: str = "",
        active_occasions: list | None = None,
        classification: dict | None = None,
    ) -> AgentResponse:
        """Route to the best agent and return its response."""
        from clock import CLOCK
        now_dt = CLOCK.now()
        active_occs = active_occasions or O.active_occasions(now_dt)

        # 1. NLP classify (skip if caller already classified — saves a Groq call)
        if classification is None:
            fast = channel == "whatsapp"
            classification = nlp.classify_message(user_message, fast=fast)
        intent    = classification.get("intent", "browsing")
        sentiment = classification.get("sentiment", "neutral")

        ctx = AgentContext(
            customer_id=customer_id,
            channel=channel,
            user_message=user_message,
            first_name=first_name,
            segment=segment,
            segment_label=segment_label,
            mem0_context=mem0_context,
            raw_context=raw_context,
            intent=intent,
            sentiment=sentiment,
            active_occasions=active_occs,
        )

        # 2. Score each agent
        mem0_boosts = self._mem0_boost(customer_id)
        scored: list[tuple[float, BaseAgent]] = []
        for agent in self.agents:
            score = agent.confidence(ctx) + mem0_boosts.get(agent.name, 0.0)
            scored.append((score, agent))
        scored.sort(key=lambda t: t[0], reverse=True)

        # 3. Select winner
        best_score, best_agent = scored[0]
        if best_score < self.MIN_CONFIDENCE:
            best_agent = self._by_name["concierge"]

        # 4. Get response
        response = best_agent.respond(ctx)

        # 5. Handle single-level handoff
        if response.handoff_to and response.handoff_to in self._by_name:
            target = self._by_name[response.handoff_to]
            ctx.meta["handoff_note"] = response.handoff_note or ""
            handoff_response = target.respond(ctx)
            handoff_response.flags = (response.flags or []) + (handoff_response.flags or [])
            handoff_response.source = "handoff"
            return handoff_response

        # 6. Output guardrail
        gr = chat_memory_mgr.check_output(response.reply, mem0_context)
        if not gr.passed:
            # Fall back to ConciergeAgent if output fails guardrail
            response = self._by_name["concierge"].respond(ctx)
            response.flags.append("output_guardrail_fallback")

        response.flags += gr.flags
        return response

    def handle_proactive(
        self,
        customer_id: str,
        channel: str,
        first_name: str,
        segment: str,
        segment_label: str,
        trigger: str,
        product_name: str | None = None,
        occasion_theme: str | None = None,
    ) -> AgentResponse:
        """Generate a proactive outbound message (cart recovery, offers)."""
        from mem0_memory import mem0_store
        from clock import CLOCK
        mem0_ctx = mem0_store.search(customer_id, "preferences history", top_k=3)
        ctx = AgentContext(
            customer_id=customer_id,
            channel=channel,
            user_message="",
            first_name=first_name,
            segment=segment,
            segment_label=segment_label,
            mem0_context=mem0_ctx,
            raw_context="",
            intent="browsing",
            sentiment="neutral",
            active_occasions=O.active_occasions(CLOCK.now()),
            meta={"trigger": trigger, "product_name": product_name, "occasion_theme": occasion_theme},
        )
        return self.proactive.respond(ctx)


# Singleton
orchestrator = OrchestratorAgent()
