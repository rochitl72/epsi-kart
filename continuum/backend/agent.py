"""The agent loop: Strategist -> Guardrail -> Execution -> (later) Critic.

This replaces the original prototype's "human reads a chart and decides"
product surface with a system that senses an event, decides, checks itself,
acts, and then proves itself once the outcome is known -- the same
anticipate / activate / prove framing Epsilon already uses to describe its
own platform, just running continuously instead of argued in a deck.

Extended to be occasion-aware (the Strategist's product reference and the
drafted copy can reflect whatever festival/season/sport is active on the
virtual clock) and to deliver demo-persona actions into the visible
WhatsApp-skin inbox, not just the abstract ledger channel label.
"""
from __future__ import annotations

import asyncio

import pandas as pd

import catalog
import config as C
import llm
from bandit import ThompsonBandit
from causal import UpliftEngine, ActionPrediction
from ledger import Ledger
from memory import MemoryStore
from signals import ConversationSignal, SignalRegistry


class GuardrailAgent:
    """Responsible-AI layer: frequency caps, budget caps, brand safety."""

    def __init__(self):
        self.action_counts: dict[str, int] = {}
        self.budget_spent = 0.0

    def precheck(self, customer_id: str, cost: float) -> tuple[bool, str]:
        count = self.action_counts.get(customer_id, 0)
        if count >= C.MAX_ACTIONS_PER_CUSTOMER_PER_DAY:
            return False, f"frequency cap reached ({count}/{C.MAX_ACTIONS_PER_CUSTOMER_PER_DAY})"
        if self.budget_spent + cost > C.DAILY_BUDGET_USD:
            return False, "daily budget exhausted"
        return True, "ok"

    def commit(self, customer_id: str, cost: float) -> None:
        self.action_counts[customer_id] = self.action_counts.get(customer_id, 0) + 1
        self.budget_spent += cost

    def brand_safety(self, text: str) -> tuple[bool, str]:
        low = text.lower()
        for w in C.BRAND_UNSAFE_WORDS:
            if w in low:
                return False, f"brand-safety: flagged phrase '{w}'"
        return True, "ok"


class StrategistAgent:
    def __init__(self, engine: UpliftEngine, bandit: ThompsonBandit):
        self.engine = engine
        self.bandit = bandit

    def decide(self, customer_row: pd.Series,
               signal: ConversationSignal | None = None
               ) -> tuple[ActionPrediction | None, str | None, list[tuple[float, ActionPrediction]]]:
        if signal is not None:
            suppress, reason = signal.should_suppress_marketing()
            if suppress:
                return None, reason, []

        candidates = self.engine.predict_for_customer(customer_row)
        segment = customer_row.segment
        # Contextual-bandit-weighted ranking: the causal model's point estimate
        # sets the baseline, but a sampled per-(segment, intervention) Beta
        # posterior nudges which arm actually gets tried -- arms the bandit is
        # still uncertain about get explored even if their point estimate
        # isn't the top one, instead of permanently favouring day-one winners.
        scored = []
        for c in candidates:
            reliability = self.bandit.sample(segment, c.intervention)
            c.bandit_reliability = reliability
            score = c.expected_roi * (0.5 + reliability)
            scored.append((score, c))
        scored.sort(key=lambda t: t[0], reverse=True)
        best = scored[0][1]
        if best.predicted_rel_lift < C.MIN_REL_LIFT_TO_ACT:
            return None, None, scored
        return best, None, scored


