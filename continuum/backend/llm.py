"""LLM layer — Perplexity (primary) or Groq (fallback) OpenAI-compatible chat.

Used for concierge replies, multi-agent routing, campaign copy, and summaries.
Template fallbacks keep the demo running if both providers are unavailable.
"""
from __future__ import annotations

import hashlib
import os
import re
import time

import requests
from dotenv import load_dotenv

import config as C

load_dotenv(C.ROOT / "backend" / ".env")

PPLX_API_KEY = os.environ.get("PPLX_API_KEY") or os.environ.get("PERPLEXITY_API_KEY")
PPLX_MODEL = os.environ.get("PPLX_MODEL", "sonar")
PPLX_URL = "https://api.perplexity.ai/chat/completions"

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

_CACHE_TTL_SECONDS = 45
_cache: dict[str, tuple[float, str]] = {}

_MAX_429_RETRIES = 2
_MAX_429_WAIT_SECONDS = 8.0
_PRIORITY_429_RETRIES = 5
_PRIORITY_429_WAIT_SECONDS = 35.0

# Perplexity sometimes appends citation markers — strip for WhatsApp/chat UX.
_CITE_RE = re.compile(r"\s*\[\d+\]")


def has_key() -> bool:
    return bool(PPLX_API_KEY or GROQ_API_KEY)


def provider_name() -> str:
    if PPLX_API_KEY:
        return "perplexity"
    if GROQ_API_KEY:
        return "groq"
    return "template-fallback"


def _active_model() -> str:
    return PPLX_MODEL if PPLX_API_KEY else GROQ_MODEL


def _cache_key(system: str, user: str) -> str:
    return hashlib.sha1(f"{provider_name()}|{_active_model()}|{system}|{user}".encode()).hexdigest()


def _retry_after_seconds(resp: requests.Response) -> float:
    ra = resp.headers.get("retry-after")
    try:
        return float(ra) if ra is not None else 2.0
    except (TypeError, ValueError):
        return 2.0


