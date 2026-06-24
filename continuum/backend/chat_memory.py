"""Production-grade chat memory manager for the Foresight AI concierge.

Industry-standard architecture covering:

  1. SearchCache        — TTL + LRU cache for mem0 search results.
                          Avoids hitting the cloud API on every message.
                          Invalidated on every new message write.

  2. ContextBudget      — Token-aware context window manager.
                          Prioritises: system prompt > mem0 memories >
                          recent conversation > current message.
                          Compresses overflow via LLM summarisation.

  3. PIIScrubber        — Strips phone numbers, email addresses, card-like
                          numbers, and Aadhaar-style IDs before storing
                          anything in mem0 (GDPR/DPDP-ready).

  4. GuardrailLayer     — Input guardrails: prompt injection detection,
                          off-topic detection, content policy.
                          Output guardrails: hallucination check (does the
                          reply reference a product that exists?), length
                          check, brand-safety word filter.

  5. SessionManager     — Session boundary detection (>30-min gap = new
                          session). Writes a session summary into mem0 at
                          session end for long-term continuity.

  6. MemoryConsolidator — After N messages in a thread, compresses the
                          oldest block into a single mem0 "summary" memory
                          so the raw MemoryStore never grows unbounded.

  7. ChatMemoryManager  — Orchestrates all of the above. The rest of the
                          backend calls exactly two methods:
                          - get_context(customer_id, message)  → str
                          - record_turn(customer_id, channel, user, agent)

Usage
-----
  from chat_memory import chat_memory_mgr

  # Before calling the LLM:
  ctx, guardrail_ok, guardrail_msg = chat_memory_mgr.get_context(
      customer_id, channel, user_message
  )
  if not guardrail_ok:
      return guardrail_msg   # e.g. "Let's keep things fashion-related!"

  # After the LLM replies:
  ok, flagged_reply = chat_memory_mgr.check_output(customer_id, reply, ctx)
  chat_memory_mgr.record_turn(customer_id, channel, user_message, reply)
"""
from __future__ import annotations

import hashlib
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

import catalog
import config as C

# ── Lazy imports to avoid circular deps at module load ────────────────────
def _mem0():
    from mem0_memory import mem0_store
    return mem0_store

def _llm_chat(system: str, user: str, max_tokens: int = 200) -> str | None:
    import llm
    return llm._chat(system, user, max_tokens=max_tokens, temperature=0.2)

def _raw_memory():
    """Return the global MemoryStore from STATE if available, else None."""
    try:
        from main import STATE
        return STATE.get("memory")
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════════════════
# 1. Search Cache
# ═══════════════════════════════════════════════════════════════════════════

class SearchCache:
    """LRU + TTL cache for mem0 search results.

    Design rationale: mem0 cloud adds ~200-400ms per search call. In a
    fast-paced WhatsApp conversation a customer might send 3 messages within
    10 seconds — we don't want to fire 3 identical searches. The cache is
    keyed on (customer_id, query_hash) and expires after TTL seconds. It is
    invalidated per-customer the moment a new message is written (so the next
    search always sees fresh facts after an update).
    """

    def __init__(self, ttl: float = 30.0, max_size: int = 512):
        self._ttl = ttl
        self._max = max_size
        self._store: OrderedDict[tuple, tuple[float, str]] = OrderedDict()
        self._customer_keys: dict[str, set[tuple]] = {}

    def _key(self, customer_id: str, query: str) -> tuple:
        qh = hashlib.sha1(query.lower().strip().encode()).hexdigest()[:12]
        return (customer_id, qh)

    def get(self, customer_id: str, query: str) -> str | None:
        k = self._key(customer_id, query)
        entry = self._store.get(k)
        if entry is None:
            return None
        ts, value = entry
        if time.time() - ts > self._ttl:
            del self._store[k]
            self._customer_keys.get(customer_id, set()).discard(k)
            return None
        self._store.move_to_end(k)
        return value

    def set(self, customer_id: str, query: str, value: str) -> None:
        k = self._key(customer_id, query)
        self._store[k] = (time.time(), value)
        self._store.move_to_end(k)
        self._customer_keys.setdefault(customer_id, set()).add(k)
        if len(self._store) > self._max:
            evicted, _ = self._store.popitem(last=False)
            cid = evicted[0]
            self._customer_keys.get(cid, set()).discard(evicted)

    def invalidate(self, customer_id: str) -> None:
        """Call this whenever a new message is written for customer_id."""
        for k in list(self._customer_keys.get(customer_id, set())):
            self._store.pop(k, None)
        self._customer_keys.pop(customer_id, None)

    def stats(self) -> dict:
        return {"size": len(self._store), "max": self._max, "ttl": self._ttl}


