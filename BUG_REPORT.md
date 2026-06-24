# Foresight / Continuum — End-to-End Verification Report

**Date:** 2026-06-23  
**Scope:** Full deep-dive: backend modules, Sarvam STT/translate/TTS, mem0, all 6 agents + orchestrator, dummy WhatsApp skin, Baileys bridge, causal model, Thompson Bandit, proactive pipeline, all frontend tabs.

---

## ✅ What's Working Correctly

| Component | Status | Notes |
|-----------|--------|-------|
| `multi_agent.py` — all 6 agents + orchestrator | ✅ | Confidence routing, mem0 pre-routing boost, MIN_CONFIDENCE=0.35 fallback to concierge, single-level handoff, all correct |
| `mem0_memory.py` — cross-channel semantic memory | ✅ | Cloud v2 API with `filters={"user_id": cid}`, local Chroma fallback, no-op fallback chain all correct |
| `chat_memory.py` — SearchCache, ContextBudget, PIIScrubber, GuardrailLayer, SessionManager, MemoryConsolidator | ✅ | All 7 subsystems verified; `record_turn` correctly calls `mem0_store.add_turn` with PII-scrubbed content |
| `agent.py` — Strategist → Guardrail → Execution → Critic loop | ✅ | Bandit-weighted scoring, brand-safety check, lazy `from main import queue_whatsapp_outbound` avoids circular import, Critic correctly nudges correction factors and bandit posteriors |
| `bandit.py` — Thompson sampling over Beta posteriors | ✅ | Per-(segment, intervention) arm, `alpha=2, beta=2` Bayesian prior, `update()` correctly increments alpha/beta |
| `causal.py` — S-learner LightGBM CATE | ✅ | S-learner with treatment one-hot features, per-intervention correction factor, Critic-driven `apply_correction()` with EWMA, `validate()` cross-validates on held-out test split |
| `sarvam.py` — `detect_and_translate()` and `translate_reply()` | ✅ | Mayura v1 with `source_language_code: "auto"`, returns `(detected_lang, english_text)`, graceful fallback on failure |
| `datagen.py` — DEMO_PERSONAS + DEMO_CHAT_SEEDS + DEMO_SHOP_SEEDS | ✅ | 10 demo personas across 4 segments; all 10 with pre-seeded chat histories and shop states |
| `wa_registry.py` — SQLite + in-memory phone↔customer_id mapping | ✅ | `normalise()` strips `whatsapp:` prefix and `+`; demo phone map pre-populated in both SQLite and in-memory fallback |
| `bridge/index.ts` — Baileys bridge | ✅ | Audio download → base64 → Python; outbound queue polling every 5s; `DELETE /api/wa/outbound/{id}` ACK; reconnect on disconnect; group message filter |
| `api.ts` — all frontend API calls | ✅ | All endpoints mapped correctly; `sendChat` passes `audio_base64` and `audio_mime` with correct defaults |
| `WhatsAppSkin.tsx` — dummy WA UI | ✅ | Voice recording (MediaRecorder API → base64), language picker, synthetic LANG_PROMPT_MSG on session start, `detected_lang` auto-update |
| `/api/chat` response shape | ✅ | Returns `detected_lang`, `reply_lang`, `signal`, `history` — all consumed correctly by WhatsAppSkin |
| Proactive pipeline — outbound queue | ✅ | `_WA_OUTBOUND` dict in main.py; `queue_whatsapp_outbound()` enqueues; bridge polls `/api/wa/outbound`, sends, then DELETE-ACKs |
| mem0 writes on all channels | ✅ | shop events → `add_event`; chat turns → `add_turn` via `chat_memory_mgr.record_turn`; support cases → `add_turn`; proactive messages → `add_event` |

---

## 🐛 Bugs Found and Fixed

### Bug #1 — CRITICAL: Voice transcription silently fails (dummy WA + Baileys)