class ExecutionAgent:
    def __init__(self, memory: MemoryStore):
        self.memory = memory

    def draft(self, customer_row: pd.Series, action: ActionPrediction,
               occasion_theme: str | None = None, product_name: str | None = None) -> tuple[str, str]:
        label = C.INTERVENTIONS[action.intervention]["label"]
        channel = C.INTERVENTIONS[action.intervention]["channel"]
        segment_label = C.SEGMENTS[customer_row.segment]["label"]
        text, source = llm.draft_intervention_message(
            action.intervention, label, channel, segment_label, customer_row.first_name,
            action.predicted_rel_lift, occasion_theme=occasion_theme, product_name=product_name,
        )
        return text, source

    def send(self, customer_id: str, channel: str, text: str, meta: dict,
              also_channel: str | None = None) -> None:
        self.memory.append(customer_id, channel=channel, role="agent", text=text, meta=meta)
        if also_channel and also_channel != channel:
            self.memory.append(customer_id, channel=also_channel, role="agent", text=text,
                                meta={**meta, "relayed_from": channel})
        # ── Real-phone relay via Baileys outbound queue ────────────────────
        # If this customer has a real phone registered, queue the message for
        # the Baileys bridge (which polls /api/wa/outbound every 5s).
        # Also log the turn in mem0 so future replies are context-aware.
        try:
            import wa_registry as wr
            phone = wr.get_phone_for_customer(customer_id)
            if phone:
                # Lazy import to avoid circular dependency at module load
                from main import queue_whatsapp_outbound
                queue_whatsapp_outbound(phone, text)
        except Exception as exc:
            print(f"[agent] Baileys outbound skipped for {customer_id}: {exc}")
        try:
            from mem0_memory import mem0_store
            mem0_store.add_event(customer_id, channel,
                                 f"Agent sent proactive message: {text[:120]}")
        except Exception:
            pass


class CriticAgent:
    """Closes the loop: compares predicted lift to the ground-truth effect for
    that exact customer + intervention once the outcome 'resolves', then
    nudges the causal engine's correction factor -- the agent's confidence
    self-corrects live instead of being graded once after the fact.
    """

    def __init__(self, engine: UpliftEngine, ledger: Ledger, bandit: ThompsonBandit):
        self.engine = engine
        self.ledger = ledger
        self.bandit = bandit

    def resolve(self, entry_id: int, customer_row: pd.Series, intervention: str) -> dict:
        true_abs = customer_row[f"p1_{intervention}"] - customer_row["p0"]
        true_rel = true_abs / customer_row["p0"] if customer_row["p0"] > 0 else 0.0
        entry = self.ledger.resolve(entry_id, float(true_rel))
        self.engine.apply_correction(intervention, float(true_rel), entry["predicted_rel_lift"])
        self.bandit.update(customer_row.segment, intervention, success=true_rel > 0)
        return entry


