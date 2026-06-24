"""The proof ledger: every autonomous decision the agent makes, with its
predicted outcome, and -- once resolved -- the actual outcome and error. This
is "prove it" turned into a live, growing log instead of a one-time chart, and
it's what the calibration score and the Critic's self-correction are computed
from.
"""
from __future__ import annotations

import itertools
import time

_counter = itertools.count(1)


class Ledger:
    def __init__(self):
        self.entries: dict[int, dict] = {}
        self._order: list[int] = []

    def record_decision(self, **kwargs) -> dict:
        eid = next(_counter)
        entry = {
            "id": eid, "ts": time.time(), "status": "acted",
            "actual_rel_lift": None, "error": None, "resolved": False,
            **kwargs,
        }
        self.entries[eid] = entry
        self._order.append(eid)
        return entry

    def record_hold(self, **kwargs) -> dict:
        eid = next(_counter)
        entry = {
            "id": eid, "ts": time.time(), "status": "held",
            "actual_rel_lift": None, "error": None, "resolved": True,
            **kwargs,
        }
        self.entries[eid] = entry
        self._order.append(eid)
        return entry

    # Statuses that represent a committed, money-spending action.
    SPENDING = ("acted", "proven")

    def get(self, eid: int) -> dict | None:
        return self.entries.get(eid)

    def update_status(self, eid: int, status: str, **extra) -> dict:
        entry = self.entries[eid]
        entry["status"] = status
        entry.update(extra)
        return entry

    def resolve(self, eid: int, actual_rel_lift: float) -> dict:
        entry = self.entries[eid]
        entry["actual_rel_lift"] = actual_rel_lift
        entry["error"] = abs(entry["predicted_rel_lift"] - actual_rel_lift)
        entry["resolved"] = True
        entry["status"] = "proven"
        return entry

    def recent(self, limit: int = 60) -> list[dict]:
        ids = self._order[-limit:]
        return [self.entries[i] for i in reversed(ids)]

    def calibration(self, window: int = 25) -> dict:
        resolved = [self.entries[i] for i in self._order if self.entries[i].get("error") is not None]
        window_entries = resolved[-window:]
        acted = sum(1 for e in self.entries.values() if e["status"] in self.SPENDING)
        held = sum(1 for e in self.entries.values() if e["status"] == "held")
        pending = sum(1 for e in self.entries.values() if e["status"] == "pending")
        rejected = sum(1 for e in self.entries.values() if e["status"] == "rejected")
        base = {"acted": acted, "held": held, "pending": pending, "rejected": rejected,
                "total_spent": self.total_spent(), "total_projected_revenue": self.total_projected_revenue()}
        if not window_entries:
            return {"mae": None, "n": 0, **base}
        mae = sum(e["error"] for e in window_entries) / len(window_entries)
        return {"mae": mae, "n": len(window_entries), **base}

    def total_spent(self) -> float:
        return sum(e.get("cost", 0.0) for e in self.entries.values() if e["status"] in self.SPENDING)

    def total_projected_revenue(self) -> float:
        return sum(e.get("predicted_revenue", 0.0) for e in self.entries.values() if e["status"] in self.SPENDING)
