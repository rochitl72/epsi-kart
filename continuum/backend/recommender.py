"""Content-based product recommender: real vector embeddings + cosine
similarity, replacing tag-overlap "similar products."

Honest design note: these are explicit, hand-built feature embeddings (tag
one-hot + category one-hot + normalized price + popularity), not a learned
neural embedding model -- chosen deliberately so the system is fast,
deterministic, and fully explainable for a live demo, with no heavyweight
model download. The pattern (item vectors + a taste vector built as a
weighted centroid of interacted items + cosine ranking) is the same one real
content-based recommenders use before reaching for deep learning; swapping in
a learned embedding model later is a drop-in replacement for `_vectorize`,
not a redesign.
"""
from __future__ import annotations

import numpy as np

import catalog
import occasions as O

_TAG_INDEX = {t: i for i, t in enumerate(O.ALL_TAGS)}
_CATS = ["men", "women", "kids", "unisex"]
_CAT_INDEX = {c: i for i, c in enumerate(_CATS)}
DIM = len(O.ALL_TAGS) + len(_CATS) + 2  # + price (normalized) + popularity

_MAX_PRICE = max(p["price_inr"] for p in catalog.PRODUCTS)


def _vectorize(product: dict) -> np.ndarray:
    v = np.zeros(DIM, dtype=float)
    for t in product["tags"]:
        if t in _TAG_INDEX:
            v[_TAG_INDEX[t]] = 1.0
    v[len(O.ALL_TAGS) + _CAT_INDEX.get(product["category"], 0)] = 1.0
    v[-2] = product["price_inr"] / _MAX_PRICE
    v[-1] = product["popularity"]
    norm = np.linalg.norm(v)
    return v / norm if norm > 0 else v


_VECTORS: dict[str, np.ndarray] = {p["id"]: _vectorize(p) for p in catalog.PRODUCTS}

_INTERACTION_WEIGHT = {"view": 0.5, "add_to_cart": 2.0, "wishlist_add": 1.5, "checkout": 3.0}


def taste_vector(events: list[dict]) -> np.ndarray:
    """Weighted centroid of every product a customer has interacted with,
    weighted by interaction strength -- a real (if simple) user-profile
    embedding, not a tag counter."""
    acc = np.zeros(DIM, dtype=float)
    total_w = 0.0
    for e in events:
        pid = e.get("product_id")
        w = _INTERACTION_WEIGHT.get(e.get("type"), 0.0)
        if pid in _VECTORS and w > 0:
            acc += _VECTORS[pid] * w
            total_w += w
    if total_w == 0:
        return acc
    return acc / total_w


def recommend(events: list[dict], occasion_tags: set[str] | None = None,
              exclude_ids: set[str] | None = None, top_n: int = 8) -> list[dict]:
    exclude_ids = exclude_ids or set()
    taste = taste_vector(events)
    has_taste = np.linalg.norm(taste) > 1e-9

    scored = []
    for p in catalog.PRODUCTS:
        if p["id"] in exclude_ids:
            continue
        vec = _VECTORS[p["id"]]
        sim = float(np.dot(taste, vec)) if has_taste else p["popularity"]
        if occasion_tags:
            sim += 0.15 * len(set(p["tags"]) & occasion_tags)
        scored.append((sim, p))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [p for _, p in scored[:top_n]]


def recommend_from(candidates: list[dict], events: list[dict], top_n: int = 1) -> list[dict]:
    """Rank a pre-filtered candidate list (e.g. one product slot) by taste
    similarity -- used by the AI Stylist to pick the best hero/layer/
    accessory rather than just the most popular one in that slot."""
    taste = taste_vector(events)
    has_taste = np.linalg.norm(taste) > 1e-9
    scored = []
    for p in candidates:
        vec = _VECTORS.get(p["id"])
        if vec is None:
            continue
        sim = float(np.dot(taste, vec)) if has_taste else p["popularity"]
        scored.append((sim, p))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [p for _, p in scored[:top_n]]


def similar_to(product_id: str, top_n: int = 5) -> list[dict]:
    if product_id not in _VECTORS:
        return []
    vec = _VECTORS[product_id]
    scored = []
    for p in catalog.PRODUCTS:
        if p["id"] == product_id:
            continue
        sim = float(np.dot(vec, _VECTORS[p["id"]]))
        scored.append((sim, p))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [p for _, p in scored[:top_n]]