**Files:** `sarvam.py` (fixed), `main.py` lines 452 and 604 (call sites unchanged — fix in callee)

**Root cause:**  
`sarvam.transcribe()` was designed for Twilio URLs — it did `requests.get(audio_url, auth=twilio_auth)` to download audio. But both callers (`/api/chat` and `/webhook/baileys`) already write the decoded audio to a local temp file and then pass that file PATH to `transcribe()`. `requests.get("/tmp/tmpXXXX.ogg")` throws `MissingSchema: Invalid URL` — caught silently, returns `None`.

**Effect:**  
Every voice note sent via the dummy WhatsApp skin or real Baileys bridge silently falls back to `"[voice note]"` as the message text. Sarvam STT is never actually called despite the API key being set.

**Fix applied:**  
`transcribe()` now checks `os.path.exists(audio_url)` first. If it's a local path, it reads the file directly (no HTTP download) and posts the bytes to Sarvam STT. If it's a remote URL, the original Twilio download logic runs unchanged. Both code paths share the same STT POST logic.

---

### Bug #2 — CRITICAL: Language preference question never sent on Baileys

**File:** `main.py` lines 589-592 (fixed)

**Root cause:**  
```python
existing_pref = wa_registry.get_preferred_lang(phone)
if not existing_pref:   # ← BUG: always False
    return JSONResponse({"reply": wa_registry.LANG_QUESTION_MSG, ...})
```
`get_preferred_lang()` returns `"en-IN"` as the hardcoded SQLite default — it NEVER returns an empty string or None. So `not "en-IN"` is always `False` and `LANG_QUESTION_MSG` is never sent to ANY new customer on real WhatsApp.

**Effect:**  
New customers texting via real Baileys get no language onboarding. Bot immediately jumps to AI response in English regardless of customer language.

**Fix applied:**  
Changed condition to `if existing_pref == "en-IN":` — since `"en-IN"` is the default (not an explicit choice), we send the language question. Once the customer explicitly picks a non-English language, `get_preferred_lang()` returns that code (e.g., `"ta-IN"`) and the check correctly skips the question in future sessions.

---

### Bug #3 — HIGH: Language selection reply never processed on Baileys

**Files:** `wa_registry.py` (added `_session_lang_pending` set), `main.py` (fixed webhook flow)

**Root cause:**  
Two-message sequence was broken:

