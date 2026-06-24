"""WhatsApp customer registry — phone number ↔ customer_id mapping.

Extracted from the old twilio_client.py but now Twilio-free: this module
only handles identity (who is texting) and onboarding state.  Message
delivery is the bridge's job (bridge/index.ts via Baileys).

Storage: SQLite file in data/wa_registry.db, with an in-memory dict
fallback for environments where the filesystem is read-only.

Demo persona map (hard-coded at the bottom, extend freely):
  +919994398814  →  DEMO_AANYA  (Aanya — loyalist)
  Add your own phone → DEMO_002 / DEMO_003 for the hackathon demo.

Onboarding state machine per phone:
  "unknown"       → never texted before
  "awaiting_name" → bot sent welcome, waiting for customer's name
  "registered"    → customer_id assigned, normal conversation
"""
from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "wa_registry.db"
_DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# In-memory fallbacks (used if SQLite is unavailable on this filesystem)
_USE_SQLITE = True
_mem_registry: dict[str, dict] = {}   # phone → {customer_id, name, lang_code}
_onboarding_state: dict[str, str] = {}

# Demo "step into a persona" override: phone → customer_id. Set via the
# WhatsApp `/user <name>` command so one real phone can impersonate any demo
# user (and switch between them mid-conversation) to show that memory is
# distinct and consistent per user. Takes precedence over every other mapping.
_phone_override: dict[str, str] = {}

# ---------------------------------------------------------------------------
# Demo persona map  (normalised E.164 without '+')
# ---------------------------------------------------------------------------
# Legacy IDs from early demos — map to current datagen persona keys.
_CUSTOMER_ID_ALIASES: dict[str, str] = {
    "DEMO_001": "DEMO_AANYA",
}

DEMO_PHONE_MAP: dict[str, str] = {
    "919994398814": "DEMO_AANYA",   # Aanya — loyalist
    "917010826288": "DEMO_ROHAN",   # hackathon demo — real phone → Rohan persona default
    # Add hackathon teammates / judges here:
    # "91XXXXXXXXXX": "DEMO_002",  # Rohan
    # "91XXXXXXXXXX": "DEMO_003",  # Priya
}