class AgentLoop:
    def __init__(self, engine: UpliftEngine, memory: MemoryStore, ledger: Ledger, customers: pd.DataFrame,
                 bandit: ThompsonBandit | None = None, signal_registry: SignalRegistry | None = None):
        self.engine = engine
        self.memory = memory
        self.ledger = ledger
        self.customers = customers.set_index("customer_id", drop=False)
        self.bandit = bandit or ThompsonBandit()
        self.signal_registry = signal_registry
        self.strategist = StrategistAgent(engine, self.bandit)
        self.guardrail = GuardrailAgent()
        self.execution = ExecutionAgent(memory)
        self.critic = CriticAgent(engine, ledger, self.bandit)
        # Human-in-the-loop: when enabled, "acted" decisions are parked as
        # `pending` and wait for an explicit approve/reject before the message
        # is actually sent and the outcome is allowed to resolve.
        self.hitl_enabled = False
        self.pending: dict[int, dict] = {}

    def get_customer(self, customer_id: str) -> pd.Series:
        return self.customers.loc[customer_id]

    @staticmethod
    def _step(agent: str, role: str, summary: str, status: str = "ok",
              detail: str | None = None, data: dict | None = None) -> dict:
        """One line in the visible agent-room transcript."""
        return {"agent": agent, "role": role, "summary": summary,
                "status": status, "detail": detail, "data": data or {}}

    async def handle_event(self, customer_id: str, event: str, broadcast,
                            product_id: str | None = None, occasion_key: str | None = None,
                            occasion_theme: str | None = None) -> None:
        row = self.get_customer(customer_id)
        seg_label = C.SEGMENTS[row.segment]["label"]
        is_demo = str(customer_id).startswith("DEMO_")
        product = catalog.PRODUCTS_BY_ID.get(product_id) if product_id else None
        product_name = product["name"] if product else None
        delib: list[dict] = []

        # ── Orchestrator: open the room ───────────────────────────────────
        ctx_bits = []
        if product_name:
            ctx_bits.append(f"viewing {product_name}")
        if occasion_theme:
            ctx_bits.append(f"occasion: {occasion_theme}")
        delib.append(self._step(
            "Orchestrator", "router",
            f"New signal '{event}' from {row.first_name} ({seg_label})"
            + (f" — {', '.join(ctx_bits)}" if ctx_bits else ""),
            status="info",
            detail="Routing to the Strategist for a causal-uplift recommendation.",
            data={"event": event, "segment": seg_label, "customer_id": customer_id},
        ))

        if event == "reached_purchase":
            delib.append(self._step(
                "Strategist", "causal-uplift", "Customer already converted — no incremental lift to capture.",
                status="info", detail="Suppressing any spend; a message here would only add cost and fatigue."))
            entry = self.ledger.record_hold(
                customer_id=customer_id, first_name=row.first_name, segment=seg_label,
                reason="already converted -- no action needed", intervention=None, channel=None,
                predicted_rel_lift=0.0, predicted_revenue=0.0, cost=0.0, message=None, message_source=None,
                product_id=product_id, product_name=product_name, occasion_key=occasion_key,
                deliberation=delib,
            )
            await broadcast({"type": "decision", "entry": entry})
            return

        signal = self.signal_registry.get(customer_id) if self.signal_registry else None
        action, suppress_reason, scored = self.strategist.decide(row, signal)

        # Strategist transcript: show the ranked candidate interventions.
        if scored:
            ranked = ", ".join(
                f"{C.INTERVENTIONS[c.intervention]['label']} ({c.predicted_rel_lift*100:+.1f}%, ROI {c.expected_roi:.1f})"
                for _, c in scored[:3]
            )
            delib.append(self._step(
                "Strategist", "causal-uplift",
                f"Scored {len(scored)} interventions on LightGBM uplift × Thompson-bandit reliability. Top: {ranked}.",
                status="ok",
                detail="Each arm's causal point-estimate is reweighted by a sampled Beta posterior so under-explored arms still get a chance.",
                data={"candidates": [
                    {"intervention": c.intervention,
                     "label": C.INTERVENTIONS[c.intervention]["label"],
                     "predicted_rel_lift": round(c.predicted_rel_lift, 4),
                     "expected_roi": round(c.expected_roi, 2),
                     "bandit_reliability": round(c.bandit_reliability, 3),
                     "score": round(score, 3)}
                    for score, c in scored[:5]
                ]},
            ))

        if action is None:
            reason = suppress_reason or "predicted lift below action threshold -- holding to avoid fatigue"
            delib.append(self._step(
                "Strategist", "causal-uplift",
                f"Holding: {reason}.", status="warn",
                detail=f"Top arm is under the {C.MIN_REL_LIFT_TO_ACT*100:.0f}% minimum-lift bar to justify a contact."
                if not suppress_reason else "Live conversation signal says this customer should not be marketed to right now."))
            entry = self.ledger.record_hold(
                customer_id=customer_id, first_name=row.first_name, segment=seg_label,
                reason=reason,
                intervention=None, channel=None, predicted_rel_lift=0.0, predicted_revenue=0.0,
                cost=0.0, message=None, message_source=None,
                product_id=product_id, product_name=product_name, occasion_key=occasion_key,
                deliberation=delib,
            )
            await broadcast({"type": "decision", "entry": entry})
            return

        delib.append(self._step(
            "Strategist", "causal-uplift",
            f"Recommends {C.INTERVENTIONS[action.intervention]['label']} — predicted {action.predicted_rel_lift*100:+.1f}% lift, "
            f"₹{action.expected_revenue:.0f} expected revenue at ₹{action.cost:.0f} cost.",
            status="ok",
            detail=f"Bandit reliability {action.bandit_reliability:.2f}. Passing to Guardrail for responsible-AI checks.",
            data={"intervention": action.intervention, "predicted_rel_lift": round(action.predicted_rel_lift, 4),
                  "expected_roi": round(action.expected_roi, 2)},
        ))

        ok, reason = self.guardrail.precheck(customer_id, action.cost)
        if not ok:
            delib.append(self._step(
                "Guardrail", "responsible-ai", f"Blocked: {reason}.", status="blocked",
                detail="Frequency cap or daily budget would be exceeded — refusing to spend."))
            entry = self.ledger.record_hold(
                customer_id=customer_id, first_name=row.first_name, segment=seg_label,
                reason=f"guardrail blocked: {reason}", intervention=action.intervention,
                channel=C.INTERVENTIONS[action.intervention]["channel"],
                predicted_rel_lift=action.predicted_rel_lift, predicted_revenue=action.expected_revenue,
                cost=action.cost, message=None, message_source=None,
                product_id=product_id, product_name=product_name, occasion_key=occasion_key,
                deliberation=delib,
            )
            await broadcast({"type": "decision", "entry": entry})
            return

        delib.append(self._step(
            "Guardrail", "responsible-ai", "Frequency cap and budget checks passed.", status="ok",
            detail=f"{self.guardrail.action_counts.get(customer_id, 0)}/{C.MAX_ACTIONS_PER_CUSTOMER_PER_DAY} contacts used · "
                   f"₹{self.guardrail.budget_spent:.0f}/₹{C.DAILY_BUDGET_USD} budget spent."))

        text, source = self.execution.draft(row, action, occasion_theme=occasion_theme, product_name=product_name)
        delib.append(self._step(
            "Execution", "copywriter",
            f"Drafted {C.INTERVENTIONS[action.intervention]['channel']} copy via {source}.",
            status="ok", detail=text))

        safe, reason2 = self.guardrail.brand_safety(text)
        if not safe:
            delib.append(self._step(
                "Guardrail", "responsible-ai", f"Brand-safety blocked the draft: {reason2}.", status="blocked",
                detail="Copy was suppressed before sending."))
            entry = self.ledger.record_hold(
                customer_id=customer_id, first_name=row.first_name, segment=seg_label,
                reason=f"guardrail blocked: {reason2}", intervention=action.intervention,
                channel=C.INTERVENTIONS[action.intervention]["channel"],
                predicted_rel_lift=action.predicted_rel_lift, predicted_revenue=action.expected_revenue,
                cost=action.cost, message=text, message_source=source,
                product_id=product_id, product_name=product_name, occasion_key=occasion_key,
                deliberation=delib,
            )
            await broadcast({"type": "decision", "entry": entry})
            return

        delib.append(self._step(
            "Guardrail", "responsible-ai", "Brand-safety check passed on the drafted copy.", status="ok"))

        channel = C.INTERVENTIONS[action.intervention]["channel"]
        also_channel = "whatsapp" if is_demo else None
        common = dict(
            customer_id=customer_id, first_name=row.first_name, segment=seg_label,
            intervention=action.intervention,
            intervention_label=C.INTERVENTIONS[action.intervention]["label"],
            channel=channel, predicted_rel_lift=action.predicted_rel_lift,
            predicted_revenue=action.expected_revenue, cost=action.cost, roi=action.expected_roi,
            message=text, message_source=source,
            product_id=product_id, product_name=product_name, occasion_key=occasion_key,
            bandit_reliability=round(action.bandit_reliability, 3),
        )

        # ── Human-in-the-loop gate ────────────────────────────────────────
        # Only gate the demo personas the operator is actively working with;
        # the synthetic background population keeps flowing autonomously so the
        # approval queue stays meaningful instead of flooding.
        if self.hitl_enabled and is_demo:
            delib.append(self._step(
                "Orchestrator", "router", "Human-in-the-loop is ON — parking this action for review before it sends.",
                status="warn", detail="Approve to send + meter spend, or reject to suppress."))
            entry = self.ledger.record_decision(deliberation=delib, **common)
            self.ledger.update_status(entry["id"], "pending")
            self.pending[entry["id"]] = {
                "customer_id": customer_id, "intervention": action.intervention,
                "channel": channel, "also_channel": also_channel, "cost": action.cost,
                "text": text, "product_id": product_id, "occasion_key": occasion_key,
            }
            await broadcast({"type": "decision", "entry": entry})
            return

        # ── Autonomous path: commit, send, and resolve ────────────────────
        self.guardrail.commit(customer_id, action.cost)
        self.execution.send(customer_id, channel, text, meta={
            "intervention": action.intervention, "product_id": product_id, "occasion_key": occasion_key,
        }, also_channel=also_channel)
        delib.append(self._step(
            "Execution", "dispatch", f"Sent via {channel}" + (f" + relayed to {also_channel}" if also_channel else "") + ".",
            status="ok", detail="Outcome will resolve shortly; Critic will compare predicted vs actual lift."))
        entry = self.ledger.record_decision(deliberation=delib, **common)
        await broadcast({"type": "decision", "entry": entry})
        asyncio.create_task(self._resolve_later(entry, row, action.intervention, broadcast))

    async def _resolve_later(self, entry: dict, row: pd.Series, intervention: str, broadcast) -> None:
        await asyncio.sleep(3.5)  # simulated time-to-outcome
        resolved = self.critic.resolve(entry["id"], row, intervention)
        err_pp = (resolved.get("error") or 0.0) * 100
        on_target = err_pp < 8.0
        resolved.setdefault("deliberation", []).append(self._step(
            "Critic", "self-correction",
            f"Resolved: predicted {entry['predicted_rel_lift']*100:+.1f}%, actual {resolved['actual_rel_lift']*100:+.1f}% "
            f"(error {err_pp:.1f}pp — {'on target' if on_target else 'correcting'}).",
            status="ok" if on_target else "warn",
            detail="Nudged this intervention's live correction factor and updated the Thompson-bandit posterior."))
        await broadcast({"type": "resolution", "entry": resolved, "calibration": self.ledger.calibration()})

    # ── Human-in-the-loop actions ─────────────────────────────────────────
    async def approve_pending(self, entry_id: int, broadcast, actor: str = "human reviewer") -> dict | None:
        p = self.pending.pop(entry_id, None)
        entry = self.ledger.get(entry_id)
        if p is None or entry is None:
            return None
        self.guardrail.commit(p["customer_id"], p["cost"])
        self.execution.send(p["customer_id"], p["channel"], p["text"], meta={
            "intervention": p["intervention"], "product_id": p["product_id"], "occasion_key": p["occasion_key"],
        }, also_channel=p["also_channel"])
        entry.setdefault("deliberation", []).append(self._step(
            "Human", "approval", f"Approved by {actor} — sending now.", status="ok"))
        self.ledger.update_status(entry_id, "acted")
        await broadcast({"type": "resolution", "entry": entry, "calibration": self.ledger.calibration()})
        row = self.get_customer(p["customer_id"])
        asyncio.create_task(self._resolve_later(entry, row, p["intervention"], broadcast))
        return entry

    async def reject_pending(self, entry_id: int, broadcast, actor: str = "human reviewer") -> dict | None:
        p = self.pending.pop(entry_id, None)
        entry = self.ledger.get(entry_id)
        if p is None or entry is None:
            return None
        entry.setdefault("deliberation", []).append(self._step(
            "Human", "approval", f"Rejected by {actor} — message suppressed, no spend metered.", status="blocked"))
        self.ledger.update_status(entry_id, "rejected", resolved=True)
        await broadcast({"type": "resolution", "entry": entry, "calibration": self.ledger.calibration()})
        return entry
