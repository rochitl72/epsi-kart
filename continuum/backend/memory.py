"""Cross-channel memory: one thread per customer, written to by the
Strategist's outbound marketing actions AND the Concierge's conversations on
any channel (WhatsApp, email support, web shop events, real Twilio messages).

This is the literal mechanism behind "seamless across channels" — there is
exactly one MemoryStore and every surface reads and writes it.

Persistence: when `db_path` is provided (production / real WhatsApp mode),
messages are written to SQLite so the unified context survives server
restarts. On startup the DB is replayed back into the in-memory dict for
fast reads. When `db_path` is None (default), behaviour is identical to the
original in-memory-only version — nothing breaks for the existing UI demo.
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Message:
    channel: str       # "whatsapp" | "email_support" | "web_chat" | "shop" | "sms" …
    role: str          # "agent" | "customer" | "system"
    text: str
    ts: float = field(default_factory=time.time)
    meta: dict = field(default_factory=dict)


class MemoryStore:
    """Unified cross-channel message store.

    All channels share one thread per customer so the agent always has the
    full cross-channel picture when drafting a reply or making a marketing
    decision — a customer's abandoned cart (shop event) is visible to the
    WhatsApp concierge, and a WhatsApp opt-out suppresses the email Strategist.
    """

    def __init__(self, db_path: str | Path | None = None):
        self._threads: dict[str, list[Message]] = {}
        self._db_path: Path | None = Path(db_path) if db_path else None
        if self._db_path:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()
            self._load_from_db()

    # ------------------------------------------------------------------
    # SQLite persistence helpers
    # ------------------------------------------------------------------

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id TEXT    NOT NULL,
                    channel     TEXT    NOT NULL,
                    role        TEXT    NOT NULL,
                    text        TEXT    NOT NULL,
                    ts          REAL    NOT NULL,
                    meta        TEXT    DEFAULT '{}'
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cid ON messages(customer_id, ts)")
            conn.commit()

    def _load_from_db(self) -> None:
        """Replay persisted messages into the in-memory dict on startup."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT customer_id, channel, role, text, ts, meta FROM messages ORDER BY ts"
            ).fetchall()
        count = 0
        for row in rows:
            msg = Message(
                channel=row["channel"],
                role=row["role"],
                text=row["text"],
                ts=row["ts"],
                meta=json.loads(row["meta"] or "{}"),
            )
            self._threads.setdefault(row["customer_id"], []).append(msg)
            count += 1
        if count:
            print(f"[memory] loaded {count} messages from {self._db_path} across "
                  f"{len(self._threads)} customers")

    def _persist(self, customer_id: str, msg: Message) -> None:
        try:
            with self._conn() as conn:
                conn.execute(
                    "INSERT INTO messages (customer_id, channel, role, text, ts, meta) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (customer_id, msg.channel, msg.role, msg.text, msg.ts,
                     json.dumps(msg.meta)),
                )
                conn.commit()
        except Exception as exc:
            print(f"[memory] sqlite write failed: {exc}")

    # ------------------------------------------------------------------
    # Public API (backward-compatible with original interface)
    # ------------------------------------------------------------------

    def append(self, customer_id: str, channel: str, role: str, text: str,
               meta: dict | None = None) -> Message:
        msg = Message(channel=channel, role=role, text=text, meta=meta or {})
        self._threads.setdefault(customer_id, []).append(msg)
        if self._db_path:
            self._persist(customer_id, msg)
        return msg

    def history(self, customer_id: str, limit: int = 40) -> list[Message]:
        return self._threads.get(customer_id, [])[-limit:]

    def context_summary(self, customer_id: str, limit: int = 8) -> str:
        """Compact cross-channel summary fed into LLM prompts.

        The agent can reference something that happened on a *different*
        channel — a cart abandonment on the shop surface is visible here,
        so the WhatsApp concierge can say 'I noticed you left something in
        your cart' without the customer having said anything on WhatsApp yet.
        """
        hist = self.history(customer_id, limit=limit)
        if not hist:
            return "No prior interaction history."
        lines = []
        for m in hist:
            who = {"agent": "Agent", "customer": "Customer", "system": "System"}.get(m.role, m.role)
            lines.append(f"[{m.channel}] {who}: {m.text}")
        return "\n".join(lines)

    def last_channel(self, customer_id: str) -> str | None:
        """Return the channel of the most recent message for this customer."""
        hist = self.history(customer_id, limit=1)
        return hist[0].channel if hist else None

    def customer_ids(self) -> list[str]:
        """All customer_ids that have at least one message."""
        return list(self._threads.keys())
