# ◎ Continuum — an agent that anticipates, activates, and proves itself

**Epsilon TeXpedition · Finals · Theme 2** — *How can we use AI to deliver seamless
customer experiences across channels while defining clear measures of success?*

> **New to this project? Start here.** This is the finals submission for Epsilon
> TeXpedition, evolved from a teammate's original hackathon entry called
> **Foresight**. If you're opening this for the first time, read "Where this
> came from" and "Quick start" below, then poke around the five tabs before
> diving into the architecture section — it'll make a lot more sense once
> you've seen it run.

## Table of contents

1. [Where this came from](#where-this-came-from)
2. [Quick start](#quick-start)
3. [Credentials you need](#credentials-you-need)
4. [The five tabs](#the-five-tabs-one-app-chrome-style-top-tabs)
5. [What's actually running underneath](#whats-actually-running-underneath)
6. [Architecture](#architecture)
7. [How this was built, wave by wave](#how-this-was-built-wave-by-wave)
8. [Demo script](#demo-script-3-minutes-core--extra-beats)
9. [Troubleshooting](#troubleshooting)
10. [Honest scope notes for judges](#honest-scope-notes-for-judges)

---

## Where this came from

Continuum is the evolved build of the team's submitted prototype, **Foresight**
(`github.com/codewithcid/foresight`). Foresight was a dashboard: a marketer read a
funnel chart and a predicted-vs-actual validation panel, then decided what to do.
The causal engine underneath it was genuinely good ML. The product around it
wasn't AI in any active sense — it was a human reading a chart.

This build turns that into one product with five faces, all driven by the same
multi-agent backend: a real Indian fashion storefront (**Mēla**) that a shopper
actually browses, a WhatsApp-look-alike inbox backed by a genuinely persistent
agent (not a script), a Gmail-look-alike support inbox where a human and an AI
draft replies together, an Epsilon-side dashboard with live decisions,
occasion/trend intelligence and auto-drafted CRM campaigns, and an Agent Ops tab
where you can ask a real AI Supervisor business questions and watch it reason.
A **Time Machine** lets you drag the calendar to Diwali, IPL season, or any other
Indian festival/sport/season and watch the whole system's behaviour change live —
that's the actual proof the occasion-awareness is real, not a hardcoded demo path.

The throughline across every addition has been: **keep what was genuinely good
ML (the causal model), and replace the passive "human reads a chart" surface
around it with agents that sense, decide, act, and prove themselves** — which is
also, not coincidentally, how Epsilon's own platform describes itself
("anticipate, activate, prove").

## Quick start

```bash
cd continuum
make setup
make backend     # terminal 1 -> http://127.0.0.1:8011
make frontend    # terminal 2 -> http://localhost:5173
```

Then open **http://localhost:5173**. You'll land on the Shop tab; use the
persona dropdown (top right) to switch between the three demo customers, and
the sun/moon icon next to it to toggle dark/light theme.

See **[Credentials you need](#credentials-you-need)** below before running —
two free API keys make the LLM-driven parts and the product photos work; the
app runs without them too (graceful template/illustration fallbacks
everywhere), it's just less impressive.

## Credentials you need

Everything lives in `backend/.env` (already git-ignored). Three things, in
order of how much they matter:

**1. Groq API key (`GROQ_API_KEY`) — powers every piece of generated text.**
Free, instant signup at [console.groq.com](https://console.groq.com/keys) →
create an API key → paste it into `.env`. Without it, every drafted message,
concierge reply, campaign, and explanation falls back to a deterministic
template — functional but far less impressive. The default model is
`llama-3.1-8b-instant` (14,400 requests/day free tier); `llama-3.3-70b-versatile`
writes noticeably better copy but caps out at 1,000 requests/day and **will**
return 429 errors during a live demo session if you leave the simulator running
— if you see `[llm] Groq call failed, using fallback: 429...` in the backend
log, that's why. Switch `GROQ_MODEL` in `.env` if you want to trade quality for
quota.

**2. Pexels API key (`PEXELS_API_KEY`) — powers real product photography.**
Free, instant signup at [pexels.com/api](https://www.pexels.com/api/) → "Get
Started" → key is shown immediately, no approval wait. Without it, every
product in the Shop tab uses an illustrated placeholder (gradient + emoji) —
intentionally designed to look clean on its own, not a broken state. With it,
all ~62 products get a real, relevant, licensed photo at startup (takes ~15-20
extra seconds on boot — it's doing dozens of one-time lookups).

**3. (Optional) Connecting Continuum to Claude Desktop / Cowork via MCP.**
`backend/mcp_server.py` exposes the same 12 agent tools (causal prediction,
trend forecasting, campaign drafting, explainability, the AI stylist, the
bandit, support cases) over the Model Context Protocol, so Claude itself (or
any MCP client) can call into the live model. To wire it up:

1. Make sure `backend/requirements.txt` is installed in whatever Python
   `mcp_server.py` will run under (`pip install -r backend/requirements.txt`).
2. Open `~/Library/Application Support/Claude/claude_desktop_config.json`
   (macOS) and add, as a sibling of any existing top-level keys:
   ```json
   "mcpServers": {
     "continuum": {
       "command": "python3",
       "args": ["/absolute/path/to/continuum/backend/mcp_server.py"]
     }
   }
   ```
3. Fully quit Claude (Cmd+Q, not just close the window) and reopen it.
4. Start a **new** conversation and ask what MCP tools are available —
   `predict_uplift`, `forecast_trend`, etc. should show up.

If this fails with `TypeError: issubclass() arg 1 must be a class` — that's a
known incompatibility between older `mcp` SDK versions and `from __future__
import annotations` (which makes every type hint a lazy string instead of a
real class, and older versions of the SDK's tool-introspection code can't
handle that). It's already fixed in `backend/tools.py` (that import was
removed from that one file specifically); if you see this error, you're
probably running an `mcp` package version below ~1.13 — either upgrade it or
confirm `tools.py` doesn't have that import line.

## The five tabs (one app, Chrome-style top tabs)

**🛍️ Mēla — Shop.** A real storefront, built to look like Flipkart: ~62 Indian
clothing products (men/women/kids/unisex) tagged by festival, sport, season,
and style, with star ratings, strikethrough MRP/discount badges, and (with a
Pexels key) real photography. Browsing, adding to cart, wishlisting, and
checking out all emit live events into the agent backend — there's no marketer
in the loop reading a chart. The homepage hero and "trending now" rail read the
(virtual) calendar directly, so what's merchandised changes with the date. An
AI Stylist composes a full look (not a single item) and a recommender surfaces
"Recommended for you" by embedding similarity, not tag matching.

**💬 WhatsApp — Style Assistant.** A visual WhatsApp clone (real chat wallpaper
texture, light/dark palettes matching WhatsApp's actual two themes, read
ticks) wired to a genuinely persistent Concierge agent — not a scripted
chatbot. What's "skin" is only the chrome (no real WhatsApp Business API
behind it); what's real is everything else: the agent can message *first*
(after you abandon a cart and wait), it remembers what happened on other
channels even though this thread only shows its own messages, and an
intent/sentiment classifier on every message you send can make it stop
messaging you entirely if you say so.

**📧 Mail — Support.** A support-rep-facing inbox built to look like Gmail —
six seeded grievance/refund/policy-question cases across the demo personas,
each with an editable AI-drafted reply grounded in a matched company policy
(returns, exchange, damaged item, shipping delay, COD refund, cancellation),
plus a floating Support Copilot the rep can ask about a customer's history
without leaving the page. Sending a reply writes into the same cross-channel
memory Shop and WhatsApp use. Deliberately **assisted, not autonomous** — a
human reviews and sends every reply, unlike WhatsApp's full autonomy.

**◎ Epsilon Continuum — Dashboard.** Four inner views, all under a Time
Machine control that drives them: a **Live Agent Feed** with glossy KPI cards
(spend, projected revenue, calibration error with a live sparkline), a donut
chart of acted-vs-held decisions, and a feed of every autonomous decision with
click-to-expand explainable-AI breakdowns; an **Occasion & Trend Radar**
showing what's active on the calendar and which tags are trending/forecasted
to rise; **CRM Campaigns** auto-drafted (Groq-written copy, audience-size
estimate, one click to schedule) for whatever festival/sport/season is live
right now; and **Bandit & Trust** showing the contextual bandit's learned
reliability per (segment, intervention) arm as horizontal bars.

**🧩 Agent Ops.** A business-user-facing chat in front of a real Groq
tool-calling Supervisor agent — ask it something like "what should our Diwali
strategy be for bargain hunters" and watch it call multiple of Continuum's own
tools to ground its answer, with the full reasoning trace visible (which tool,
what arguments, what it got back). The exact same tool registry is also
reachable externally via the standalone MCP server (see Credentials above).

All five tabs, plus the global chrome, support a **dark/light theme toggle**
(sun/moon icon, top right) — Shop and Mail default to looking like their real
counterparts (light), WhatsApp supports both of its real palettes, and the
Dashboard/Agent Ops have a matching light treatment alongside the original
dark "Continuum" look. There are no emoji left in interface chrome (buttons,
status indicators, nav) — only in deliberate product illustration art, which
is a different concern. A small hand-drawn icon set (`frontend/src/components/
Icons.tsx`) covers everything; two more components (`BrandMarks.tsx`)
hand-draw recognizable-but-original Gmail/WhatsApp-style marks rather than
using either company's actual trademarked logo files.

## What's actually running underneath

**The Strategist** queries the causal brain (LightGBM S-learner estimating
individual treatment effect, same family of model as Foresight) for the
predicted lift of every candidate action for *this specific customer*, aware of
whatever occasion is active, which product triggered the decision, a
contextual bandit's learned reliability per arm, and whether the customer has
signaled (via chat) that marketing should stop.

**The Guardrail agent** enforces a frequency cap, a daily budget cap, and a
brand-safety filter on the drafted copy before anything goes out.

**The Execution agent** drafts the outbound message with Groq and writes it
into that customer's memory thread — and, for the demo personas, relays it
into the visible WhatsApp inbox.

**The Critic** waits for the outcome, compares the model's prediction to the
ground-truth effect for that exact customer, logs the error, nudges a live
correction factor on the causal engine, *and* updates the contextual bandit's
posterior for that (segment, intervention) arm.

**The context layer** is a centralized per-customer profile: a
`ShopperProfile` tracking cart/wishlist/views into taste tags, a `TrendAnalyzer`
aggregating tag engagement across every customer (boosted by whatever occasion
is active), and an LLM-backed context summarizer that compacts a customer's
raw behavior + cross-channel conversation into a short profile other agents
consume instead of replaying logs.

**The occasion engine** maps the calendar to Indian festivals (Diwali, Holi,
Eid, Raksha Bandhan, Navratri, Durga Puja, Ganesh Chaturthi), national days
(Republic Day, Independence Day), sports seasons (IPL, football/ISL), and
weather/wedding seasons — each with tags and a merchandising theme, resolved
against the **Time Machine**'s virtual clock instead of the real system clock.

**The Supervisor** is a separate agent (used by both the Agent Ops tab and the
Mail tab's Support Copilot): given a free-form question, it runs a real
Groq tool-calling loop over `backend/tools.py`'s 12 tools, deciding for itself
which to call and in what order, rather than following a hardcoded if/elif
router.

For a complete one-page index of every AI/ML technique used and exactly where
it lives, see **`AI_ML_REFERENCE.md`** in this same folder.

## Architecture

```
Time Machine (virtual clock) ──► Occasion engine ──► Trend analyzer ──► CRM campaign drafts
        │                              │                    ▲
        ▼                              ▼                    │ (audience sizing)
  Mela storefront ──events──► Strategist ──► Guardrail ──► Execution ──► Memory (cross-channel)
   (real browsing/cart)      (causal model        (caps,        (Groq           │
        │                     + bandit +            budget,      draft+send)     ▼
        ▼                      conversation         brand-safety)         WhatsApp / Mail inboxes
   Shopper profile              signal)
        │                                                            Support Copilot / Agent Ops
        ▼                                                                      │
     Critic ──► Proof ledger (predicted vs actual, live, explainable) ──► reuses the SAME
        │            │                                                   tool registry (tools.py),
        ▼            ▼                                                   also exposed via MCP
  correction factor  bandit posterior update
```

| Layer | File |
|---|---|
| Synthetic population + live event timeline | `backend/datagen.py` |
| Causal brain (S-learner CATE model) | `backend/causal.py` |
| Strategist / Guardrail / Execution / Critic | `backend/agent.py` |
| Proof ledger | `backend/ledger.py` |
| Cross-channel memory | `backend/memory.py` |
| Groq LLM layer (draft, concierge, summarize, campaign copy, explain) | `backend/llm.py` |
| Time Machine (virtual clock) | `backend/clock.py` |
| Occasion/festival/season calendar | `backend/occasions.py` |
| Clothing catalog (~62 SKUs) | `backend/catalog.py` |
| Real product photography (Pexels, color/diversity-aware) | `backend/images.py` |
| Shopper profiles, trend analyzer, context summarizer | `backend/context.py` |
| CRM campaign drafting + scheduling | `backend/crm.py` |
| Live replay scheduler (ambient synthetic activity) | `backend/simulator.py` |
| Intent/sentiment classifier | `backend/nlp.py` |
| Per-customer conversation signal + suppression check | `backend/signals.py` |
| Contextual (Thompson sampling) bandit | `backend/bandit.py` |
| Embedding-based product recommender | `backend/recommender.py` |
| Trend forecasting (linear-trend over synthetic history) | `backend/forecast.py` |
| AI Stylist (outfit composition) | `backend/stylist.py` |
| Shared explainability logic | `backend/explainer.py` |
| Canonical agent-tool registry | `backend/tools.py` |
| Supervisor agent (Groq tool-calling loop) | `backend/supervisor.py` |
| Standalone MCP server | `backend/mcp_server.py` |
| Policy knowledge base | `backend/policies.py` |
| Support case store + AI-assisted drafting | `backend/support.py` |
| API + websocket feed | `backend/main.py` |
| Theme system (dark/light, persisted) | `frontend/src/ThemeContext.tsx` |
| Hand-drawn icon set (replaces all UI-chrome emoji) | `frontend/src/components/Icons.tsx` |
| Original Gmail/WhatsApp-evoking marks | `frontend/src/components/BrandMarks.tsx` |
| Hand-rolled SVG charts (sparkline, donut, bar) | `frontend/src/components/Charts.tsx` |
| Deterministic rating/MRP/discount display helpers | `frontend/src/productDisplay.ts` |
| Storefront / WhatsApp / Mail / Dashboard / Agent Ops UI | `frontend/src/components/*.tsx` |

## How this was built, wave by wave

The project went through five build passes, each one responding to specific
feedback rather than just adding more surface. Useful if you want to
understand *why* something is shaped the way it is, or if you're picking this
up to extend it further.

**Wave 1 — close the loop.** Took Foresight's causal engine and wrapped it in
an actual agent loop (Strategist → Guardrail → Execution → Critic) instead of
a dashboard a human reads. Added the storefront, the WhatsApp-skin Concierge,
the Time Machine, the occasion calendar, and the CRM drafter.

**Wave 2 — from "integrating known techniques" to actual new intelligence.**
The first build closed the loop but left some things thin: a trend "analyzer"
that was really a snapshot counter, a taste profile that was tag-overlap
counting, a self-correction mechanism that was one global multiplier, and a
structural gap where WhatsApp conversation and the marketing Strategist didn't
know about each other. This wave added the sentiment/intent feedback loop
(`nlp.py`/`signals.py` — say "stop messaging me" and the Strategist actually
listens), a real contextual bandit (`bandit.py`, Thompson sampling, replacing
the flat correction factor), an embedding-based recommender (`recommender.py`,
real cosine-similarity vectors instead of tag matching), trend forecasting
(`forecast.py`, a linear fit projecting 7 days out instead of a current-moment
score), an AI Stylist (`stylist.py`, composes a full look, not one item), and
a 4th tab — Agent Ops, backed by a Supervisor agent and a shared tool registry
also exposed as a standalone MCP server.

**Wave 3 — Mail, deliberately not autonomous.** WhatsApp acts on its own; Mail
doesn't, on purpose — grievances and refunds need a human decision, marketing
outreach doesn't. Added a policy knowledge base (`policies.py`) and a support
case store (`support.py`) with AI-assisted, policy-grounded reply drafting (it
asks a clarifying question rather than inventing a refund window when no
policy matches), a 5th tab for the support inbox, and a floating Support
Copilot that reuses the Agent Ops Supervisor with the current case/customer
auto-injected as context.

**Wave 4 — real photography, done carefully.** Real product images come from
Pexels (free, licensed for this use) — explicitly **not** scraped from
Myntra/Flipkart/Amazon, which would mean copying a retailer's own copyrighted
photography. First pass used generic category queries and had two real bugs
worth knowing about: products sharing a query (e.g. five different cricket
jerseys) were all caching to the *same single photo*, and color-named products
("Charcoal Blazer") weren't actually checked against the photo's real color.
Fixed both: `images.py` now uses a hand-curated query phrase per garment noun
(not a generic formula), ranks multiple candidates by how close their actual
average color is to the color named in the product, and round-robins across
candidates so same-query siblings get genuinely different photos — verified
directly (all 9 jersey-tagged products resolve to 9 distinct photos). Also
added hand-drawn Gmail/WhatsApp-style marks (`BrandMarks.tsx`) and a more
accurate WhatsApp wallpaper texture, both original art rather than copied
trademarked assets.

**Wave 5 — theme system, formal redesign, real infographics.** Found and fixed
two real bugs while doing this: the Dashboard's "Spend so far" and
"Self-Correction" panels were going blank under load because a websocket
event handler was *replacing* the full calibration state with a partial shape
instead of merging it — a race condition, not missing data (fixed in
`MissionControl.tsx`). Then: built a full dark/light theme system
(`ThemeContext.tsx`, Tailwind class-based dark mode, a toggle in the global
header, persisted to `localStorage`), a from-scratch line-icon set
(`Icons.tsx`, ~40 icons) replacing roughly 70 emoji instances across the UI
chrome (product-illustration emoji art was deliberately left alone — different
concern), and hand-rolled SVG infographics (`Charts.tsx` — sparkline, donut,
horizontal bar) replacing flat number rows on the Dashboard with an actual
visual read of acted/held split, calibration trend, and bandit reliability.
Every tab now respects the theme toggle, including giving Shop and Mail (which
were light-only) and WhatsApp/Dashboard/Agent Ops (which were dark-only) their
missing half.

## Demo script (3 minutes core + extra beats)

1. **Shop (40s).** Open Mēla. Point out the homepage hero reading the current
   occasion live. Add something to the active demo persona's cart. Don't check
   out.
2. **Cut to Dashboard → Live Agent Feed (30s).** Within ~10 seconds, the
   Strategist evaluates this exact customer, the Guardrail checks pass, and an
   action appears — predicted lift, the Groq-drafted message, referencing the
   actual product. Click "explain" on the entry: structured factors + a
   plain-English rationale, not just a number. Point at the KPI cards and the
   acted/held donut — this is a live system, not a static report.
3. **Cut to WhatsApp (20s).** The agent's message is already sitting in the
   inbox — it messaged first, unprompted. Reply with something unrelated to
   the cart; the response stays grounded in real context, not a script.
4. **Time Machine (40s).** Go to Dashboard → drag the date to Diwali (or click
   the quick-jump chip). Switch back to Shop: the hero banner and trending rail
   changed. Switch to CRM Campaigns: a Diwali campaign now exists with its own
   Groq-written copy and an audience estimate, with a Schedule button.
5. **Close (30s).** "Same causal engine the original prototype proved was
   accurate. The evolution is that nothing here waits for a human to read a
   chart — it senses, decides, acts, proves itself, and now reasons about *when*
   it is, across a real storefront and a real conversational surface."

**Extra beats, if there's time:**

6. **The feedback loop.** In WhatsApp, type "stop messaging me" for a persona
   who has something in their cart. Go to Shop, add another item to that same
   persona's cart, and force-evaluate from the Dashboard — the entry is held
   with the reason "customer opted out via chat," not silently sent anyway.
7. **The AI Stylist.** On the Shop home tab, point at the composed look and the
   Groq rationale underneath it — note it changes per persona and per occasion.
8. **Agent Ops.** Ask "What should our Diwali strategy be for bargain hunters?"
   and expand the reasoning trace — multiple real tool calls, not a scripted
   answer. Mention the same tools are reachable by Claude Desktop or any MCP
   client.
9. **Mail.** Open a refund case, point out the matched policy panel, generate
   an AI draft, and note it can reference the customer's *other* open case
   (e.g. a shipping complaint) purely from shared memory, unprompted.
10. **The theme toggle.** Flip dark/light with the sun/moon icon — every tab,
    including the Flipkart-style Shop and Gmail-style Mail, responds.

## Troubleshooting

**`[llm] Groq call failed, using fallback: 429 Client Error`** — you've hit
Groq's free-tier rate limit (the simulator generates a lot of background
traffic). The demo keeps working via template fallback. Switch `GROQ_MODEL` in
`.env` to `llama-3.1-8b-instant` if you're on the 70B model, or just expect
some copy to be template text during a long session.

**MCP server fails with `TypeError: issubclass() arg 1 must be a class`** — see
[Credentials you need](#credentials-you-need) above; it's a known
incompatibility with `from __future__ import annotations` and older `mcp` SDK
versions, already worked around in `tools.py`.

**Computer-use / screen-control tools can't find Finder, TextEdit, or Claude
itself** — if you're using an AI assistant to edit `claude_desktop_config.json`
for you, its "computer use" feature may be sandboxed to a separate virtual
display rather than your real desktop. Editing the config file by hand is more
reliable than relying on automated screen control for this specific step.

**Dashboard's Spend/Self-Correction panels look empty** — this was a real bug
(see Wave 5 above), fixed in `MissionControl.tsx`. If you see it on an older
checkout of this code, pull the latest version of that file.

**A stray `Concierge.tsx` file with no imports anywhere** — leftover dead code
from an early WhatsApp-tab prototype, superseded by `WhatsAppSkin.tsx`. Safe to
delete; doesn't affect the build either way.

## Honest scope notes for judges

- Customer/journey data is synthetic with an injected ground-truth effect (same
  approach as the original prototype) — this is what makes live predicted-vs-
  actual proof possible without a production data feed. The three demo personas
  (Aanya/Rohan/Priya) use the same ground-truth formulas, so the model and the
  proof ledger treat them like any other addressable customer.
- The WhatsApp tab is a visual skin, not a WhatsApp Business API integration —
  flagged explicitly in its own UI. What's real is the agent and its memory
  behind it.
- The Mail inbox is seeded with six synthetic cases at startup, not a real
  IMAP/Gmail connection — same pattern as WhatsApp: the drafting and
  policy-grounding logic is real, the inbox itself is a mock.
- Festival dates are illustrative month/day windows, not a precise lunar
  calendar (Eid genuinely shifts year to year) — the point being demonstrated is
  that behaviour is driven by *a* date via the Time Machine, not that the
  calendar is production-accurate.
- The intent/sentiment classifier is Groq with structured-JSON output, not a
  separately fine-tuned classifier — pragmatic for a hackathon timeline, and
  the architecture (one function, one contract) makes swapping in a trained
  model later a drop-in change, not a redesign.
- The product "embeddings" are explicit hand-built feature vectors (tags +
  category + price + popularity), not a learned neural embedding model —
  deliberate, for speed/determinism/explainability with no model download.
- The bandit operates per (segment, intervention), not per individual
  customer — enough customers per segment to learn from in a short demo
  window; per-customer bandits would need far more interaction volume than a
  live demo can generate.
- Trend forecasting runs on synthetic 30-day history (no real multi-day
  telemetry exists) — the forecasting *mechanism* is real, the data it's fit
  to is illustrative.
- Product photos come from Pexels (licensed stock photography), not scraped
  from any retailer — a deliberate boundary, not a technical limitation.
- "Sending" a marketing message or support reply means writing to memory + the
  ledger, not a real Twilio/SendGrid/WhatsApp Business API call.