def _post_provider(
    url: str, key: str, provider: str, payload: dict, timeout: int, *, priority: bool = False,
) -> dict | None:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    max_retries = _PRIORITY_429_RETRIES if priority else _MAX_429_RETRIES
    max_wait = _PRIORITY_429_WAIT_SECONDS if priority else _MAX_429_WAIT_SECONDS
    for attempt in range(max_retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if resp.status_code == 429:
                wait = _retry_after_seconds(resp)
                if attempt < max_retries and 0 < wait <= max_wait:
                    time.sleep(wait + 0.2)
                    continue
                print(f"[llm] {provider} 429 (retry_after={wait}s) — using fallback")
                return None
            if not resp.ok:
                print(f"[llm] {provider} {resp.status_code}: {resp.text[:200]}")
                return None
            return resp.json()
        except requests.RequestException as exc:
            if attempt < max_retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            print(f"[llm] {provider} failed: {exc}")
            return None
    return None


def _post_chat(payload: dict, timeout: int, *, priority: bool = False) -> dict | None:
    """Perplexity first, Groq fallback."""
    if PPLX_API_KEY:
        data = _post_provider(PPLX_URL, PPLX_API_KEY, "perplexity", payload, timeout, priority=priority)
        if data:
            return data
    if GROQ_API_KEY:
        return _post_provider(GROQ_URL, GROQ_API_KEY, "groq", payload, timeout, priority=priority)
    return None


def _clean_reply(text: str) -> str:
    return _CITE_RE.sub("", text).strip()


def _chat(
    system: str, user: str, max_tokens: int = 200, temperature: float = 0.5,
    *, priority: bool = False,
) -> str | None:
    if not has_key():
        return None

    cache_key = _cache_key(system, user)
    cached = _cache.get(cache_key)
    if cached and (time.time() - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    data = _post_chat(
        {
            "model": _active_model(),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
        timeout=25 if priority else 20,
        priority=priority,
    )
    if not data:
        return None
    try:
        text = _clean_reply(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, AttributeError, TypeError):
        return None
    if text:
        _cache[cache_key] = (time.time(), text)
    return text or None


# ---------------------------------------------------------------------------
# Outbound marketing copy (Execution agent)
# ---------------------------------------------------------------------------
def draft_intervention_message(intervention_key: str, intervention_label: str, channel: str,
                                segment_label: str, first_name: str, predicted_rel_lift: float,
                                occasion_theme: str | None = None, product_name: str | None = None) -> tuple[str, str]:
    occasion_line = f" Tie it to the current theme: {occasion_theme}." if occasion_theme else ""
    product_line = f" Reference this specific item: {product_name}." if product_name else ""
    system = "You write short, warm, non-pushy brand messages for an Indian fashion e-commerce app. No hype words."
    user = (
        f"Write a {channel} message (1-2 sentences, no markdown) to {first_name}, a '{segment_label}' shopper "
        f"who just abandoned their cart. Intervention: {intervention_label}.{product_line}{occasion_line}"
    )
    text = _chat(system, user, max_tokens=80)
    if text:
        return text, "ai"
    fallback = {
        "cart_recovery_push": f"Hi {first_name}, you left something behind — want to finish checking out?",
        "personalized_email": f"Hi {first_name}, based on what you've browsed, we picked a few things you might like.",
        "sms_discount": f"Hi {first_name}, here's 10% off to complete your order today.",
        "retargeting_social": f"Still thinking it over, {first_name}? Here's a reminder of what you viewed.",
    }
    return fallback.get(intervention_key, f"Hi {first_name}, following up on your recent visit."), "template"


# ---------------------------------------------------------------------------
# Concierge replies (cross-channel chat)
# ---------------------------------------------------------------------------
def concierge_reply(first_name: str, segment_label: str, channel: str, context_summary: str,
                     user_message: str, history: list[dict] | None = None) -> tuple[str, str]:
    system = (
        "You are Epsi Kart's Style Assistant — a unified AI concierge for an Indian fashion brand. "
        "You maintain ONE persistent memory across all channels: the website shop, WhatsApp, and email "
        "support. The context below may contain facts extracted from ANY of these channels. "
        "Use this cross-channel knowledge naturally — e.g. if a customer complained about shipping via "
        "email, acknowledge it when they write on WhatsApp. Reply briefly (2-3 sentences), warmly, and "
        "in the same language the customer used. Never invent order or product details not in the context."
    )
    user = (
        f"Customer: {first_name} ({segment_label})\nCurrent channel: {channel}\n"
        f"Unified cross-channel context:\n{context_summary}\n\nCustomer's message: {user_message}\n"
    )
    text = _chat(system, user, max_tokens=160, priority=True)
    if text:
        return text, "ai"
    last_other = None
    for m in reversed(history or []):
        is_dict = isinstance(m, dict)
        ch = m.get("channel") if is_dict else m.channel
        role = m.get("role") if is_dict else m.role
        meta = m.get("meta") if is_dict else m.meta
        txt = m.get("text") if is_dict else m.text
        if ch != channel and role == "agent" and not (meta or {}).get("continuity"):
            last_other = txt
            break
    if last_other:
        fallback = (f"Hi {first_name}, picking up where we left off — earlier I mentioned: "
                    f"\"{last_other}\". How can I help from here?")
    else:
        fallback = f"Hi {first_name}, thanks for reaching out on {channel} — how can I help?"
    return fallback, "template"


# ---------------------------------------------------------------------------
# Proactive outreach on a conversational channel (e.g. WhatsApp), distinct
# from a marketing blast -- this is the agent initiating, not replying.
# ---------------------------------------------------------------------------
def proactive_concierge_message(first_name: str, segment_label: str, trigger: str,
                                  product_name: str | None, occasion_theme: str | None) -> tuple[str, str]:
    system = "You write a short, friendly proactive WhatsApp-style message from a fashion brand's AI assistant. No hype words, no emoji spam (max one emoji)."
    extra = f" The item in question: {product_name}." if product_name else ""
    occ = f" Current theme: {occasion_theme}." if occasion_theme else ""
    user = f"Customer: {first_name} ({segment_label}). Trigger: {trigger}.{extra}{occ} Write the opening message."
    text = _chat(system, user, max_tokens=80)
    if text:
        return text, "ai"
    return (f"Hi {first_name}! Noticed you were checking out "
            f"{product_name or 'something nice'} — want a hand completing it?"), "template"


# ---------------------------------------------------------------------------
# Context summarizer -- condenses a customer's raw cross-channel + behavior
# history into a compact profile other agents consume instead of raw logs.
# ---------------------------------------------------------------------------
def summarize_context(first_name: str, segment_label: str, behavior_lines: list[str],
                       conversation_lines: list[str]) -> tuple[str, str]:
    system = "You are a context-compaction agent. Summarize in 2-3 sentences, plain prose, no markdown, no invented facts."
    user = (
        f"Customer: {first_name} ({segment_label}).\n"
        f"Recent behavior:\n" + "\n".join(behavior_lines[-12:]) + "\n\n"
        f"Recent conversation (all channels):\n" + "\n".join(conversation_lines[-12:]) + "\n\n"
        "Summarize who this customer is right now and what they likely want."
    )
    text = _chat(system, user, max_tokens=140)
    if text:
        return text, "ai"
    tags = behavior_lines[-3:]
    fallback = f"{first_name} ({segment_label}) — recent activity: {'; '.join(tags) if tags else 'no recent activity'}."
    return fallback, "template"


# ---------------------------------------------------------------------------
# CRM campaign copy (occasion-aware)
# ---------------------------------------------------------------------------
def draft_campaign_copy(occasion_label: str, theme: str, product_names: list[str],
                         segment_label: str) -> tuple[str, str]:
    system = "You write short Indian e-commerce CRM campaign copy: punchy subject line + 1-2 line body. No markdown."
    user = (
        f"Occasion: {occasion_label}. Theme: {theme}. Target segment: {segment_label}. "
        f"Hero products: {', '.join(product_names[:3])}. Write 'Subject: ...' then 'Body: ...'."
    )
    text = _chat(system, user, max_tokens=120)
    if text:
        return text, "ai"
    fallback = f"Subject: {theme} is here!\nBody: Shop the {occasion_label} edit, picked for {segment_label} shoppers."
    return fallback, "template"


# ---------------------------------------------------------------------------
# Explainability -- plain-English narrative on top of the structured factor
# breakdown the dashboard already computes.
# ---------------------------------------------------------------------------
def chat_with_tools(messages: list[dict], tools: list[dict], max_tokens: int = 600) -> dict | None:
    """Tool-calling for the Supervisor agent. Groq preferred; Perplexity has no tools."""
    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    if GROQ_API_KEY:
        return _post_provider(GROQ_URL, GROQ_API_KEY, "groq", payload, timeout=20)
    return _post_chat({"model": _active_model(), "messages": messages, "temperature": 0.2, "max_tokens": max_tokens}, 20)


def style_rationale(first_name: str, segment_label: str, occasion_label: str | None,
                     item_names: list[str]) -> tuple[str, str]:
    system = "You are a fashion stylist for an Indian clothing brand. In 2 sentences, explain why these pieces work together as a look. No markdown, no invented items."
    occ = f" for {occasion_label}" if occasion_label else ""
    user = f"Customer: {first_name} ({segment_label}). Look{occ}: {', '.join(item_names)}."
    text = _chat(system, user, max_tokens=100)
    if text:
        return text, "ai"
    return (f"A {('' if not occasion_label else occasion_label + ' ')}look built around "
            f"{', '.join(item_names)} — picked to match {first_name}'s taste profile."), "template"


def draft_support_reply(first_name: str, segment_label: str, subject: str, body: str, case_type: str,
                         policy_title: str | None, policy_text: str | None, context_summary: str) -> tuple[str, str]:
    system = (
        "You are a customer support agent for an Indian fashion e-commerce brand, drafting an email "
        "reply for a human support rep to review and send. Be empathetic, concise, and state next steps "
        "clearly. Ground your reply ONLY in the policy provided -- do not invent refund amounts, "
        "timelines, or terms not in the policy. If no policy is given, ask a clarifying question instead "
        "of guessing."
    )
    policy_block = f"Applicable policy ({policy_title}): {policy_text}" if policy_text else "No specific policy matched -- ask a clarifying question."
    user = (
        f"Customer: {first_name} ({segment_label}).\n"
        f"Case type: {case_type}\nSubject: {subject}\nCustomer's email:\n{body}\n\n"
        f"{policy_block}\n\nCustomer context (other channels):\n{context_summary}\n\n"
        "Write the reply email body only (no subject line, no markdown)."
    )
    text = _chat(system, user, max_tokens=220)
    if text:
        return text, "ai"
    fallback = (
        f"Hi {first_name},\n\nThanks for reaching out. "
        + (f"Per our policy: {policy_text}" if policy_text else "Could you share a bit more detail so we can help?")
        + "\n\nLet us know if you have any other questions.\n\nBest,\nCustomer Support"
    )
    return fallback, "template"


def explain_decision(factors: dict) -> tuple[str, str]:
    system = "You are an explainable-AI narrator. In 2 sentences, explain a marketing AI's decision using ONLY the given factors. No invented numbers."
    user = "Factors:\n" + "\n".join(f"- {k}: {v}" for k, v in factors.items())
    text = _chat(system, user, max_tokens=120)
    if text:
        return text, "ai"
    return (f"Predicted lift {factors.get('predicted_rel_lift', '?')} drove the choice of "
            f"{factors.get('intervention_label', 'this action')}; occasion match: "
            f"{factors.get('occasion_match', 'none')}; guardrails: {factors.get('guardrail_status', 'ok')}."), "template"
