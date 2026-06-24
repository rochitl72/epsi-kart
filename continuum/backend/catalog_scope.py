"""Epsi Kart catalog scope — only recommend in-stock products; strict OOS handling."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import catalog

_SHOPPING_RE = re.compile(
    r"\b(saree|sari|kurta|kurti|lehenga|sherwani|jacket|coat|raincoat|poncho|"
    r"dress|shirt|blazer|hoodie|jersey|jeans|sneakers|shoes|outfit|wear|clothes|fashion|dupatta|"
    r"anarkali|show me|looking for|recommend|available|stock|browse|buy|shop|"
    r"diwali|wedding|monsoon|navratri|holi|summer|winter|ethnic|western)\b",
    re.I,
)

_OUT_OF_SCOPE_RE = re.compile(
    r"\b(iphone|ipad|samsung|laptop|computer|macbook|android phone|"
    r"car |bike |scooter|food|pizza|medicine|doctor|hospital|"
    r"crypto|bitcoin|stock market|patagonia|north face|nike|adidas|"
    r"zara|h&m|uniqlo|amazon|flipkart product)\b",
    re.I,
)

# Fashion terms customers ask for — used to detect a *specific* product request
# that missed the catalog (→ unavailable), vs a general browse.
_SPECIFIC_TERMS: list[tuple[str, re.Pattern]] = [
    ("saree", re.compile(r"\b(saree|sari)\b", re.I)),
    ("kurta", re.compile(r"\b(kurta|kurti)\b", re.I)),
    ("lehenga", re.compile(r"\blehenga\b", re.I)),
    ("sherwani", re.compile(r"\bsherwani\b", re.I)),
    ("jacket", re.compile(r"\b(jacket|coat|raincoat|blazer|hoodie)\b", re.I)),
    ("dress", re.compile(r"\bdress\b", re.I)),
    ("shirt", re.compile(r"\b(shirt|polo)\b", re.I)),
    ("jeans", re.compile(r"\b(jeans|denim)\b", re.I)),
    ("sneakers", re.compile(r"\b(sneakers?|shoes?)\b", re.I)),
    ("jersey", re.compile(r"\b(jersey)\b", re.I)),
]

OUT_OF_SCOPE_MSG = (
    "I'm Epsi Kart's fashion assistant — I can only help with Indian outfits, sizing, "
    "orders, and products from our own catalog. What would you like to wear?"
)

UNAVAILABLE_MSG = (
    "Sorry to let you know that {item} isn't available with us at Epsi Kart right now — "
    "but I'll notify you on WhatsApp when it's back in stock!"
)


@dataclass
class ScopeResult:
  kind: str = "general"          # general | ok | unavailable | out_of_scope
  products: list[dict] = field(default_factory=list)
  item_label: str = ""
  message: str = ""


def _score_product(p: dict, text: str) -> float:
    low = text.lower()
    score = 0.0
    name_low = p["name"].lower()
    for word in name_low.replace("—", " ").replace("-", " ").split():
        if len(word) > 3 and word in low:
            score += 2.0
    for tag in p["tags"]:
        if tag.replace("_", " ") in low or tag in low:
            score += 1.5
    if name_low in low:
        score += 5.0
    return score + p.get("popularity", 0)


def match_products(text: str, limit: int = 5) -> list[dict]:
    specific = _specific_terms(text)
    scored: list[tuple[float, dict]] = []
    for p in catalog.PRODUCTS:
        score = _score_product(p, text)
        if score < 1.5:
            continue
        if specific:
            blob = f"{p['name']} {' '.join(p['tags'])}".lower()
            if not any(pat.search(blob) for _, pat in _SPECIFIC_TERMS if pat.search(text)):
                continue
        scored.append((score, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    seen: set[str] = set()
    out: list[dict] = []
    for _, p in scored:
        if p["id"] in seen:
            continue
        seen.add(p["id"])
        out.append(p)
        if len(out) >= limit:
            break
    return out


def _specific_terms(text: str) -> list[str]:
    found: list[str] = []
    for label, pat in _SPECIFIC_TERMS:
        if pat.search(text):
            found.append(label)
    return found


def assess(text: str) -> ScopeResult:
    """Classify a customer message against the Epsi Kart catalog."""
    if not text.strip():
        return ScopeResult()

    if _OUT_OF_SCOPE_RE.search(text):
        return ScopeResult(kind="out_of_scope", message=OUT_OF_SCOPE_MSG)

    if not _SHOPPING_RE.search(text):
        return ScopeResult(kind="general")

    products = match_products(text)
    if products:
        return ScopeResult(kind="ok", products=products)

    terms = _specific_terms(text)
    if terms:
        label = " / ".join(terms[:2])
        return ScopeResult(
            kind="unavailable",
            item_label=label,
            message=UNAVAILABLE_MSG.format(item=label),
        )

    return ScopeResult(kind="general", products=catalog.PRODUCTS[:4])


def format_catalog_block(products: list[dict]) -> str:
    if not products:
        return ""
    lines = [
        "═══ Epsi Kart catalog (ONLY recommend items from this list — never invent brands) ═══"
    ]
    for p in products[:6]:
        lines.append(
            f"• {p['name']} — ₹{int(p['price_inr']):,} — {p['category']} — "
            f"tags: {', '.join(p['tags'])}"
        )
    return "\n".join(lines)
