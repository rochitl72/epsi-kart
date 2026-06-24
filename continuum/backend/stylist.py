"""AI Stylist: composes a hero + (conditional) layer + accessory look instead
of recommending a single item in isolation -- the one feature here that's
specific to being a clothing platform rather than generic marketing ML.
Reasoning is the embedding recommender (per slot) + the active occasion;
the explanation is Groq, grounded only in the items actually chosen.
"""
from __future__ import annotations

import catalog
import llm
import recommender

_LAYER_TRIGGER_TAGS = {"winter", "monsoon"}


def compose_look(events: list[dict], occasion_tags: set[str], occasion_label: str | None,
                  segment_label: str, first_name: str) -> dict:
    hero_pool = catalog.by_slot_and_tags("hero", occasion_tags, limit=12) if occasion_tags else catalog.PRODUCTS[:12]
    hero = recommender.recommend_from(hero_pool, events, top_n=1)
    hero = hero[0] if hero else None

    layer = None
    if occasion_tags & _LAYER_TRIGGER_TAGS:
        layer_pool = catalog.by_slot_and_tags("layer", occasion_tags, limit=8)
        ranked = recommender.recommend_from(layer_pool, events, top_n=1)
        layer = ranked[0] if ranked else None

    accessory_pool = catalog.by_slot_and_tags("accessory", occasion_tags, limit=8) or catalog.by_slot_and_tags(
        "accessory", set(), limit=8)
    accessory = recommender.recommend_from(accessory_pool, events, top_n=1)
    accessory = accessory[0] if accessory else None

    items = [x for x in [hero, layer, accessory] if x]
    if not items:
        return {"items": [], "rationale": "Not enough catalog signal to compose a look yet.", "source": "template"}

    rationale, source = llm.style_rationale(first_name, segment_label, occasion_label, [i["name"] for i in items])
    return {"items": items, "rationale": rationale, "source": source}