# ---------------------------------------------------------------------------
# DB init
# ---------------------------------------------------------------------------
def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS phones (
                phone        TEXT PRIMARY KEY,
                customer_id  TEXT NOT NULL,
                name         TEXT,
                lang_code    TEXT DEFAULT 'en-IN',
                registered_at REAL DEFAULT (unixepoch())
            )
        """)
        for phone, cid in DEMO_PHONE_MAP.items():
            conn.execute(
                "INSERT OR IGNORE INTO phones (phone, customer_id) VALUES (?, ?)",
                (phone, cid),
            )
        conn.commit()


try:
    _init_db()
    # Pre-populate in-memory fallback from demo map
    for p, cid in DEMO_PHONE_MAP.items():
        _mem_registry[p] = {"customer_id": cid, "name": None, "lang_code": "en-IN"}
except Exception as _e:
    print(f"[wa_registry] SQLite unavailable ({_e}), using in-memory mode")
    _USE_SQLITE = False
    for p, cid in DEMO_PHONE_MAP.items():
        _mem_registry[p] = {"customer_id": cid, "name": None, "lang_code": "en-IN"}


# ---------------------------------------------------------------------------
# Phone normalisation
# ---------------------------------------------------------------------------
def normalise(phone: str) -> str:
    """Strip 'whatsapp:' prefix and leading '+', return digits only."""
    return phone.replace("whatsapp:", "").lstrip("+").strip()


# ---------------------------------------------------------------------------
# Lookup helpers
# ---------------------------------------------------------------------------
def set_active_customer(phone: str, customer_id: str) -> None:
    """Bind this phone to a demo persona (overrides the phone map). Lets one
    real number impersonate / switch between demo users during a demo."""
    _phone_override[normalise(phone)] = customer_id


def clear_active_customer(phone: str) -> None:
    _phone_override.pop(normalise(phone), None)


def get_active_override(phone: str) -> str | None:
    return _phone_override.get(normalise(phone))


def _normalize_customer_id(customer_id: str | None) -> str | None:
    if not customer_id:
        return None
    return _CUSTOMER_ID_ALIASES.get(customer_id, customer_id)


def get_customer_id(phone: str) -> str | None:
    p = normalise(phone)
    if p in _phone_override:
        return _normalize_customer_id(_phone_override[p])
    if p in DEMO_PHONE_MAP:
        return DEMO_PHONE_MAP[p]
    if not _USE_SQLITE:
        return _normalize_customer_id(_mem_registry.get(p, {}).get("customer_id"))
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT customer_id FROM phones WHERE phone = ?", (p,)
            ).fetchone()
            return _normalize_customer_id(row["customer_id"] if row else None)
    except Exception:
        return _normalize_customer_id(_mem_registry.get(p, {}).get("customer_id"))


def get_phone_for_customer(customer_id: str) -> str | None:
    """Return E.164 phone with '+' for a customer_id, or None."""
    for phone, cid in _phone_override.items():
        if cid == customer_id:
            return f"+{phone}"
    for phone, cid in DEMO_PHONE_MAP.items():
        if cid == customer_id:
            return f"+{phone}"
    if not _USE_SQLITE:
        for phone, rec in _mem_registry.items():
            if rec.get("customer_id") == customer_id:
                return f"+{phone}"
        return None
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT phone FROM phones WHERE customer_id = ?", (customer_id,)
            ).fetchone()
            return f"+{row['phone']}" if row else None
    except Exception:
        return None


def get_registered_name(phone: str) -> str | None:
    p = normalise(phone)
    if not _USE_SQLITE:
        return _mem_registry.get(p, {}).get("name")
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT name FROM phones WHERE phone = ?", (p,)
            ).fetchone()
            return row["name"] if row else _mem_registry.get(p, {}).get("name")
    except Exception:
        return _mem_registry.get(p, {}).get("name")


def get_preferred_lang(phone: str) -> str:
    p = normalise(phone)
    if not _USE_SQLITE:
        return _mem_registry.get(p, {}).get("lang_code", "en-IN")
    try:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT lang_code FROM phones WHERE phone = ?", (p,)
            ).fetchone()
            return row["lang_code"] if row else "en-IN"
    except Exception:
        return "en-IN"


def set_preferred_lang(phone: str, lang_code: str, *, explicit: bool = False) -> None:
    p = normalise(phone)
    rec = _mem_registry.setdefault(p, {})
    rec["lang_code"] = lang_code
    if explicit:
        rec["lang_explicit"] = True
    if not _USE_SQLITE:
        return
    try:
        with _get_conn() as conn:
            conn.execute(
                "UPDATE phones SET lang_code = ? WHERE phone = ?", (lang_code, p)
            )
            conn.commit()
    except Exception:
        pass


def is_lang_explicit(phone: str) -> bool:
    return bool(_mem_registry.get(normalise(phone), {}).get("lang_explicit"))


def clear_lang_explicit(phone: str) -> None:
    _mem_registry.get(normalise(phone), {}).pop("lang_explicit", None)


def register_new_customer(phone: str, name: str, customer_id: str | None = None) -> str:
    p = normalise(phone)
    cid = customer_id or f"WA_{uuid.uuid4().hex[:8].upper()}"
    _mem_registry[p] = {"customer_id": cid, "name": name, "lang_code": "en-IN"}
    _onboarding_state[p] = "registered"
    if _USE_SQLITE:
        try:
            with _get_conn() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO phones (phone, customer_id, name) VALUES (?, ?, ?)",
                    (p, cid, name),
                )
                conn.commit()
        except Exception:
            pass
    return cid


# ---------------------------------------------------------------------------
# Onboarding state machine
# ---------------------------------------------------------------------------
def onboarding_state(phone: str) -> str:
    """'unknown' | 'awaiting_name' | 'registered'"""
    p = normalise(phone)
    if get_customer_id(p):
        return "registered"
    return _onboarding_state.get(p, "unknown")


def set_onboarding_state(phone: str, state: str) -> None:
    _onboarding_state[normalise(phone)] = state


# ---------------------------------------------------------------------------
# Welcome / confirm message templates
# ---------------------------------------------------------------------------
WELCOME_MSG = (
    "👋 Welcome to *Epsi Kart* — your personal Indian fashion assistant!\n\n"
    "I can help you discover outfits, track orders, get styling advice, "
    "and keep you updated on offers tailored just for you.\n\n"
    "What's your name? I'll set up your account right away."
)

CONFIRM_MSG = (
    "Perfect, {name}! 🎉 Your Epsi Kart account is ready.\n\n"
    "You can ask me anything — find outfits for Diwali, check your cart, "
    "get sizing help, or browse what's trending. How can I help?"
)

WELCOME_BACK_MSG = "Welcome back, {name}! 🙏 How can I help you today?"

# Sent at the start of every new conversation session to confirm preferred language.
# Customer can respond with a number or language name — detected automatically.
LANG_QUESTION_MSG = (
    "🌐 *Language preference / भाषा / மொழி / భాష*\n\n"
    "Which language would you like to chat in?\n"
    "Reply with a number or just start typing in your language — I'll detect it!\n\n"
    "1️⃣ English\n"
    "2️⃣ हिन्दी (Hindi)\n"
    "3️⃣ தமிழ் (Tamil)\n"
    "4️⃣ తెలుగు (Telugu)\n"
    "5️⃣ ಕನ್ನಡ (Kannada)\n"
    "6️⃣ मराठी (Marathi)\n"
    "7️⃣ বাংলা (Bengali)\n"
    "8️⃣ ગુજરાતી (Gujarati)\n\n"
    "Or just say hello in any language and I'll follow your lead! 😊"
)

# Map quick-reply numbers to Sarvam language codes
LANG_NUMBER_MAP = {
    "1": "en-IN", "2": "hi-IN", "3": "ta-IN", "4": "te-IN",
    "5": "kn-IN", "6": "mr-IN", "7": "bn-IN", "8": "gu-IN",
}

# Per-session language preference state (phone → lang code)
# Separate from persistent preferred_lang in the registry — this is the
# "asked this session" flag so we don't re-ask every message.
_session_lang_asked: set[str] = set()   # phones where we've asked this session
_session_lang_pending: set[str] = set() # phones where we've SENT the question and await a reply


def has_asked_lang_this_session(phone: str) -> bool:
    return normalise(phone) in _session_lang_asked


def mark_lang_asked(phone: str) -> None:
    _session_lang_asked.add(normalise(phone))


def is_lang_pending(phone: str) -> bool:
    """True when we sent LANG_QUESTION_MSG last turn and are waiting for the reply."""
    return normalise(phone) in _session_lang_pending


def mark_lang_pending(phone: str) -> None:
    """Call after sending LANG_QUESTION_MSG so the next inbound reply is handled."""
    _session_lang_pending.add(normalise(phone))


def clear_lang_pending(phone: str) -> None:
    """Call once the language reply has been processed (or message fell through)."""
    _session_lang_pending.discard(normalise(phone))


_LANG_NAME_MAP: dict[str, str] = {
    "english": "en-IN", "en": "en-IN",
    "hindi": "hi-IN", "hi": "hi-IN", "हिन्दी": "hi-IN", "हिंदी": "hi-IN",
    "tamil": "ta-IN", "ta": "ta-IN", "தமிழ்": "ta-IN",
    "telugu": "te-IN", "te": "te-IN", "తెలుగు": "te-IN",
    "kannada": "kn-IN", "kn": "kn-IN", "ಕನ್ನಡ": "kn-IN",
    "marathi": "mr-IN", "mr": "mr-IN", "मराठी": "mr-IN",
    "bengali": "bn-IN", "bn": "bn-IN", "বাংলা": "bn-IN",
    "gujarati": "gu-IN", "gu": "gu-IN", "ગુજરાતી": "gu-IN",
    "malayalam": "ml-IN", "ml": "ml-IN",
    "punjabi": "pa-IN", "pa": "pa-IN",
}


def resolve_lang_reply(reply: str) -> str | None:
    """If the reply looks like a language selection, return the lang code. Else None."""
    r = reply.strip()
    if r in LANG_NUMBER_MAP:
        return LANG_NUMBER_MAP[r]
    low = r.lower()
    if low in _LANG_NAME_MAP:
        return _LANG_NAME_MAP[low]
    if low in LANG_NUMBER_MAP.values() or r in LANG_NUMBER_MAP.values():
        return r if r in LANG_NUMBER_MAP.values() else low
    return None


def resolve_lang_token(token: str) -> str | None:
    """Resolve `/lang <token>` — number, name, or Sarvam code (e.g. hi-IN)."""
    t = token.strip()
    if not t:
        return None
    from_reply = resolve_lang_reply(t)
    if from_reply:
        return from_reply
    low = t.lower().replace("_", "-")
    for code in _LANG_NAME_MAP.values():
        if low == code.lower():
            return code
    return None