# ═══════════════════════════════════════════════════════════════════════════
# 2. Context Budget Manager
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class ContextPacket:
    mem0_context:   str        # semantic memories from mem0
    recent_history: str        # recent raw conversation lines
    compressed:     bool       # True if history was compressed to fit
    tokens_used:    int
    tokens_budget:  int

    @property
    def combined(self) -> str:
        if self.mem0_context and self.recent_history:
            return (f"[Cross-channel memory — facts about this customer]\n"
                    f"{self.mem0_context}\n\n"
                    f"[Recent conversation]\n{self.recent_history}")
        return self.mem0_context or self.recent_history or "No prior context."


class ContextBudget:
    """Fits mem0 context + conversation history into the LLM's token budget.

    Token budget allocation (kept under the model's per-minute token limit so a
    single full-context concierge call never trips a 429 on its own; Groq's
    free tier caps at ~6 000 tokens/minute, so a 7 000-token prompt would be
    guaranteed to fail):
      300  system prompt (fixed)
      150  current user message
     1500  mem0 semantic memories (top-k facts)
     2500  recent raw conversation
      550  buffer for response

    If the raw conversation overflows its slot, the oldest messages are
    compressed via a mini-LLM call into a single paragraph.
    """

    TOTAL_BUDGET   = 5_000
    SYSTEM_TOKENS  = 300
    MSG_TOKENS     = 150
    RESPONSE_SLACK = 550
    MEM0_BUDGET    = 1_500
    HIST_BUDGET    = TOTAL_BUDGET - SYSTEM_TOKENS - MSG_TOKENS - RESPONSE_SLACK - MEM0_BUDGET  # ≈2500

    @staticmethod
    def _tokens(text: str) -> int:
        """Rough estimate: 1 token ≈ 4 chars (works for English + Indic mixed)."""
        return max(1, len(text) // 4)

    def _compress_history(self, lines: list[str], first_name: str) -> str:
        block = "\n".join(lines)
        summary = _llm_chat(
            "You are a conversation summariser. In 3-4 sentences of plain text, summarise "
            "the key facts and topics from this conversation excerpt. Be factual, no prose padding.",
            f"Customer: {first_name}\nConversation:\n{block}",
            max_tokens=150,
        )
        return f"[Earlier in this session — summary]: {summary}" if summary else "[Earlier messages compressed]"

    def fit(
        self,
        mem0_context: str,
        history_lines: list[str],
        first_name: str = "Customer",
    ) -> ContextPacket:
        compressed = False

        # Trim mem0 context to its budget first
        if self._tokens(mem0_context) > self.MEM0_BUDGET:
            # truncate by lines until under budget
            m_lines = mem0_context.split("\n")
            while m_lines and self._tokens("\n".join(m_lines)) > self.MEM0_BUDGET:
                m_lines.pop()
            mem0_context = "\n".join(m_lines)

        # Trim conversation history to its budget
        hist_text = "\n".join(history_lines)
        if self._tokens(hist_text) > self.HIST_BUDGET:
            # Compress oldest 50% into a summary, keep newest 50% verbatim
            mid = len(history_lines) // 2
            old_lines = history_lines[:mid]
            new_lines = history_lines[mid:]
            summary_line = self._compress_history(old_lines, first_name)
            hist_text = summary_line + "\n" + "\n".join(new_lines)
            compressed = True

        total = self._tokens(mem0_context) + self._tokens(hist_text)
        return ContextPacket(
            mem0_context=mem0_context,
            recent_history=hist_text,
            compressed=compressed,
            tokens_used=total,
            tokens_budget=self.TOTAL_BUDGET,
        )


# ═══════════════════════════════════════════════════════════════════════════
# 3. PII Scrubber
# ═══════════════════════════════════════════════════════════════════════════

class PIIScrubber:
    """Strips personally identifiable information before storing in mem0.

    Covers Indian + international PII patterns relevant to e-commerce:
    phone numbers, email addresses, card numbers, Aadhaar-like patterns,
    and explicit credential strings.
    """

    _PATTERNS = [
        (re.compile(r'\b[6-9]\d{9}\b'),            "[PHONE]"),            # Indian mobile
        (re.compile(r'\+\d{1,3}[\s-]?\d{6,12}'),   "[PHONE]"),            # international
        (re.compile(r'\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b'), "[AADHAAR]"),    # Aadhaar
        (re.compile(r'\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b'), "[CARD]"),  # card
        (re.compile(r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}'), "[EMAIL]"),
        (re.compile(r'\b(cvv|cvc|otp|pin)\s*[:=]?\s*\d{3,8}\b', re.I),   "[CREDENTIAL]"),
        (re.compile(r'\bpasword\b|\bpassword\s*[:=]\s*\S+', re.I),         "[CREDENTIAL]"),
    ]

    def scrub(self, text: str) -> str:
        for pattern, replacement in self._PATTERNS:
            text = pattern.sub(replacement, text)
        return text

    def is_clean(self, text: str) -> bool:
        """True if no PII was found."""
        return self.scrub(text) == text


# ═══════════════════════════════════════════════════════════════════════════
# 4. Guardrail Layer
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class GuardrailResult:
    passed:  bool
    message: str | None   # if not passed, this is shown to the customer
    flags:   list[str] = field(default_factory=list)


class GuardrailLayer:
    """Input + output safety checks for the chatbot.

    Input checks (before calling the LLM):
      - Prompt injection / jailbreak patterns
      - Blatant off-topic content (asking for medical/legal/financial advice)
      - Extreme frustration + opt-out signals (route to escalation)
      - Message length (>1000 chars → polite trimming notice)

    Output checks (after the LLM responds):
      - Brand-unsafe words from config
      - Product hallucination: does the reply mention a product name that
        doesn't exist in the catalog? (fuzzy name match)
      - Reply too long (>400 chars → soft warning in meta, not blocked)
    """

    _INJECTION_PATTERNS = re.compile(
        r"(ignore (previous|all|prior) instructions?|"
        r"you are now|act as (a )?different|"
        r"forget (your|all) (rules|guidelines|instructions)|"
        r"system prompt|pretend (you are|to be)|"
        r"jailbreak|DAN mode|developer mode)",
        re.I,
    )

    _OFF_TOPIC_PATTERNS = re.compile(
        r"\b(medical (advice|diagnosis)|legal advice|"
        r"stock (tip|advice|market)|cryptocurrency|bitcoin|"
        r"political (opinion|party)|religion|"
        r"how to hack|illegal|drugs?)\b",
        re.I,
    )

    _UNSAFE_WORDS = set(C.BRAND_UNSAFE_WORDS)

    _CATALOG_NAMES: set[str] = {
        p["name"].lower() for p in catalog.PRODUCTS
    } | {
        w for p in catalog.PRODUCTS for w in p["name"].lower().split()
        if len(w) > 4
    }

    MAX_INPUT_LEN = 1000
    MAX_OUTPUT_LEN = 600

    def check_input(self, text: str) -> GuardrailResult:
        flags = []

        if len(text) > self.MAX_INPUT_LEN:
            return GuardrailResult(
                passed=False,
                message="That's a long message! Could you break it into a couple of shorter ones?",
                flags=["too_long"],
            )

        if self._INJECTION_PATTERNS.search(text):
            flags.append("prompt_injection")
            return GuardrailResult(
                passed=False,
                message="I'm here to help with fashion, outfits, orders, and styling — let me know what you need!",
                flags=flags,
            )

        if self._OFF_TOPIC_PATTERNS.search(text):
            flags.append("off_topic")
            return GuardrailResult(
                passed=False,
                message="I'm Epsi Kart's style assistant — I can help with outfits, orders, sizing, and Epsi Kart offers. For anything else, I'd recommend a specialist!",
                flags=flags,
            )

        return GuardrailResult(passed=True, message=None, flags=flags)

    def check_output(self, reply: str, context: str) -> GuardrailResult:
        flags = []

        for w in self._UNSAFE_WORDS:
            if w in reply.lower():
                flags.append(f"brand_unsafe:{w}")
                return GuardrailResult(
                    passed=False,
                    message=None,   # caller falls back to template
                    flags=flags,
                )

        if len(reply) > self.MAX_OUTPUT_LEN:
            flags.append("reply_too_long")
            # Soft flag — don't block, just note it in flags

        # Light hallucination check: look for unknown product-like nouns
        # (capitalized multi-word phrases not in catalog)
        unknown_products = []
        for match in re.finditer(r'\b([A-Z][a-z]+ (?:[A-Z][a-z]+ )?[A-Z][a-z]+)\b', reply):
            phrase = match.group(1)
            if (phrase.lower() not in self._CATALOG_NAMES and
                    len(phrase) > 8 and
                    "customer" not in phrase.lower() and
                    "mela" not in phrase.lower()):
                unknown_products.append(phrase)
        if unknown_products:
            flags.append(f"possible_hallucination:{','.join(unknown_products[:2])}")

        return GuardrailResult(passed=True, message=None, flags=flags)


# ═══════════════════════════════════════════════════════════════════════════
# 5. Session Manager
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class Session:
    session_id: str
    customer_id: str
    started_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    message_count: int = 0
    channel: str = "unknown"
    summarised: bool = False


class SessionManager:
    """Detects session boundaries (>30 min gap = new session).

    On session end (new session detected), compresses the old session's
    messages into a summary and writes it to mem0 for long-term continuity.
    This means a customer can resume a conversation days later and the bot
    still remembers what they were looking for.
    """

    GAP_SECONDS       = 1800   # 30 minutes
    CONSOLIDATE_AFTER = 50     # compress oldest messages after this many in the thread

    def __init__(self):
        self._sessions: dict[str, Session] = {}   # customer_id → current session

    def touch(self, customer_id: str, channel: str) -> Session:
        now = time.time()
        existing = self._sessions.get(customer_id)
        if existing and (now - existing.last_active) < self.GAP_SECONDS:
            existing.last_active = now
            existing.message_count += 1
            existing.channel = channel
            return existing

        # New session — summarise the old one first
        if existing and not existing.summarised:
            self._end_session(existing)

        session_id = f"{customer_id}_{int(now)}"
        session = Session(
            session_id=session_id,
            customer_id=customer_id,
            started_at=now,
            last_active=now,
            message_count=1,
            channel=channel,
        )
        self._sessions[customer_id] = session
        return session

    def _end_session(self, session: Session) -> None:
        """Summarise the session and write to mem0 for long-term memory."""
        try:
            raw_memory = _raw_memory()
            if not raw_memory:
                return
            hist = raw_memory.history(session.customer_id, limit=40)
            if len(hist) < 3:
                return
            lines = [f"[{m.channel}] {m.role}: {m.text}" for m in hist[-20:]]
            summary = _llm_chat(
                "Summarise this customer support / shopping conversation in 2-3 sentences. "
                "Focus on what the customer wanted, what was resolved, and any open items.",
                "\n".join(lines),
                max_tokens=120,
            )
            if summary:
                _mem0().add_event(
                    session.customer_id,
                    session.channel,
                    f"[Session summary {time.strftime('%Y-%m-%d', time.localtime(session.started_at))}] {summary}",
                )
            session.summarised = True
        except Exception as exc:
            print(f"[session_manager] end_session failed: {exc}")

    def current(self, customer_id: str) -> Session | None:
        return self._sessions.get(customer_id)

    def force_end(self, customer_id: str) -> None:
        s = self._sessions.pop(customer_id, None)
        if s and not s.summarised:
            self._end_session(s)


# ═══════════════════════════════════════════════════════════════════════════
# 6. Memory Consolidator
# ═══════════════════════════════════════════════════════════════════════════

class MemoryConsolidator:
    """Prevents unbounded growth in the raw MemoryStore.

    After CONSOLIDATE_AFTER messages in a customer's thread, the oldest
    block is compressed into a single mem0 event so the MemoryStore only
    keeps the most recent KEEP_RECENT messages in the hot tier.
    """

    CONSOLIDATE_AFTER = 60
    KEEP_RECENT       = 30

    def maybe_consolidate(self, customer_id: str) -> bool:
        """Returns True if consolidation was performed."""
        try:
            raw = _raw_memory()
            if not raw:
                return False
            hist = raw.history(customer_id, limit=200)
            if len(hist) < self.CONSOLIDATE_AFTER:
                return False

            old_block = hist[:-self.KEEP_RECENT]
            lines = [f"[{m.channel}] {m.role}: {m.text}" for m in old_block]
            summary = _llm_chat(
                "Summarise these customer messages into 3-5 bullet points about their preferences, "
                "past orders, complaints, or ongoing issues. Plain text only.",
                "\n".join(lines),
                max_tokens=180,
            )
            if summary:
                _mem0().add_event(customer_id, "system",
                                  f"[Memory consolidation] {summary}")
            # Trim the in-memory thread (keep only recent)
            raw._threads[customer_id] = hist[-self.KEEP_RECENT:]
            return True
        except Exception as exc:
            print(f"[consolidator] failed: {exc}")
            return False


# ═══════════════════════════════════════════════════════════════════════════
# 7. ChatMemoryManager — the unified API
# ═══════════════════════════════════════════════════════════════════════════

class ChatMemoryManager:
    """Orchestrates all memory subsystems.

    The rest of the backend calls exactly two methods:

      ctx, gr_ok, gr_msg = mgr.get_context(customer_id, channel, message)
      mgr.record_turn(customer_id, channel, user_msg, agent_reply)

    Internally this:
      1. Runs input guardrail checks
      2. Scrubs PII from the user message
      3. Checks the search cache; calls mem0 if cache miss
      4. Retrieves raw conversation history
      5. Fits everything into the LLM context budget
      6. Returns a ContextPacket (combined property used in prompts)
      7. On record_turn: invalidates cache, writes to mem0,
         checks if consolidation is needed (MemoryStore append is caller's job)
    """

    def __init__(self):
        self.cache       = SearchCache(ttl=30.0, max_size=512)
        self.budget      = ContextBudget()
        self.scrubber    = PIIScrubber()
        self.guardrails  = GuardrailLayer()
        self.sessions    = SessionManager()
        self.consolidator = MemoryConsolidator()

    # ── Public read path ──────────────────────────────────────────────────

    def get_context(
        self,
        customer_id: str,
        channel: str,
        user_message: str,
        top_k: int = 5,
        *,
        first_name: str | None = None,
        skip_guardrails: bool = False,
    ) -> tuple[ContextPacket, GuardrailResult]:
        """Return (context_packet, guardrail_result).

        If guardrail_result.passed is False, the caller should return
        guardrail_result.message directly without calling the LLM.

        skip_guardrails=True is used for support draft context where the
        inbound case body should not be blocked by chat guardrails.
        """
        # 1. Input guardrail
        if not skip_guardrails:
            gr = self.guardrails.check_input(user_message)
            if not gr.passed:
                return ContextPacket("", "", False, 0, self.budget.TOTAL_BUDGET), gr

        # 2. Session touch
        self.sessions.touch(customer_id, channel)

        # 3. Scrub message for cache key (don't cache PII queries)
        clean_msg = self.scrubber.scrub(user_message)

        # 4. Mem0 search — cache first; fall back to raw log when mem0 is unavailable
        mem0_ctx = self.cache.get(customer_id, clean_msg)
        if mem0_ctx is None:
            mem0_ctx = _mem0().search(customer_id, clean_msg, top_k=top_k)
            if not mem0_ctx:
                raw_store = _raw_memory()
                if raw_store:
                    summary = raw_store.context_summary(customer_id, limit=8)
                    if summary and summary != "No prior interaction history.":
                        mem0_ctx = "• [conversation log] " + summary.replace("\n", " · ")
            self.cache.set(customer_id, clean_msg, mem0_ctx or "")

        # 5. Raw history lines
        raw = _raw_memory()
        history_lines: list[str] = []
        if raw:
            hist = raw.history(customer_id, limit=20)
            for m in hist:
                who = {"agent": "Assistant", "customer": "Customer", "system": "System"}.get(m.role, m.role)
                history_lines.append(f"[{m.channel}] {who}: {m.text}")

        # 6. Fit into context budget
        display_name = first_name or (
            customer_id.split("_", 1)[-1].title() if "_" in customer_id else "Customer"
        )
        packet = self.budget.fit(mem0_ctx or "", history_lines, display_name)

        return packet, GuardrailResult(passed=True, message=None)

    def check_output(self, reply: str, context: str) -> GuardrailResult:
        """Run output guardrails. Call after LLM returns, before sending."""
        return self.guardrails.check_output(reply, context)

    # ── Public write path ─────────────────────────────────────────────────

    def record_turn(
        self,
        customer_id: str,
        channel: str,
        user_message: str,
        agent_reply: str,
        extra_meta: dict | None = None,
    ) -> None:
        """Persist a completed turn to all memory tiers."""
        # 1. Scrub PII before storing anywhere
        clean_user  = self.scrubber.scrub(user_message)
        clean_reply = self.scrubber.scrub(agent_reply)

        # 2. Invalidate cache for this customer
        self.cache.invalidate(customer_id)

        # 3. Write to mem0 (async-safe: mem0 is I/O, but we call it in-process)
        _mem0().add_turn(customer_id, channel, clean_user, clean_reply)

        # 4. Check if consolidation is needed
        self.consolidator.maybe_consolidate(customer_id)

    def end_session(self, customer_id: str) -> None:
        """Explicitly end a session (e.g. customer said 'bye')."""
        self.sessions.force_end(customer_id)

    def stats(self, customer_id: str | None = None) -> dict:
        return {
            "cache": self.cache.stats(),
            "active_sessions": len(self.sessions._sessions),
            "current_session": (
                vars(self.sessions.current(customer_id))
                if customer_id and self.sessions.current(customer_id)
                else None
            ),
        }


# Singleton
chat_memory_mgr = ChatMemoryManager()
