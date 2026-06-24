"""Foresight API.

On startup: generate the synthetic journey + event timeline, train the causal
brain once, and wire up the agent loop (Strategist / Guardrail / Execution /
Critic), the cross-channel memory store, the live simulator, the storefront
catalog + shopper registry, the occasion/trend engine, and the Time Machine.
A websocket streams every autonomous decision + resolution to the frontend's
Mission Control feed; REST endpoints serve the storefront, the WhatsApp-skin
concierge, the CRM campaign drafts, and explainability.
"""
from __future__ import annotations

import asyncio
import dataclasses
import re
from contextlib import asynccontextmanager
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, Form, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

import catalog
import catalog_scope
import config as C
import crm
import datagen
import explainer
import forecast
import images
import llm
import nlp
import occasions as O
import policies
import recommender
import sarvam
import stylist
import supervisor
import wa_registry
from agent import AgentLoop
from bandit import ThompsonBandit
from causal import UpliftEngine
from clock import CLOCK
from context import ShopperRegistry, TrendAnalyzer, summarize_customer
from ledger import Ledger
from chat_memory import chat_memory_mgr
from mem0_memory import mem0_store
from memory import MemoryStore
from multi_agent import orchestrator
from signals import SignalRegistry
from simulator import LiveSimulator
from support import SupportCaseStore
from tools import build_tools

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_DATA_DIR.mkdir(parents=True, exist_ok=True)

# ── Outbound queue for Baileys bridge (proactive agent → real WhatsApp) ──
# ExecutionAgent enqueues here; bridge polls GET /api/wa/outbound.
import uuid as _uuid
_WA_OUTBOUND: dict[str, dict] = {}   # id → {phone, text}

STATE: dict = {}
_SOCKETS: set[WebSocket] = set()
_PENDING_ABANDON: dict[str, asyncio.Task] = {}


async def broadcast(payload: dict) -> None:
    dead = []
    for ws in _SOCKETS:
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _SOCKETS.discard(ws)


@asynccontextmanager
async def lifespan(app: FastAPI):
    customers = datagen.generate_customers()
    demo_personas = datagen.make_demo_personas()
    timeline = datagen.build_event_timeline(customers)  # synthetic-only replay
    all_customers = pd.concat([customers, demo_personas], ignore_index=True)

    engine = UpliftEngine(customers)  # trained on the synthetic population only
    engine.train()

    memory = MemoryStore(db_path=_DATA_DIR / "memory.db")  # survives restarts for live WA/email
    ledger = Ledger()
    bandit = ThompsonBandit()
    signal_registry = SignalRegistry()
    agent_loop = AgentLoop(engine, memory, ledger, all_customers, bandit=bandit, signal_registry=signal_registry)
    simulator = LiveSimulator(agent_loop, timeline, broadcast, speed=4.0)
    shopper_registry = ShopperRegistry()
    trend_analyzer = TrendAnalyzer(customers, shopper_registry)

    STATE["customers"] = customers
    STATE["all_customers"] = all_customers
    STATE["engine"] = engine
    STATE["memory"] = memory
    STATE["ledger"] = ledger
    STATE["agent_loop"] = agent_loop
    STATE["simulator"] = simulator
    STATE["shopper_registry"] = shopper_registry
    STATE["trend_analyzer"] = trend_analyzer
    STATE["bandit"] = bandit
    STATE["signal_registry"] = signal_registry

    support_store = SupportCaseStore()
    STATE["support_store"] = support_store
    # Seed demo/support history only on a fresh store (avoid duplicating after restart)
    _seed_demo = len(memory.customer_ids()) == 0
    if _seed_demo:
        for case in support_store.list():
            memory.append(case.customer_id, "email_support", "customer", f"{case.subject}: {case.body}",
                          meta={"case_id": case.case_id, "case_type": case.case_type, "seeded": True})
            try:
                mem0_store.add_event(
                    case.customer_id, "email_support",
                    f"Open support case ({case.case_type}): {case.subject} — {case.body[:220]}",
                )
            except Exception:
                pass

        # ── Seed rich demo chat history from datagen.DEMO_CHAT_SEEDS ────────────
        import time as _time_mod
        _seed_base_ts = _time_mod.time() - 3600 * 48  # seed history as 48h old
        for _cid, _turns in datagen.DEMO_CHAT_SEEDS.items():
            for _i, (_ch, _role, _txt) in enumerate(_turns):
                memory.append(_cid, _ch, _role, _txt,
                              meta={"seeded": True, "ts_override": _seed_base_ts + _i * 600})
            # Push cross-channel facts into mem0 so semantic search + UI panel work on load
            _facts = [f"[{ch}] {txt}" for ch, role, txt in _turns if role in ("customer", "system")]
            if _facts:
                try:
                    mem0_store.add_event(_cid, "system", "Demo persona history: " + " · ".join(_facts[-5:]))
                except Exception:
                    pass
    else:
        print(f"[memory] skipping demo seed — {len(memory.customer_ids())} customers already in store")

    # ── Seed cart + wishlist state from datagen.DEMO_SHOP_SEEDS ────────────
    for _cid, _state in datagen.DEMO_SHOP_SEEDS.items():
        _prof = shopper_registry.get(_cid)
        for _pid in _state.get("cart", []):
            if _pid in catalog.PRODUCTS_BY_ID:
                _prof.record("add_to_cart", _pid)
        for _pid in _state.get("wishlist", []):
            if _pid in catalog.PRODUCTS_BY_ID:
                _prof.record("wishlist_add", _pid)

    STATE["tools"] = build_tools(STATE)

    photo_count = images.attach_images(catalog.PRODUCTS) if images.has_key() else 0
    print(f"[foresight] ready: {len(customers):,} customers, {len(timeline):,} timeline events, "
          f"{len(catalog.PRODUCTS)} products ({photo_count} with real photos), {len(STATE['tools'])} agent tools, "
          f"llm={llm.provider_name()}, images={'pexels' if images.has_key() else 'illustrated'}")
    simulator.start()
    yield
    simulator.pause()
    STATE.clear()