1. Message 1 ("Hello") → `has_asked_lang_this_session` = False → `mark_lang_asked(phone)` called → LANG_QUESTION_MSG sent (after Bug #2 fix)
2. Message 2 ("3" for Tamil) → `has_asked_lang_this_session` = **True** → entire language block **skipped** → "3" sent to orchestrator as a chat message → Tamil preference never set

The flag `_session_lang_asked` collapsed "we processed the first message" and "we already handled language" into one bit, with no way to track "we are waiting for the customer's language reply."

**Effect:**  
Customer correctly receives the "which language?" prompt, replies "3" for Tamil, but the bot processes "3" as a chat message and replies in English. Language preference is never persisted.

**Fix applied:**  
Added `_session_lang_pending: set[str]` to `wa_registry.py` with three new functions:
- `is_lang_pending(phone)` — True when we've sent LANG_QUESTION_MSG and await reply
- `mark_lang_pending(phone)` — called alongside sending LANG_QUESTION_MSG  
- `clear_lang_pending(phone)` — called when processing the reply (or when message falls through)

In the webhook, the handler now checks `is_lang_pending` FIRST (before `has_asked_lang_this_session`). If pending, it clears the flag, checks `resolve_lang_reply()`, sets the preference, and returns an ack. If the customer typed something other than a number (e.g., they just started chatting in Tamil), `clear_lang_pending` still clears the flag and falls through to `detect_and_translate()` which auto-detects and persists the language.

---

## Verification Matrix — All Paths

### Voice Input Path (Dummy WA Skin)
```
User records voice note
  → MediaRecorder → Blob → Uint8Array → btoa() → base64
  → sendChat(customerId, "whatsapp", "[voice note]", localLang, base64, mime)
  → POST /api/chat { audio_base64, audio_mime }
  → backend: b64decode → write /tmp/tmp.ogg
  → sarvam.transcribe("/tmp/tmp.ogg")   ← [BUG #1 FIXED]
     → os.path.exists("/tmp/tmp.ogg") = True
     → read bytes directly
     → POST https://api.sarvam.ai/speech-to-text (Saarika v2)
     → returns transcript
  → raw_message = transcript
  → sarvam.detect_and_translate(transcript) → (detected_lang, english_msg)
  → orchestrator.route(..., user_message=english_msg)
  → sarvam.translate_reply(reply_en, target_lang)
  → response includes detected_lang, translated reply ✓
```

### Voice Input Path (Real Baileys)
```
Customer sends voice note on WhatsApp
  → Baileys downloadMediaMessage() → Buffer → base64
  → POST /webhook/baileys { from, body="", audio_b64, audio_mime }
  → backend: b64decode → write /tmp/tmp.ogg
  → sarvam.transcribe("/tmp/tmp.ogg")   ← [BUG #1 FIXED]
     → same local-file path as above ✓
  → body = transcript
  → sarvam.detect_and_translate(body) → (detected_lang, english_body)
  → orchestrator → translate_reply → reply_to_send
  → JSONResponse({"reply": reply_to_send}) → bridge sends to customer ✓
```

### Language Onboarding Path (Baileys)
```
Session 1, Message 1:
  has_asked_lang_this_session = False
  is_lang_pending = False
  → mark_lang_asked(phone)
  → get_preferred_lang(phone) = "en-IN" (default)
  → "en-IN" == "en-IN" → mark_lang_pending(phone)   ← [BUG #2 FIXED]
  → return LANG_QUESTION_MSG ✓

Session 1, Message 2 ("3" for Tamil):
  is_lang_pending = True   ← [BUG #3 FIXED]
  → clear_lang_pending(phone)
  → resolve_lang_reply("3") = "ta-IN"
  → set_preferred_lang(phone, "ta-IN") → stored in SQLite
  → return "Great! I'll chat with you in Tamil from now on." ✓

Session 1, Message 3+ (actual chat):
  is_lang_pending = False
  has_asked_lang_this_session = True → skip block
  → detect_and_translate(body) → auto-detects "ta-IN"
  → orchestrator → reply_en
  → translate_reply(reply_en, "ta-IN") ← Sarvam Mayura translates to Tamil ✓

Session 2 (new process restart):
  has_asked_lang_this_session = False (in-memory, resets on restart)
  is_lang_pending = False
  get_preferred_lang(phone) = "ta-IN"  ← from SQLite
  "ta-IN" != "en-IN" → don't ask again ✓
```

### Cross-Channel Memory Path
```
Customer chats via Shop tab:
  → mem0_store.add_turn(cid, "shop", user_msg, agent_reply)
  → mem0 cloud: "Customer interested in Diwali kurtas"

Customer messages via WhatsApp:
  → chat_memory_mgr.get_context(cid, "whatsapp", query)
     → mem0_store.search(cid, query, filters={"user_id": cid})
     → returns "• [shop] Customer interested in Diwali kurtas"
  → orchestrator.route(..., mem0_context=<above>)
  → concierge can say "I see you were looking at Diwali kurtas!" ✓

Customer opens support ticket:
  → mem0_store.search(cid, subject, top_k=4) for draft context ✓
  → reply blended with cross-channel mem0 memories ✓
```

### Proactive Pipeline Path
```
Shop event: customer adds item to cart
  → POST /api/shop/event → agent_loop.handle_event()
  → StrategistAgent.decide() → bandit.sample() + causal predict_for_customer()
  → if expected_roi > threshold:
      ExecutionAgent.draft() → llm.draft_intervention_message()
      GuardrailAgent.brand_safety()
      ExecutionAgent.send()
        → memory.append(cid, channel, "agent", text)
        → wa_registry.get_phone_for_customer(cid)
          → if phone exists: queue_whatsapp_outbound(phone, text)
             → _WA_OUTBOUND[uuid] = {id, phone, text}
        → mem0_store.add_event(cid, channel, f"Agent sent: {text[:120]}")
  → Baileys bridge polls GET /api/wa/outbound every 5s
  → sends text to customer's real WhatsApp
  → DELETE /api/wa/outbound/{id} ACK ✓
  → CriticAgent.resolve() after 3.5s:
      → actual_rel_lift from ground-truth p1-p0
      → ledger.resolve() → proof entry
      → engine.apply_correction() EWMA nudge
      → bandit.update() Beta posterior update ✓
```

### Multi-Agent Routing Path
```
User: "I want a silk saree for my mom's birthday"
  → orchestrator._mem0_boost() — searches mem0 for relevant memories
  → All agents score:
      ShoppingAgent.confidence() → high (silk, saree, shopping intent) ✓
      StyleAgent.confidence() → medium (styling for occasion) ✓
      OrderAgent.confidence() → low ✓
      SupportAgent.confidence() → low ✓
      ConciergeAgent.confidence() → always ~0.4 ✓
      ProactiveAgent.confidence() → always 0.0 ✓
  → Best = ShoppingAgent (confidence > MIN_CONFIDENCE=0.35)
  → ShoppingAgent.respond() → may handoff to StyleAgent
  → Output guardrail check (brand safety + off-topic) ✓
```

---

## Files Changed

| File | Change |
|------|--------|
| `continuum/backend/sarvam.py` | `transcribe()` — detect local file path, read directly instead of `requests.get()` |
| `continuum/backend/wa_registry.py` | Added `_session_lang_pending` set + `is_lang_pending()`, `mark_lang_pending()`, `clear_lang_pending()` |
| `continuum/backend/main.py` | `/webhook/baileys`: (1) check `is_lang_pending` first to handle lang reply; (2) changed `if not existing_pref` → `if existing_pref == "en-IN"` + `mark_lang_pending()` |

---

## No Issues Found In

- `chat_memory.py` — all 7 subsystems (SearchCache, ContextBudget, PIIScrubber, GuardrailLayer, SessionManager, MemoryConsolidator, `get_context`) ✓
- `multi_agent.py` — 6 agents, orchestrator, confidence routing, mem0 pre-routing boost ✓
- `mem0_memory.py` — cloud/local/no-op fallback, `search()` with `filters`, `add_turn/add_event` ✓
- `agent.py` — AgentLoop, all 4 sub-agents, bandit sampling, Critic loop ✓
- `bandit.py` — Thompson sampling, Beta posteriors, update logic ✓
- `causal.py` — S-learner, treatment one-hot encoding, correction factors ✓
- `datagen.py` — customer generation, DEMO_PERSONAS, DEMO_CHAT_SEEDS, DEMO_SHOP_SEEDS ✓
- `wa_registry.py` — phone normalisation, SQLite + in-memory fallback, DEMO_PHONE_MAP ✓
- `bridge/index.ts` — audio download, text extraction, outbound queue polling, reconnect ✓
- `api.ts` — all frontend API calls ✓
- `WhatsAppSkin.tsx` — voice recording, language picker, dummy WA UI ✓
- `sarvam.detect_and_translate()` and `translate_reply()` — correct Mayura v1 calls ✓
- `/api/chat` — voice decode, detect_lang, orchestrator, translate reply, response shape ✓
- `/webhook/baileys` — onboarding, voice decode, orchestrator, translate reply ✓
- Outbound queue endpoints (`GET /api/wa/outbound`, `DELETE /api/wa/outbound/{id}`) ✓
