"""Occasion-aware CRM campaign drafting. For every occasion active on the
(virtual) clock, draft a campaign: hero products, an audience-size estimate
grounded in the trend analyzer, and Groq-written copy -- then let the
dashboard schedule it. Moving the Time Machine to a different date changes
which campaigns exist at all, which is the actual proof that this is
occasion-driven rather than a fixed demo script.
"""
from __future__ import annotations

from datetime import date, datetime

import catalog
import llm
import occasions as O
from clock import CLOCK
from config import SEGMENTS

# In-memory schedule overrides, keyed by occasion key, so the dashboard's
# "Schedule" action persists across requests within this run.
_OVERRIDES: dict[str, dict] = {}


def _dominant_segment_label(hero_products: list[dict]) -> str:
    # Lightweight heuristic mapping product style -> segment, just for a
    # human-readable "who is this campaign for" line.
    tags = {t for p in hero_products for t in p["tags"]}
    if {"wedding", "sherwani", "lehenga", "formal"} & tags:
        return SEGMENTS["loyalist"]["label"]
    if {"diwali", "festive", "ethnic", "gifting"} & tags:
        return SEGMENTS["high_intent"]["label"]
    if {"ipl", "football", "sports", "casual"} & tags:
        return SEGMENTS["browser"]["label"]
    return SEGMENTS["bargain_hunter"]["label"]


def draft_campaigns(trend_analyzer) -> list[dict]:
    now = CLOCK.now()
    active = O.active_occasions(now)
    campaigns = []
    for occ in active:
        hero = catalog.by_tags(set(occ.tags), limit=4)
        if not hero:
            continue
        segment_label = _dominant_segment_label(hero)
        audience = trend_analyzer.audience_size(occ.tags)
        copy_text, source = llm.draft_campaign_copy(occ.label, occ.theme, [p["name"] for p in hero], segment_label)
        override = _OVERRIDES.get(occ.key, {})
        target = O.next_occurrence(*occ.start, after=now.date())
        campaigns.append({
            "key": occ.key, "label": occ.label, "theme": occ.theme, "kind": occ.kind,
            "tags": occ.tags, "hero_products": hero, "segment_label": segment_label,
            "audience_estimate": audience, "copy": copy_text, "copy_source": source,
            "status": override.get("status", "draft"),
            "scheduled_for": override.get("scheduled_for", target.isoformat()),
        })
    campaigns.sort(key=lambda c: c["audience_estimate"], reverse=True)
    return campaigns


def schedule(occasion_key: str, scheduled_for: str | None = None) -> dict:
    occ = next((o for o in O.OCCASIONS if o.key == occasion_key), None)
    if occ is None:
        raise ValueError(f"unknown occasion {occasion_key!r}")
    target = scheduled_for or O.next_occurrence(*occ.start, after=CLOCK.now().date()).isoformat()
    _OVERRIDES[occasion_key] = {"status": "scheduled", "scheduled_for": target}
    return _OVERRIDES[occasion_key]


def tick_fire_due_campaigns() -> list[str]:
    """Move 'scheduled' campaigns to 'sent' once the virtual clock passes
    their scheduled date -- the literal demonstration that dragging the Time
    Machine forward makes the CRM engine act on its own schedule."""
    now = CLOCK.now()
    fired = []
    for key, ov in _OVERRIDES.items():
        if ov.get("status") == "scheduled":
            sched = datetime.fromisoformat(ov["scheduled_for"])
            if sched <= now:
                ov["status"] = "sent"
                fired.append(key)
    return fired
