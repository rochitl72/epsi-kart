"""Unified semantic memory layer powered by mem0.

This is the intelligence upgrade over the raw MemoryStore: instead of storing
and replaying raw message logs, mem0 extracts structured facts from every
interaction and makes them searchable across ALL channels — WhatsApp, shop
events, email support, and agent outbound messages all land in the same
per-customer knowledge base.

What mem0 automatically extracts and stores:
  "Customer is interested in Diwali kurtas and ethnic wear"
  "Customer prefers Hindi language"
  "Customer has an open shipping complaint (email support)"
  "Customer abandoned a cart with a Blue Bandhani Kurta on June 23"
  "Customer opted out of marketing messages via WhatsApp"

When the concierge replies to a WhatsApp message, it searches this store and
gets back the most relevant facts — not just the last 8 raw lines — so it
can say "I see your kurta order hasn't arrived yet, shall I check on that?"
even if the complaint came in through the email support tab.

Configuration:
  Priority 1 — MEM0_API_KEY set → mem0 cloud (zero-ops, recommended for demo)
  Priority 2 — local mode: Groq LLM + local Chroma vector store (no extra keys)
  Priority 3 — graceful no-op fallback if neither is available

Usage:
  from mem0_memory import mem0_store

  # After every conversation turn:
  mem0_store.add_turn(customer_id, channel, user_text, agent_reply)

  # Before generating a reply:
  context = mem0_store.search(customer_id, user_text)

  # For shop/support events:
  mem0_store.add_event(customer_id, channel, "Added Blue Kurta to cart")
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_GROQ_KEY   = os.environ.get("GROQ_API_KEY")
_MEM0_KEY   = os.environ.get("MEM0_API_KEY")
_GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant")
_DATA_DIR   = Path(__file__).resolve().parent.parent / "data"
_DATA_DIR.mkdir(parents=True, exist_ok=True)

# Track recent mem0 failures so dashboards can surface degraded memory.
_last_error: str | None = None
_error_count: int = 0


def _is_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(k in msg for k in ("429", "quota", "rate limit", "too many requests"))


def _mem0_call(fn, *args, **kwargs):
    """Run a mem0 API call with one retry on quota/rate-limit errors."""
    global _last_error, _error_count
    for attempt in range(2):
        try:
            result = fn(*args, **kwargs)
            _last_error = None
            return result
        except Exception as exc:
            _last_error = str(exc)
            _error_count += 1
            if attempt == 0 and _is_quota_error(exc):
                time.sleep(1.5)
                continue
            raise


# ---------------------------------------------------------------------------
# Build mem0 client — cloud → local → no-op
# ---------------------------------------------------------------------------

def _build_client():
    """Return a mem0 Memory client, or None if mem0 is not available."""
    try:
        from mem0 import MemoryClient, Memory  # noqa: F401
    except ImportError:
        print("[mem0] mem0ai not installed — run: pip install mem0ai")
        return None

    # ── Cloud mode (mem0 managed, zero ops) ────────────────────────────────
    if _MEM0_KEY:
        try:
            from mem0 import MemoryClient
            client = MemoryClient(api_key=_MEM0_KEY)
            print("[mem0] ✓ cloud mode (MEM0_API_KEY)")
            return client
        except Exception as exc:
            print(f"[mem0] cloud init failed: {exc}, trying local mode")

    # ── Local mode (Groq LLM + Chroma vector store, no extra keys) ─────────
    if _GROQ_KEY:
        try:
            from mem0 import Memory
            config = {
                "llm": {
                    "provider": "groq",
                    "config": {
                        "model": _GROQ_MODEL,
                        "api_key": _GROQ_KEY,
                        "temperature": 0.1,
                        "max_tokens": 2000,
                    },
                },
                "embedder": {
                    "provider": "huggingface",
                    "config": {
                        # Small, fast, no GPU needed — downloads ~90 MB once
                        "model": "multi-qa-MiniLM-L6-cos-v1",
                    },
                },
                "vector_store": {
                    "provider": "chroma",
                    "config": {
                        "collection_name": "foresight_memories",
                        "path": str(_DATA_DIR / "chroma_db"),
                    },
                },
            }
            client = Memory.from_config(config)
            print("[mem0] ✓ local mode (Groq + Chroma)")
            return client
        except Exception as exc:
            print(f"[mem0] local init failed: {exc}")

    print("[mem0] ⚠ no client available — set MEM0_API_KEY or GROQ_API_KEY")
    return None


_client = _build_client()


# ---------------------------------------------------------------------------
# Normalised API used by the rest of the backend
# ---------------------------------------------------------------------------

class Mem0Store:
    """Thin wrapper around mem0 that:
      - degrades gracefully if mem0 is unavailable
      - tags every memory with a channel so queries can filter if needed
      - provides a single string context_for(customer_id, query) used by LLMs
    """

    def __init__(self, client=None):
        self._c = client
        self._available = client is not None

    def available(self) -> bool:
        return self._available

    def health(self) -> dict:
        return {
            "available": self._available,
            "last_error": _last_error,
            "error_count": _error_count,
        }

    # ── Write paths ────────────────────────────────────────────────────────

    def add_turn(
        self,
        customer_id: str,
        channel: str,
        user_text: str,
        agent_reply: str,
    ) -> None:
        """Store a completed conversation turn (user message + agent reply)."""
        if not self._available:
            return
        try:
            messages = [
                {"role": "user",      "content": user_text},
                {"role": "assistant", "content": agent_reply},
            ]
            _mem0_call(
                self._c.add,
                messages,
                user_id=customer_id,
                metadata={"channel": channel, "source": "foresight"},
            )
        except Exception as exc:
            print(f"[mem0] add_turn failed: {exc}")

    def add_event(
        self,
        customer_id: str,
        channel: str,
        event_text: str,
    ) -> None:
        """Store a system event (shop action, support case open, opt-out)."""
        if not self._available:
            return
        try:
            _mem0_call(
                self._c.add,
                [{"role": "system", "content": event_text}],
                user_id=customer_id,
                metadata={"channel": channel, "source": "foresight", "type": "event"},
            )
        except Exception as exc:
            print(f"[mem0] add_event failed: {exc}")

    # ── Read path ──────────────────────────────────────────────────────────

    def search(
        self,
        customer_id: str,
        query: str,
        top_k: int = 5,
    ) -> str:
        """Return a bullet-list string of the most relevant memories for this
        customer, given the current query.  Returns empty string on failure.

        This is the string injected into the concierge / Strategist prompt as
        "What we already know about this customer across all channels."
        """
        if not self._available:
            return ""
        try:
            # mem0 cloud API v2: user_id goes in filters, not top-level
            try:
                results = _mem0_call(
                    self._c.search,
                    query=query,
                    filters={"user_id": customer_id},
                    limit=top_k,
                )
            except TypeError:
                # Fallback for older local Memory API
                results = _mem0_call(
                    self._c.search,
                    query=query,
                    user_id=customer_id,
                    limit=top_k,
                )
            # Both cloud and local return {"results": [...]}
            entries = []
            if isinstance(results, dict):
                entries = results.get("results", [])
            elif isinstance(results, list):
                entries = results

            if not entries:
                return ""

            lines = []
            for r in entries:
                mem_text = r.get("memory", r.get("text", str(r)))
                channel  = r.get("metadata", {}).get("channel", "")
                tag = f"[{channel}] " if channel else ""
                lines.append(f"• {tag}{mem_text}")
            return "\n".join(lines)
        except Exception as exc:
            print(f"[mem0] search failed: {exc}")
            return ""

    def get_all(self, customer_id: str) -> list[dict]:
        """Return raw memory list for a customer (used by API endpoints)."""
        if not self._available:
            return []
        try:
            try:
                result = _mem0_call(self._c.get_all, filters={"user_id": customer_id})
            except TypeError:
                result = _mem0_call(self._c.get_all, user_id=customer_id)
            if isinstance(result, dict):
                return result.get("results", result.get("memories", []))
            return result or []
        except Exception as exc:
            print(f"[mem0] get_all failed: {exc}")
            return []

    def delete_all(self, customer_id: str) -> None:
        """Clear all memories for a customer (GDPR / testing)."""
        if not self._available:
            return
        try:
            self._c.delete_all(user_id=customer_id)
        except Exception as exc:
            print(f"[mem0] delete_all failed: {exc}")


# Singleton used throughout the backend
mem0_store = Mem0Store(_client)