app = FastAPI(title="Foresight API", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(KeyError)
async def _unknown_id_handler(request: Request, exc: KeyError):
    # Looking up an unknown customer_id raises KeyError deep in pandas'
    # .loc -- surface that as a clean 404 instead of a raw 500/stack trace.
    return JSONResponse(status_code=404, content={"detail": f"not found: {exc}"})


class ChatRequest(BaseModel):
    customer_id: str
    channel: str
    message: str
    display_lang: str = "en-IN"    # target language for reply translation
    audio_base64: str | None = None  # optional voice note (base64 encoded)
    audio_mime:   str = "audio/ogg; codecs=opus"


class SpeedRequest(BaseModel):
    speed: float


class ShopEventRequest(BaseModel):
    customer_id: str
    type: str  # view | add_to_cart | remove_from_cart | wishlist_add | wishlist_remove | checkout
    product_id: str | None = None


class ClockSetRequest(BaseModel):
    iso: str


class ScheduleRequest(BaseModel):
    scheduled_for: str | None = None


def _active_occasion_context(product_id: str | None = None) -> tuple[str | None, str | None]:
    active = O.active_occasions(CLOCK.now())
    product_tags = set(catalog.PRODUCTS_BY_ID[product_id]["tags"]) if product_id in catalog.PRODUCTS_BY_ID else None
    occ = O.headline(active, product_tags)
    if occ is None:
        return None, None
    return occ.key, occ.theme


# --------------------------------------------------------------------- core
@app.get("/api/health")
def health():
    return {"status": "ok", "ready": "engine" in STATE}


@app.get("/api/meta")
def meta():
    return {
        "segments": [{"key": k, "label": v["label"]} for k, v in C.SEGMENTS.items()],
        "interventions": [{"key": k, **v} for k, v in C.INTERVENTIONS.items()],
        "concierge_channels": C.CONCIERGE_CHANNELS,
        "guardrails": {
            "max_actions_per_day": C.MAX_ACTIONS_PER_CUSTOMER_PER_DAY,
            "daily_budget_usd": C.DAILY_BUDGET_USD,
            "min_rel_lift_to_act": C.MIN_REL_LIFT_TO_ACT,
        },
        "llm_mode": llm.provider_name(),
    }


@app.get("/api/demo/personas")
def demo_personas():
    return {"personas": [
        {
            "customer_id":    p["customer_id"],
            "first_name":     p["first_name"],
            "segment":        p["segment"],
            "segment_label":  C.SEGMENTS[p["segment"]]["label"],
            "city":           p.get("city", "India"),
            "preferred_language": p.get("preferred_language", "en-IN"),
            "preferred_tags": p.get("preferred_tags", ""),
        }
        for p in datagen.DEMO_PERSONAS
    ]}


@app.get("/api/customers")
def customers(limit: int = 60):
    df = STATE["customers"]
    pool = df[df.reached_intent].head(limit)
    return {
        "customers": [
            {
                "customer_id": r.customer_id, "first_name": r.first_name,
                "segment": r.segment, "segment_label": C.SEGMENTS[r.segment]["label"],
                "reached_purchase": bool(r.reached_purchase),
            }
            for r in pool.itertuples()
        ]
    }


@app.get("/api/customer/{customer_id}")
def customer_detail(customer_id: str):
    row = STATE["agent_loop"].get_customer(customer_id)
    history = STATE["memory"].history(customer_id, limit=80)
    return {
        "customer_id": customer_id, "first_name": row.first_name,
        "segment": row.segment, "segment_label": C.SEGMENTS[row.segment]["label"],
        "history": [dataclasses.asdict(m) for m in history],
    }


@app.get("/api/context/{customer_id}")
def context_detail(customer_id: str):
    row = STATE["agent_loop"].get_customer(customer_id)
    seg_label = C.SEGMENTS[row.segment]["label"]
    return summarize_customer(customer_id, row.first_name, seg_label, STATE["shopper_registry"], STATE["memory"])


@app.get("/api/ledger")
def ledger(limit: int = 60):
    return {"entries": STATE["ledger"].recent(limit), "calibration": STATE["ledger"].calibration()}


@app.get("/api/calibration")
def calibration():
    led = STATE["ledger"]
    return {
        **led.calibration(),
        "total_spent": led.total_spent(),
        "total_projected_revenue": led.total_projected_revenue(),
        "correction_factors": STATE["engine"].correction,
    }


@app.get("/api/explain/{entry_id}")
def explain(entry_id: int):
    result = explainer.explain_entry(STATE["ledger"], STATE["engine"], entry_id)
    if "error" in result:
        raise HTTPException(404, result["error"])
    return result


@app.get("/api/bandit/status")
def bandit_status():
    return {"arms": STATE["bandit"].status()}


@app.get("/api/trends/forecast")
def trends_forecast():
    return {"rising": forecast.rising_tags(8)}


@app.get("/api/shop/stylist/{customer_id}")
def shop_stylist(customer_id: str):
    row = STATE["agent_loop"].get_customer(customer_id)
    seg_label = C.SEGMENTS[row.segment]["label"]
    profile = STATE["shopper_registry"].get(customer_id)
    active = O.active_occasions(CLOCK.now())
    headline = O.headline(active)
    occ_tags = set(headline.tags) if headline else set()
    result = stylist.compose_look(profile.events, occ_tags, headline.label if headline else None,
                                   seg_label, row.first_name)
    return result


class AgentOpsRequest(BaseModel):
    question: str


@app.post("/api/agent_ops/ask")
def agent_ops_ask(req: AgentOpsRequest):
    return supervisor.ask(STATE["tools"], req.question)


# ----------------------------------------------------------------- support
def _case_payload(case) -> dict:
    row = STATE["agent_loop"].get_customer(case.customer_id)
    return {
        "case_id": case.case_id, "customer_id": case.customer_id, "first_name": row.first_name,
        "segment_label": C.SEGMENTS[row.segment]["label"], "subject": case.subject, "body": case.body,
        "case_type": case.case_type, "status": case.status, "sentiment": case.sentiment,
        "intent": case.intent, "policy": case.policy, "ai_draft": case.ai_draft,
        "draft_source": case.draft_source, "reply_text": case.reply_text, "created_at": case.created_at,
    }


@app.get("/api/support/cases")
def support_cases(customer_id: str | None = None, status: str | None = None):
    cases = STATE["support_store"].list(customer_id=customer_id, status=status)
    return {"cases": [_case_payload(c) for c in cases]}


@app.get("/api/support/case/{case_id}")
def support_case_detail(case_id: int):
    case = STATE["support_store"].get(case_id)
    return _case_payload(case)


@app.post("/api/support/case/{case_id}/draft")
def support_case_draft(case_id: int):
    store = STATE["support_store"]
    case = store.get(case_id)
    row = STATE["agent_loop"].get_customer(case.customer_id)
    seg_label = C.SEGMENTS[row.segment]["label"]
    # Unified memory pipeline — same path as WhatsApp concierge
    query = f"{case.subject} {case.body}".strip()
    ctx_packet, _ = chat_memory_mgr.get_context(
        case.customer_id, "email_support", query,
        first_name=row.first_name, skip_guardrails=True,
    )
    store.draft(case_id, row.first_name, seg_label, ctx_packet.combined)
    mem0_used = [ln.strip(" -•\t") for ln in (ctx_packet.mem0_context or "").splitlines()
                 if ln.strip() and not ln.strip().startswith("[")]
    return {**_case_payload(case), "mem0_used": mem0_used}


class SupportReplyRequest(BaseModel):
    text: str


@app.post("/api/support/case/{case_id}/reply")
def support_case_reply(case_id: int, req: SupportReplyRequest):
    store = STATE["support_store"]
    case = store.reply(case_id, req.text)
    STATE["memory"].append(case.customer_id, "email_support", "agent", req.text,
                            meta={"case_id": case_id, "source": "support_rep"})
    # Persist via the same pipeline as WhatsApp — PII scrub + cache invalidation + mem0
    chat_memory_mgr.record_turn(
        case.customer_id, "email_support",
        f"Support case: {case.subject} — {case.body}",
        req.text,
    )
    return _case_payload(case)


@app.get("/api/support/analytics")
def support_analytics():
    return STATE["support_store"].analytics()


class CopilotRequest(BaseModel):
    question: str
    customer_id: str | None = None
    case_id: int | None = None


@app.post("/api/support/copilot/ask")
def support_copilot_ask(req: CopilotRequest):
    """Thin wrapper around the Supervisor for the floating Support Copilot --
    injects which customer/case the rep is currently looking at so the rep
    doesn't have to restate it on every question."""
    prefix_bits = []
    if req.case_id is not None:
        case = STATE["support_store"].get(req.case_id)
        prefix_bits.append(f"The support rep is currently viewing case #{req.case_id} "
                            f"({case.case_type}) for customer {case.customer_id}.")
    elif req.customer_id:
        prefix_bits.append(f"The support rep is currently viewing customer {req.customer_id}.")
    prefixed = (" ".join(prefix_bits) + " " if prefix_bits else "") + req.question
    return supervisor.ask(STATE["tools"], prefixed)


# ------------------------------------------------------------------- sim ctl
@app.get("/api/sim/status")
def sim_status():
    return STATE["simulator"].status()


@app.post("/api/sim/start")
async def sim_start():
    # Must be async: simulator.start() calls asyncio.create_task(), which needs
    # a running event loop in the current thread. A sync endpoint runs in a
    # threadpool with no loop, so create_task() raises RuntimeError -- this is
    # why pausing then restarting the sim from the dashboard would 500 once the
    # background task had actually stopped.
    STATE["simulator"].start()
    return STATE["simulator"].status()


@app.post("/api/sim/pause")
def sim_pause():
    STATE["simulator"].pause()
    return STATE["simulator"].status()


@app.post("/api/sim/speed")
def sim_speed(req: SpeedRequest):
    STATE["simulator"].set_speed(req.speed)
    return STATE["simulator"].status()


# ------------------------------------------------------- human-in-the-loop
@app.get("/api/hitl/state")
def hitl_state():
    loop = STATE["agent_loop"]
    pending = [STATE["ledger"].get(eid) for eid in list(loop.pending.keys())]
    pending = [e for e in pending if e is not None]
    return {"enabled": loop.hitl_enabled, "pending_count": len(pending),
            "pending": list(reversed(pending))}


@app.post("/api/hitl/toggle")
def hitl_toggle():
    loop = STATE["agent_loop"]
    loop.hitl_enabled = not loop.hitl_enabled
    return {"enabled": loop.hitl_enabled}


@app.post("/api/hitl/approve/{entry_id}")
async def hitl_approve(entry_id: int):
    entry = await STATE["agent_loop"].approve_pending(entry_id, broadcast)
    if entry is None:
        raise HTTPException(404, "no such pending decision")
    return entry


@app.post("/api/hitl/reject/{entry_id}")
async def hitl_reject(entry_id: int):
    entry = await STATE["agent_loop"].reject_pending(entry_id, broadcast)
    if entry is None:
        raise HTTPException(404, "no such pending decision")
    return entry


# -------------------------------------------------------------- concierge
@app.post("/api/chat")
async def chat(req: ChatRequest):
    memory = STATE["memory"]
    row = STATE["agent_loop"].get_customer(req.customer_id)

    # ── 0. Voice note → text (if audio_base64 present) ──────────────────
    raw_message = req.message
    if req.audio_base64:
        import base64 as _b64, tempfile as _tmp, os as _os2
        try:
            audio_bytes = _b64.b64decode(req.audio_base64)
            suffix = ".ogg" if "ogg" in req.audio_mime else ".m4a"
            with _tmp.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name
            stt_lang = req.display_lang if req.display_lang != "en-IN" else "unknown"
            transcript = sarvam.transcribe(
                tmp_path, language_code=stt_lang, mime_hint=req.audio_mime,
            )
            _os2.unlink(tmp_path)
            if transcript:
                raw_message = transcript
        except Exception as _ve:
            print(f"[chat] voice decode failed: {_ve}")

    # ── 1. Detect language + translate to English for AI processing ──────
    detected_lang, english_msg = sarvam.detect_and_translate(raw_message)

    # ── 2. NLP signal classification ────────────────────────────────────
    classification = nlp.classify_message(english_msg)
    signal = STATE["signal_registry"].record(req.customer_id, english_msg, classification)
    memory.append(req.customer_id, req.channel, "customer", raw_message,
                  meta={"signal": classification, "detected_lang": detected_lang,
                        "english_text": english_msg if detected_lang != "en-IN" else None})

    seg_label = C.SEGMENTS[row.segment]["label"]

    # ── 3. Production memory pipeline → multi-agent routing ─────────────
    ctx_packet, in_gr = chat_memory_mgr.get_context(
        req.customer_id, req.channel, english_msg, first_name=row.first_name,
    )
    if not in_gr.passed:
        reply_en, source = in_gr.message, "guardrail"
    else:
        agent_resp = orchestrator.route(
            customer_id=req.customer_id,
            channel=req.channel,
            user_message=english_msg,
            first_name=row.first_name,
            segment=getattr(row, "segment", "browser"),
            segment_label=seg_label,
            mem0_context=ctx_packet.mem0_context,
            raw_context=ctx_packet.recent_history,
        )
        reply_en = agent_resp.reply
        source   = agent_resp.agent_name

    # ── 4. Translate reply to the requested display language ─────────────
    # Priority: explicit display_lang param > detected input language > en-IN
    target_lang = req.display_lang if req.display_lang != "en-IN" else detected_lang
    reply = sarvam.translate_reply(reply_en, target_lang) if target_lang != "en-IN" else reply_en

    meta = {"source": source, "agent": source, "detected_lang": detected_lang,
            "reply_lang": target_lang}
    if source == "template":
        meta["continuity"] = True
    memory.append(req.customer_id, req.channel, "agent", reply_en, meta=meta)
    if in_gr.passed and source != "guardrail":
        chat_memory_mgr.record_turn(req.customer_id, req.channel, english_msg, reply_en)

    # Surface the cross-channel memories that were actually injected into this
    # reply, so the UI can show memory being used (not just stored).
    mem0_used = [ln.strip(" -•\t") for ln in (ctx_packet.mem0_context or "").splitlines()
                 if ln.strip() and not ln.strip().startswith("[")]

    return {"reply": reply, "reply_en": reply_en, "source": source,
            "detected_lang": detected_lang, "reply_lang": target_lang,
            "signal": {"intent": signal.intent, "sentiment": signal.sentiment, "opt_out": signal.opt_out},
            "mem0_used": mem0_used,
            "history": [dataclasses.asdict(m) for m in memory.history(req.customer_id, limit=80)]}


# --------------------------------------------------------- Baileys webhook
# Real WhatsApp bot: Baileys Node.js bridge POSTs here for every inbound
# message and expects { reply } back.  Bridge sends the reply over WhatsApp.
# Flow: phone → customer lookup / onboard → Sarvam STT/translate →
#       mem0 semantic context → concierge pipeline → translate reply →
#       JSON reply to bridge → bridge sends via Baileys.

def _get_or_build_row(customer_id: str, name: str | None = None) -> pd.Series:
    """Return a customer row from the agent loop, or build a minimal default
    Series for newly onboarded real-phone users (who aren't in the synthetic
    training population but still deserve a proper concierge experience).
    """
    try:
        return STATE["agent_loop"].get_customer(customer_id)
    except KeyError:
        pass
    defaults = datagen.DEMO_PERSONAS[0].copy()
    defaults["customer_id"] = customer_id
    defaults["first_name"]  = name or "there"
    defaults["segment"]     = "browser"
    row = pd.Series(defaults)
    try:
        df = STATE["agent_loop"].customers
        new_row = pd.DataFrame([defaults]).set_index("customer_id")
        STATE["agent_loop"].customers = pd.concat([df, new_row])
    except Exception:
        pass
    return row


# ──────────────── Demo persona switching over real WhatsApp ───────────────
# One real phone can "step into" any demo customer and switch between them
# mid-chat, so a presenter can show that memory is distinct + consistent per
# user. Commands:  /users (list) · /user <name> (switch) · /whoami · /reset
def _demo_token_map() -> dict[str, str]:
    m: dict[str, str] = {}
    for p in datagen.DEMO_PERSONAS:
        cid = p["customer_id"]
        m[cid.lower()] = cid
        m[cid.lower().replace("demo_", "")] = cid
        if p.get("first_name"):
            m[p["first_name"].lower()] = cid
    return m


_DEMO_TOKENS = _demo_token_map()


def _resolve_demo(token: str) -> str | None:
    t = token.strip().lower().replace(" ", "")
    return _DEMO_TOKENS.get(t) or _DEMO_TOKENS.get(t.replace("demo_", ""))


def _persona_list_msg() -> str:
    lines = ["🧑‍🤝‍🧑 *Step into a demo customer* — reply `/user <name>`:\n"]
    for p in datagen.DEMO_PERSONAS:
        seg = C.SEGMENTS.get(p["segment"], {}).get("label", p["segment"])
        city = p.get("city", "")
        lines.append(f"• *{p['first_name']}* — {seg}{', ' + city if city else ''}")
    lines.append("\nExample: `/user rohan`. Then chat normally. "
                 "Switch anytime with `/user <name>`, see who you are with `/whoami`, or `/reset`.")
    lines.append("Languages: `/lang hindi`, `/lang tamil`, or `/langs` for the full list.")
    return "\n".join(lines)


def _reply_target_lang(phone: str, row, detected_lang: str) -> str:
    """Explicit /lang choice wins; never override with voice-detected language."""
    if wa_registry.is_lang_explicit(phone):
        return wa_registry.get_preferred_lang(phone)
    pref = wa_registry.get_preferred_lang(phone)
    if pref and pref != "en-IN":
        return pref
    persona_lang = getattr(row, "preferred_language", None) or ""
    if persona_lang and persona_lang != "en-IN":
        return persona_lang
    return detected_lang


def _clean_display_name(name: str | None) -> str:
    """Strip WhatsApp command artefacts like '/ User Arjun' → 'Arjun'."""
    if not name:
        return "there"
    n = re.sub(r"^[/\\|\s]+", "", name.strip())
    n = re.sub(r"\s+", " ", n)
    if n.lower().startswith("user "):
        n = n[5:].strip()
    return n.title() if n else "there"


def _stt_language_hint(phone: str, row) -> str:
    """STT language hint — transcribe speech, independent of reply language."""
    lang = _reply_target_lang(phone, row, "unknown")
    return lang if lang != "en-IN" else "unknown"


def _skip_lang_prompt(phone: str, row) -> bool:
    """Demo phones and persona overrides skip the one-time language questionnaire."""
    if phone in wa_registry.DEMO_PHONE_MAP:
        return True
    if wa_registry.get_active_override(phone):
        return True
    if wa_registry.get_preferred_lang(phone) != "en-IN":
        return True
    persona_lang = getattr(row, "preferred_language", None)
    return bool(persona_lang and persona_lang != "en-IN")


_LANG_CMD_RE = re.compile(r"^/?lang(?:uage)?s?(?:\s+(.+))?$")


def _handle_lang_command(phone: str, body: str):
    """`/lang hi`, `/langs` — explicit language switching for Sarvam replies."""
    low = body.strip().lower()
    m = _LANG_CMD_RE.match(low)
    if not m:
        return None

    token = (m.group(1) or "").strip()
    if not token or token in ("list", "help", "?"):
        lines = ["🌐 *Reply languages* — use `/lang <name>`:\n"]
        for num, code in sorted(wa_registry.LANG_NUMBER_MAP.items(), key=lambda x: int(x[0])):
            name = sarvam.LANG_NAMES.get(code, code)
            lines.append(f"{num}. {name} (`{code}`)")
        lines.append("\nExamples: `/lang hindi`, `/lang 2`, `/lang ta-IN`")
        return JSONResponse({"reply": "\n".join(lines)})

    code = wa_registry.resolve_lang_token(token)
    if not code:
        return JSONResponse({"reply": f"I don't recognise \"{token}\". Send `/langs` for options."})

    wa_registry.set_preferred_lang(phone, code, explicit=True)
    wa_registry.mark_lang_asked(phone)
    wa_registry.clear_lang_pending(phone)
    name = sarvam.LANG_NAMES.get(code, code)
    return JSONResponse({"reply": f"✅ I'll reply in *{name}* from now on. Voice notes will be transcribed automatically."})


def _memory_snapshot(customer_id: str, n: int = 4) -> list[str]:
    try:
        out: list[str] = []
        for rec in (mem0_store.get_all(customer_id) or [])[:n]:
            txt = (rec.get("memory") or rec.get("text") or "").strip()
            if txt:
                out.append(txt)
        return out
    except Exception:
        return []


_SWITCH_RE = re.compile(
    r"^/?(?:user|login(?:\s+as)?|switch(?:\s+to)?|use|be|play|impersonate|id|iam|i\s*am)\s*:?\s+(.+)$"
)


def _handle_persona_command(phone: str, body: str):
    """Returns a JSONResponse if `body` was a persona command, else None."""
    low = body.strip().lower()
    if not low:
        return None

    if low in ("/users", "/list", "/menu", "/help", "users", "list", "menu", "help", "/switch", "switch"):
        return JSONResponse({"reply": _persona_list_msg()})

    if low in ("/whoami", "whoami", "who am i", "/me", "/current"):
        cid = wa_registry.get_customer_id(phone)
        if not cid:
            return JSONResponse({"reply": "You're not linked to any customer yet. Send `/users` to pick one."})
        persona = next((p for p in datagen.DEMO_PERSONAS if p["customer_id"] == cid), {})
        name = persona.get("first_name") or wa_registry.get_registered_name(phone) or cid
        snap = _memory_snapshot(cid)
        snap_txt = "\n".join(f"• {s[:110]}" for s in snap) if snap else "• (no stored memories yet)"
        return JSONResponse({"reply": f"👤 You're currently *{name}* (`{cid}`).\n\n🧠 I remember:\n{snap_txt}"})

    if low in ("/reset", "/logout", "reset", "logout", "/exit", "exit", "/clear"):
        wa_registry.clear_active_customer(phone)
        wa_registry.clear_lang_explicit(phone)
        wa_registry.set_onboarding_state(phone, "unknown")
        return JSONResponse({"reply": "🔄 Cleared — back to your own number. Send `/users` to step into a demo customer again."})

    token = None
    m = _SWITCH_RE.match(low)
    if m:
        token = m.group(1)
    elif low.startswith("demo_"):
        token = low
    if token is None:
        return None

    cid = _resolve_demo(token)
    if not cid:
        return JSONResponse({"reply": f"I don't have a demo customer called \"{token.strip()}\". Send `/users` to see who's available."})

    persona = next((p for p in datagen.DEMO_PERSONAS if p["customer_id"] == cid), {})
    wa_registry.set_active_customer(phone, cid)
    wa_registry.set_onboarding_state(phone, "registered")
    wa_registry.mark_lang_asked(phone)   # skip the one-time language prompt for a clean switch
    wa_registry.clear_lang_pending(phone)
    plang = persona.get("preferred_language", "en-IN")
    wa_registry.set_preferred_lang(phone, plang, explicit=True)
    _get_or_build_row(cid, name=persona.get("first_name"))
    seg = C.SEGMENTS.get(persona.get("segment", ""), {}).get("label", persona.get("segment", ""))
    city = persona.get("city", "")
    snap = _memory_snapshot(cid)
    snap_txt = "\n".join(f"• {s[:110]}" for s in snap) if snap else "• (no stored memories yet — chat to build some!)"
    lang_name = sarvam.LANG_NAMES.get(plang, plang)
    reply = (
        f"✅ You're now *{persona.get('first_name', 'this customer')}* "
        f"({seg}{', ' + city if city else ''}).\n\n"
        f"🌐 I'll reply in *{lang_name}* (change with `/lang <name>`).\n\n"
        f"🧠 Here's what I remember about you across Shop, WhatsApp & email:\n{snap_txt}\n\n"
        f"Ask me anything as {persona.get('first_name', 'them')}. Switch with `/user <name>`, check `/whoami`, or `/reset`."
    )
    return JSONResponse({"reply": reply, "customer_id": cid})


@app.post("/webhook/baileys")
async def baileys_webhook(request: Request):
    """Baileys bridge POSTs here; returns { reply } as JSON.

    Expose publicly with:  ngrok http 8011
    Bridge env:  PYTHON_URL=https://<ngrok>.ngrok.io
    """
    data   = await request.json()
    phone  = wa_registry.normalise(data.get("from", ""))
    body   = re.sub(r"^\s*/\s*", "/", str(data.get("body", "")).strip())
    audio_b64  = data.get("audio_b64")
    audio_mime = data.get("audio_mime", "audio/ogg; codecs=opus")

    # ── 0. Demo persona commands (work in any state) ───────────────────────
    # `/users`, `/user <name>`, `/whoami`, `/reset` — lets one phone step into
    # and switch between demo customers to show distinct, persistent memory.
    if body and not audio_b64:
        cmd = _handle_lang_command(phone, body) or _handle_persona_command(phone, body)
        if cmd is not None:
            return cmd

    # ── 1. Onboarding state machine ────────────────────────────────────────
    ob_state = wa_registry.onboarding_state(phone)

    if ob_state == "unknown":
        wa_registry.set_onboarding_state(phone, "awaiting_name")
        return JSONResponse({"reply": wa_registry.WELCOME_MSG + "\n\n" + _persona_list_msg()})

    if ob_state == "awaiting_name":
        norm_cmd = re.sub(r"^\s*/\s*", "/", body.strip())
        if norm_cmd.lower().startswith(("/user", "/users", "/lang", "/help", "/whoami", "/reset")):
            cmd = _handle_lang_command(phone, norm_cmd) or _handle_persona_command(phone, norm_cmd)
            if cmd is not None:
                return cmd
        name = _clean_display_name(body) or "Friend"
        customer_id = wa_registry.register_new_customer(phone, name)
        _get_or_build_row(customer_id, name=name)
        STATE["memory"].append(customer_id, "whatsapp", "system",
                               f"New customer onboarded via WhatsApp: {name}",
                               meta={"phone": phone, "onboarding": True})
        mem0_store.add_event(customer_id, "whatsapp",
                             f"Customer {name} joined Epsi Kart via WhatsApp (new onboarding)")
        confirm = wa_registry.CONFIRM_MSG.format(name=name)
        return JSONResponse({"reply": confirm, "customer_id": customer_id})

    # ── 2. Resolve customer ────────────────────────────────────────────────
    customer_id = wa_registry.get_customer_id(phone)
    if not customer_id:
        wa_registry.set_onboarding_state(phone, "awaiting_name")
        return JSONResponse({"reply": wa_registry.WELCOME_MSG})

    registered_name = wa_registry.get_registered_name(phone)
    row = _get_or_build_row(customer_id, name=registered_name)

    # ── 3. Voice note → text via Sarvam STT (before lang gates so voice works) ─
    original_body = body
    voice_transcribed = False
    if audio_b64:
        import base64 as _b64, tempfile as _tmp, os as _os2
        try:
            audio_bytes = _b64.b64decode(audio_b64)
            print(f"[webhook/baileys] voice from {phone}: {len(audio_bytes)} bytes, mime={audio_mime}")
            suffix = ".ogg" if "ogg" in (audio_mime or "") or "opus" in (audio_mime or "") else ".m4a"
            with _tmp.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name
            stt_lang = _stt_language_hint(phone, row)
            transcript = sarvam.transcribe(
                tmp_path, language_code=stt_lang, mime_hint=audio_mime,
            )
            _os2.unlink(tmp_path)
            if transcript and len(transcript.strip()) >= 2:
                body = transcript.strip()
                original_body = f"[voice note] {body}"
                voice_transcribed = True
                print(f"[webhook/baileys] voice transcript ({stt_lang}): {body[:120]}")
            else:
                print(f"[webhook/baileys] voice STT empty for {phone}")
        except Exception as _e:
            print(f"[webhook/baileys] audio decode failed: {_e}")

    if not body:
        if audio_b64:
            target = _reply_target_lang(phone, row, wa_registry.get_preferred_lang(phone))
            err = (
                "I got your voice note but couldn't make out the words. "
                "Please try speaking a bit louder, or type your message."
            )
            return JSONResponse({"reply": sarvam.translate_reply(err, target) if target != "en-IN" else err})
        return JSONResponse({"reply": "Sorry, I didn't catch that — could you type or send a voice note?"})

    # ── 2b. Language preference — ask once per session ────────────────────
    if wa_registry.is_lang_pending(phone):
        wa_registry.clear_lang_pending(phone)
        lang_from_reply = wa_registry.resolve_lang_reply(body)
        if lang_from_reply:
            wa_registry.set_preferred_lang(phone, lang_from_reply, explicit=True)
            pref_name = sarvam.LANG_NAMES.get(lang_from_reply, "your language")
            return JSONResponse({"reply": f"Great! I'll chat with you in {pref_name} from now on. How can I help? 😊",
                                 "customer_id": customer_id})

    if not _skip_lang_prompt(phone, row) and not wa_registry.has_asked_lang_this_session(phone):
        wa_registry.mark_lang_asked(phone)
        if wa_registry.get_preferred_lang(phone) == "en-IN":
            wa_registry.mark_lang_pending(phone)
            return JSONResponse({"reply": wa_registry.LANG_QUESTION_MSG, "customer_id": customer_id})

    # ── 4. Detect language + translate to English (for agent reasoning only) ─
    detected_lang, english_body = sarvam.detect_and_translate(body)
    # Never override an explicit /lang choice with speech-detected language.
    if detected_lang != "en-IN" and not wa_registry.is_lang_explicit(phone):
        if wa_registry.get_preferred_lang(phone) == "en-IN":
            wa_registry.set_preferred_lang(phone, detected_lang)

    # ── 5. Context pipeline (cache → budget → input guardrails) ──────────────
    memory    = STATE["memory"]
    seg_label = C.SEGMENTS.get(
        getattr(row, "segment", "browser"), C.SEGMENTS["browser"]
    )["label"]

    classification = nlp.classify_message(english_body, fast=True)
    signal = STATE["signal_registry"].record(customer_id, english_body, classification)

    memory.append(customer_id, "whatsapp", "customer", original_body, meta={
        "signal": classification, "phone": phone,
        "detected_lang": detected_lang,
        "english_text": english_body if detected_lang != "en-IN" else None,
        "source": "baileys_real",
    })

    first_name = _clean_display_name(getattr(row, "first_name", None) or registered_name)
    ctx_packet, in_gr = chat_memory_mgr.get_context(
        customer_id, "whatsapp", english_body, first_name=first_name,
    )
    target_lang = _reply_target_lang(phone, row, detected_lang)

    # ── 5b. Epsi Kart catalog scope (strict — no hallucinated products) ───
    scope = catalog_scope.assess(english_body)
    catalog_ctx = catalog_scope.format_catalog_block(scope.products)

    # ── 6. Multi-agent routing ─────────────────────────────────────────────
    if scope.kind == "out_of_scope":
        reply, source, reply_source = scope.message, "scope", "scope"
    elif scope.kind == "unavailable":
        reply, source, reply_source = scope.message, "scope", "scope"
    elif not in_gr.passed:
        reply, source = in_gr.message, "guardrail"
        reply_source = "guardrail"
    else:
        merged_ctx = "\n".join(filter(None, [ctx_packet.mem0_context, catalog_ctx]))
        agent_resp = orchestrator.route(
            customer_id=customer_id,
            channel="whatsapp",
            user_message=english_body,
            first_name=first_name,
            segment=getattr(row, "segment", "browser"),
            segment_label=seg_label,
            mem0_context=merged_ctx,
            raw_context=ctx_packet.recent_history,
            classification=classification,
        )
        reply  = agent_resp.reply
        source = agent_resp.agent_name
        reply_source = agent_resp.source

    # ── 7. Translate reply to customer's chosen language (never input lang) ─
    reply_to_send = sarvam.translate_reply(reply, target_lang) if target_lang != "en-IN" else reply

    memory.append(customer_id, "whatsapp", "agent", reply, meta={
        "source": source, "agent": source, "phone": phone,
        "sent_lang": target_lang, "detected_lang": detected_lang,
        "source_channel": "baileys_real",
    })

    # ── 8. Record turn: cache-invalidate + mem0 write + consolidation ────────
    if in_gr.passed and reply_source not in ("guardrail", "scope"):
        chat_memory_mgr.record_turn(customer_id, "whatsapp", english_body, reply)

    # ── 9. Voice reply (Bulbul TTS) when voice was successfully transcribed ──
    reply_audio_b64 = None
    reply_audio_mime = None
    if voice_transcribed and audio_b64 and sarvam.has_key():
        import base64 as _b64
        wav = sarvam.speak(reply_to_send, target_lang)
        if wav:
            reply_audio_b64 = _b64.b64encode(wav).decode()
            reply_audio_mime = "audio/wav"

    payload: dict = {
        "reply": reply_to_send, "customer_id": customer_id, "reply_lang": target_lang,
        "agent": source, "reply_source": reply_source,
    }
    if voice_transcribed:
        payload["voice_transcript"] = body
    if reply_audio_b64:
        payload["reply_audio_b64"] = reply_audio_b64
        payload["reply_audio_mime"] = reply_audio_mime
    return JSONResponse(payload)


# ──────────────────────── Outbound queue (proactive agent → Baileys) ──────

@app.get("/api/wa/outbound")
def wa_outbound_get():
    """Bridge polls this every 5s to pick up proactive agent messages."""
    return {"messages": list(_WA_OUTBOUND.values())}


@app.delete("/api/wa/outbound/{msg_id}")
def wa_outbound_ack(msg_id: str):
    """Bridge acks delivery; removes from queue."""
    _WA_OUTBOUND.pop(msg_id, None)
    return {"ok": True}


def queue_whatsapp_outbound(phone: str, text: str) -> str:
    """Queue a proactive message for a real phone.  Called by ExecutionAgent."""
    msg_id = str(_uuid.uuid4())
    _WA_OUTBOUND[msg_id] = {"id": msg_id, "phone": phone, "text": text}
    return msg_id


@app.get("/api/wa/status")
def wa_status():
    return {
        "sarvam_configured": sarvam.has_key(),
        "mem0_available":    mem0_store.available(),
        "llm_provider":      llm.provider_name(),
        "webhook_path":      "/webhook/baileys",
        "outbound_queued":   len(_WA_OUTBOUND),
        "demo_phone_map":    wa_registry.DEMO_PHONE_MAP,
        "tip":               "cd foresight/bridge && npm install && npm run dev",
    }


@app.get("/api/agent-status")
def agent_status():
    """Multi-agent + memory system health endpoint."""
    return {
        "multi_agent": {
            "orchestrator": "active",
            "agents":       ["shopping", "style", "order", "support", "proactive", "concierge"],
            "routing":      "confidence-based + mem0-aware pre-routing",
        },
        "memory": chat_memory_mgr.stats(),
        "mem0":   mem0_store.health(),
    }


@app.get("/api/memories/{customer_id}")
def get_memories(customer_id: str):
    """All mem0 memories for a customer (Dashboard tab)."""
    return {"memories": mem0_store.get_all(customer_id)}


@app.delete("/api/memories/{customer_id}")
def clear_memories(customer_id: str):
    """GDPR / testing: wipe mem0 memories for a customer."""
    mem0_store.delete_all(customer_id)
    return {"ok": True}


# --------------------------------------------------------------- time machine
@app.get("/api/clock")
def clock_get():
    now = CLOCK.now()
    active = O.active_occasions(now)
    return {
        "now": now.isoformat(), "frozen": CLOCK.is_frozen(),
        "active_occasions": [{"key": o.key, "label": o.label, "theme": o.theme, "kind": o.kind} for o in active],
    }


@app.post("/api/clock/set")
def clock_set(req: ClockSetRequest):
    now = CLOCK.set(req.iso)
    fired = crm.tick_fire_due_campaigns()
    return {"now": now.isoformat(), "fired_campaigns": fired}


@app.post("/api/clock/reset")
def clock_reset():
    now = CLOCK.reset_to_real()
    return {"now": now.isoformat()}


@app.get("/api/clock/quick_jumps")
def clock_quick_jumps():
    return {"targets": O.quick_jump_targets(CLOCK.now().date())}


# ------------------------------------------------------------------ occasions
@app.get("/api/occasions/active")
def occasions_active():
    active = O.active_occasions(CLOCK.now())
    return {"now": CLOCK.now().isoformat(), "active": [
        {"key": o.key, "label": o.label, "theme": o.theme, "tags": o.tags, "kind": o.kind} for o in active
    ]}


@app.get("/api/trends")
def trends():
    return {"trending": STATE["trend_analyzer"].trending()}


# -------------------------------------------------------------------- shop
@app.get("/api/shop/products")
def shop_products(category: str = "all", tag: str | None = None):
    products = catalog.by_category(category)
    if tag:
        products = [p for p in products if tag in p["tags"]]
    return {"products": products}


@app.get("/api/shop/product/{product_id}")
def shop_product(product_id: str):
    p = catalog.PRODUCTS_BY_ID.get(product_id)
    if not p:
        raise HTTPException(404, "no such product")
    similar = recommender.similar_to(product_id, top_n=5)
    return {"product": p, "similar": similar}


@app.get("/api/shop/recommended/{customer_id}")
def shop_recommended(customer_id: str):
    """Personalized picks via the embedding-based recommender: a weighted
    centroid of everything this customer has viewed/carted/wishlisted,
    ranked by cosine similarity against every product -- not tag overlap."""
    profile = STATE["shopper_registry"].get(customer_id)
    active = O.active_occasions(CLOCK.now())
    occ_tags = {t for o in active for t in o.tags}
    picks = recommender.recommend(profile.events, occasion_tags=occ_tags,
                                   exclude_ids=set(profile.cart) | profile.wishlist, top_n=8)
    return {"products": picks, "has_taste_signal": len(profile.events) > 0}


@app.get("/api/shop/home")
def shop_home():
    active = O.active_occasions(CLOCK.now())
    hero = O.headline(active)
    trending = STATE["trend_analyzer"].trending(limit=6)
    hero_products = catalog.by_tags(set(hero.tags), limit=8) if hero else catalog.PRODUCTS[:8]
    return {
        "hero": {"label": hero.label, "theme": hero.theme, "kind": hero.kind} if hero else None,
        "hero_products": hero_products,
        "trending": trending,
        "now": CLOCK.now().isoformat(),
    }


@app.get("/api/shop/state/{customer_id}")
def shop_state(customer_id: str):
    profile = STATE["shopper_registry"].get(customer_id)
    return {
        "cart": profile.cart_products(), "wishlist": profile.wishlist_products(),
        "taste_tags": profile.taste_tags(),
    }


async def _abandon_check(customer_id: str, product_id: str | None):
    await asyncio.sleep(C.ABANDON_CHECK_SECONDS)
    profile = STATE["shopper_registry"].get(customer_id)
    if not profile.cart:
        return  # they checked out or emptied the cart -- nothing to do
    occ_key, occ_theme = _active_occasion_context(product_id)
    await STATE["agent_loop"].handle_event(
        customer_id, "reached_intent_no_purchase", broadcast,
        product_id=product_id, occasion_key=occ_key, occasion_theme=occ_theme,
    )


@app.post("/api/shop/event")
async def shop_event(req: ShopEventRequest):
    profile = STATE["shopper_registry"].get(req.customer_id)
    memory = STATE["memory"]
    profile.record(req.type, req.product_id)

    if req.type == "add_to_cart":
        prev = _PENDING_ABANDON.get(req.customer_id)
        if prev and not prev.done():
            prev.cancel()
        _PENDING_ABANDON[req.customer_id] = asyncio.create_task(_abandon_check(req.customer_id, req.product_id))
        # Persist shop event into mem0 + raw history so WhatsApp/email see it
        if req.product_id:
            p = catalog.PRODUCTS_BY_ID.get(req.product_id, {})
            evt = f"Customer added '{p.get('name', req.product_id)}' (₹{p.get('price_inr','?')}) to cart"
            mem0_store.add_event(req.customer_id, "shop", evt)
            memory.append(req.customer_id, "shop", "system", evt,
                          meta={"product_id": req.product_id, "type": req.type})
    elif req.type == "wishlist_add":
        if req.product_id:
            p = catalog.PRODUCTS_BY_ID.get(req.product_id, {})
            evt = f"Customer wishlisted '{p.get('name', req.product_id)}'"
            mem0_store.add_event(req.customer_id, "shop", evt)
            memory.append(req.customer_id, "shop", "system", evt,
                          meta={"product_id": req.product_id, "type": req.type})
    elif req.type == "checkout":
        prev = _PENDING_ABANDON.pop(req.customer_id, None)
        if prev and not prev.done():
            prev.cancel()
        if req.product_id:
            p = catalog.PRODUCTS_BY_ID.get(req.product_id, {})
            evt = f"Customer purchased '{p.get('name', req.product_id)}' (₹{p.get('price_inr','?')})"
            mem0_store.add_event(req.customer_id, "shop", evt)
            memory.append(req.customer_id, "shop", "system", evt,
                          meta={"product_id": req.product_id, "type": req.type})
        await STATE["agent_loop"].handle_event(req.customer_id, "reached_purchase", broadcast)
    elif req.type == "view":
        if req.product_id:
            p = catalog.PRODUCTS_BY_ID.get(req.product_id, {})
            # Only log views for high-interest products (avoid flooding mem0)
            if p.get("popularity", 0) > 0.7:
                evt = f"Customer viewed '{p.get('name', req.product_id)}' (popular item)"
                mem0_store.add_event(req.customer_id, "shop", evt)
                memory.append(req.customer_id, "shop", "system", evt,
                              meta={"product_id": req.product_id, "type": req.type})

    return {
        "cart": profile.cart_products(), "wishlist": profile.wishlist_products(),
        "taste_tags": profile.taste_tags(),
    }


@app.post("/api/shop/force_evaluate/{customer_id}")
async def shop_force_evaluate(customer_id: str):
    """Demo safety valve: skip the abandonment wait and make the agent decide
    right now, for whatever's in the cart."""
    prev = _PENDING_ABANDON.pop(customer_id, None)
    if prev and not prev.done():
        prev.cancel()
    profile = STATE["shopper_registry"].get(customer_id)
    product_id = next(iter(profile.cart), None)
    occ_key, occ_theme = _active_occasion_context(product_id)
    await STATE["agent_loop"].handle_event(
        customer_id, "reached_intent_no_purchase", broadcast,
        product_id=product_id, occasion_key=occ_key, occasion_theme=occ_theme,
    )
    return {"status": "evaluated"}


# --------------------------------------------------------------------- crm
@app.get("/api/crm/campaigns")
def crm_campaigns():
    return {"campaigns": crm.draft_campaigns(STATE["trend_analyzer"])}


@app.post("/api/crm/campaigns/{occasion_key}/schedule")
def crm_schedule(occasion_key: str, req: ScheduleRequest):
    try:
        return crm.schedule(occasion_key, req.scheduled_for)
    except ValueError as e:
        raise HTTPException(404, str(e))


# ----------------------------------------------------------------- websocket
@app.websocket("/ws/feed")
async def ws_feed(websocket: WebSocket):
    await websocket.accept()
    _SOCKETS.add(websocket)
    try:
        backlog = STATE["ledger"].recent(30)
        await websocket.send_json({"type": "backlog", "entries": backlog, "calibration": STATE["ledger"].calibration()})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _SOCKETS.discard(websocket)
