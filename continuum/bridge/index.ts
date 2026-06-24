/**
 * Continuum — Baileys WhatsApp Bridge
 *
 * What this does:
 *   1. Connects to WhatsApp using your personal/business number via Baileys
 *      (scan QR code once; session is saved in ./auth_info/ after that)
 *   2. Inbound message  → POST /webhook/baileys  → Python AI backend
 *   3. Python returns { reply }  → bridge sends it back to the customer
 *   4. Polls GET /api/wa/outbound every 5s for proactive agent messages
 *      (cart-recovery nudges, Diwali offers, etc.) → sends via WhatsApp
 *   5. Audio/voice notes → downloads buffer → sends to Python as base64
 *      (Python passes to Sarvam STT → transcript used by Groq concierge)
 *
 * Setup:
 *   cd bridge
 *   npm install
 *   npm run dev          ← first run: scan QR with WhatsApp
 *   npm start            ← subsequent runs: auto-reconnects
 *
 * Environment (optional — defaults work for local dev):
 *   PYTHON_URL=http://localhost:8011   (Continuum FastAPI backend)
 *   POLL_INTERVAL_MS=5000              (outbound queue poll interval)
 */

import 'dotenv/config'

import * as fs from 'fs'
import * as http from 'http'

import makeWASocket, {
  Browsers,
  DisconnectReason,
  downloadMediaMessage,
  useMultiFileAuthState,
  WASocket,
  WAMessage,
  proto,
} from 'baileys'
import axios from 'axios'
import QRCode from 'qrcode'
import * as qrcode from 'qrcode-terminal'
import pino from 'pino'

// ── Config ────────────────────────────────────────────────────────────────
const PYTHON_URL     = process.env.PYTHON_URL     || 'http://localhost:8011'
const POLL_MS        = parseInt(process.env.POLL_INTERVAL_MS || '5000', 10)
const AUTH_DIR       = './auth_info'
const RECONNECT_WAIT = 3000   // ms before reconnecting on disconnect

// Pairing-code linking (alternative to QR). Set PAIR_NUMBER to your full
// WhatsApp number with country code, digits only (e.g. 919876543210). The
// bridge then prints an 8-digit code you enter in WhatsApp →
// Linked Devices → Link a Device → "Link with phone number instead".
const PAIR_NUMBER     = (process.env.PAIR_NUMBER || '').replace(/[^0-9]/g, '')
const LINK_MODE         = (process.env.LINK_MODE || 'qr').toLowerCase() // 'qr' | 'code'
const USE_PAIR_CODE     = LINK_MODE === 'code' && PAIR_NUMBER.length > 0
const QR_PAGE_PORT      = parseInt(process.env.QR_PAGE_PORT || '8788', 10)
const QR_TIMEOUT_MS     = parseInt(process.env.QR_TIMEOUT_MS || '180000', 10)

// Suppress Baileys' noisy internal logs; we print our own prefixed lines
const logger = pino({ level: 'silent' })

// ── State ─────────────────────────────────────────────────────────────────
let sock: WASocket | null = null
let isConnected = false
let outboundTimer: ReturnType<typeof setInterval> | null = null
let pairingRequested = false
let bridgeStarting = false
let hasEverOpened = false
let qrPageStarted = false
let lastQrHtml = '<p>Waiting for QR from WhatsApp…</p>'

function wipeAuth() {
  try {
    fs.rmSync(AUTH_DIR, { recursive: true, force: true })
    pairingRequested = false
    console.log('[bridge] cleared auth_info (stale pairing session)')
  } catch { /* ignore */ }
}

function startQrPage() {
  if (qrPageStarted) return
  qrPageStarted = true
  http.createServer((_req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' })
    res.end(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>Link WhatsApp</title>
<style>body{font-family:system-ui;background:#111;color:#eee;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px}
.box{background:#1a1a2e;border:1px solid #333;border-radius:16px;padding:32px;max-width:420px;text-align:center}
img{width:320px;height:320px;background:#fff;border-radius:12px;padding:12px}
h1{font-size:1.25rem;margin:0 0 8px} p{color:#aaa;font-size:14px;line-height:1.5}</style></head>
<body><div class="box"><h1>Link Epsi Kart bot</h1>
<p>On your <b>iPhone</b>: WhatsApp → Settings → Linked Devices → Link a Device → scan this QR.</p>
<p><small>Mac WhatsApp app is separate — this adds one more linked device (like WhatsApp Web).</small></p>
${lastQrHtml}
<p><small>Keep the bridge terminal open after scanning.</small></p></div></body></html>`)
  }).listen(QR_PAGE_PORT, '127.0.0.1', () => {
    console.log(`[bridge] 📱 Scan QR in browser: http://127.0.0.1:${QR_PAGE_PORT}`)
  })
}

async function showQrInBrowser(qr: string) {
  const dataUrl = await QRCode.toDataURL(qr, { margin: 2, width: 320 })
  lastQrHtml = `<img src="${dataUrl}" alt="WhatsApp QR" />`
  startQrPage()
}

// ── Helpers ───────────────────────────────────────────────────────────────

function getContentMessage(msg: proto.IWebMessageInfo): proto.IMessage | null {
  let m = msg.message
  if (!m) return null
  for (let depth = 0; depth < 6 && m; depth++) {
    const inner =
      m.ephemeralMessage?.message ??
      m.viewOnceMessage?.message ??
      m.viewOnceMessageV2?.message ??
      m.documentWithCaptionMessage?.message ??
      m.editedMessage?.message
    if (!inner) break
    m = inner
  }
  return m ?? null
}

function hasProcessableContent(m: proto.IMessage): boolean {
  return !!(
    m.conversation ||
    m.extendedTextMessage?.text ||
    m.imageMessage?.caption ||
    m.videoMessage?.caption ||
    m.audioMessage
  )
}

function extractPhone(jid: string): string {
  // "919994398814@s.whatsapp.net" → "919994398814"
  return jid.split('@')[0]
}

function extractText(msg: proto.IWebMessageInfo): string {
  const m = getContentMessage(msg)
  if (!m) return ''
  return (
    m.conversation ||
    m.extendedTextMessage?.text ||
    m.imageMessage?.caption ||
    m.videoMessage?.caption ||
    ''
  )
}

function isAudio(msg: proto.IWebMessageInfo): boolean {
  const m = getContentMessage(msg)
  return !!m?.audioMessage
}

function isGroup(jid: string): boolean {
  return jid.endsWith('@g.us')
}

// ── Core: send inbound message to Python, get reply ───────────────────────

async function handleInbound(msg: proto.IWebMessageInfo): Promise<void> {
  const from = msg.key.remoteJid!
  if (!from || isGroup(from) || msg.key.fromMe) return

  const content = getContentMessage(msg)
  if (!content || !hasProcessableContent(content)) {
    return
  }

  const phone = extractPhone(from)
  const body  = extractText(msg)
  let   audioB64: string | null = null
  let   audioMime: string | null = null

  // ── Download audio for voice notes ──────────────────────────────────────
  if (isAudio(msg) && sock) {
    try {
      const buffer = await downloadMediaMessage(msg as WAMessage, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage })
      const audioBuf = buffer as Buffer
      if (audioBuf.length < 400) {
        console.log(`[bridge] ⚠ audio too small from ${phone} (${audioBuf.length} bytes)`)
      } else {
        audioB64  = audioBuf.toString('base64')
        audioMime = content.audioMessage?.mimetype || 'audio/ogg; codecs=opus'
        console.log(`[bridge] 🎤 audio from ${phone} (${audioBuf.length} bytes, ${audioMime})`)
      }
    } catch (err) {
      console.error(`[bridge] audio download failed:`, err)
    }
  }

  if (!body && !audioB64) {
    console.log(`[bridge] ⚠ no text/audio from ${phone}, skipping`)
    return
  }

  console.log(`[bridge] ← ${phone}: ${body.slice(0, 60) || '[voice note]'}`)

  // ── POST to Python ────────────────────────────────────────────────────────
  try {
    const { data } = await axios.post(
      `${PYTHON_URL}/webhook/baileys`,
      { from: phone, body, audio_b64: audioB64, audio_mime: audioMime },
      { timeout: 90_000 },
    )

    if (data.reply && sock) {
      const heard = data.voice_transcript ? ` (heard: "${String(data.voice_transcript).slice(0, 40)}")` : ''
      await sock.sendMessage(from, { text: data.reply })
      console.log(`[bridge] → ${phone}: ${data.reply.slice(0, 60)}${heard}`)
    }
    if (data.reply_audio_b64 && sock) {
      const audioBuf = Buffer.from(data.reply_audio_b64, 'base64')
      await sock.sendMessage(from, {
        audio: audioBuf,
        mimetype: data.reply_audio_mime || 'audio/wav',
        ptt: true,
      })
      console.log(`[bridge] → ${phone}: [voice reply ${audioBuf.length} bytes]`)
    }
  } catch (err: any) {
    console.error(`[bridge] Python error for ${phone}:`, err?.message || err)
  }
}

// ── Outbound queue polling (proactive agent messages) ────────────────────

async function pollOutbound(): Promise<void> {
  if (!isConnected || !sock) return
  try {
    const { data } = await axios.get(`${PYTHON_URL}/api/wa/outbound`, { timeout: 5000 })
    const messages: Array<{ phone: string; text: string; id: string }> = data.messages || []
    for (const item of messages) {
      const jid = `${item.phone.replace(/^\+/, '')}@s.whatsapp.net`
      try {
        await sock.sendMessage(jid, { text: item.text })
        // Ack to Python so it removes from queue
        await axios.delete(`${PYTHON_URL}/api/wa/outbound/${item.id}`, { timeout: 3000 })
        console.log(`[bridge] → outbound ${item.phone}: ${item.text.slice(0, 60)}`)
      } catch (err: any) {
        console.error(`[bridge] outbound send failed to ${item.phone}:`, err?.message)
      }
    }
  } catch {
    // Python not ready yet — silently skip
  }
}

// ── Pairing-code display ──────────────────────────────────────────────────

function printPairingCode(code: string) {
  const plain = (code || '').replace(/-/g, '').toUpperCase()
  console.log('\n══════════════════════════════════════════════')
  console.log(`🔗  PAIRING CODE for +${PAIR_NUMBER}`)
  console.log(`    Enter exactly:  ${plain}`)
  console.log('    (8 letters/numbers, no spaces or dashes)')
  console.log('')
  console.log('    iPhone: WhatsApp → Settings → Linked Devices')
  console.log('    → Link a Device → "Link with phone number instead"')
  console.log('    → type the code above within ~60 seconds.')
  console.log('')
  console.log('    After you enter it, leave this terminal open — it will')
  console.log('    reconnect automatically (that is normal, not an error).')
  console.log('══════════════════════════════════════════════\n')
}

// ── Main: connect to WhatsApp via Baileys ────────────────────────────────

async function startBridge(): Promise<void> {
  if (bridgeStarting) return
  bridgeStarting = true
  pairingRequested = false

  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR)
  const registered = state.creds.registered

  sock = makeWASocket({
    auth: state,
    logger,
    printQRInTerminal: false,
    markOnlineOnConnect: false,
    qrTimeout: QR_TIMEOUT_MS,
    browser: Browsers.macOS('Chrome'),
  })

  sock.ev.on('creds.update', saveCreds)

  sock.ev.on('connection.update', async (update) => {
    const { connection, lastDisconnect, qr, isNewLogin } = update

    // Official Baileys flow: request pairing code when the server emits QR
    // (even in pairing mode — do NOT call requestPairingCode on a timer).
    if (qr && USE_PAIR_CODE && !sock!.authState.creds.registered && !pairingRequested) {
      pairingRequested = true
      try {
        const code = await sock!.requestPairingCode(PAIR_NUMBER)
        printPairingCode(code)
      } catch (err) {
        pairingRequested = false
        console.error('[bridge] pairing-code request failed:', err)
      }
      return
    }

    if (qr && !USE_PAIR_CODE) {
      await showQrInBrowser(qr)
      console.log(`\n📱 Open http://127.0.0.1:${QR_PAGE_PORT} and scan with your iPhone`)
      console.log('   WhatsApp → Settings → Linked Devices → Link a Device\n')
      qrcode.generate(qr, { small: true })
      console.log()
    }

    if (isNewLogin) {
      console.log('[bridge] pairing accepted — saving session, reconnecting…')
    }

    if (connection === 'open') {
      bridgeStarting = false
      hasEverOpened = true
      isConnected = true
      console.log('[bridge] ✓ WhatsApp connected — bot is live')
      if (!outboundTimer) {
        outboundTimer = setInterval(pollOutbound, POLL_MS)
      }
    }

    if (connection === 'close') {
      isConnected = false
      bridgeStarting = false
      const reason = (lastDisconnect?.error as any)?.output?.statusCode
      const isLogout = reason === DisconnectReason.loggedOut
      const isRestart = reason === DisconnectReason.restartRequired
      const timedOut = reason === 408 || reason === DisconnectReason.timedOut

      if (isRestart) {
        console.log('[bridge] pairing accepted — reconnecting (normal, keep terminal open)…')
        setTimeout(startBridge, 1500)
      } else if (!hasEverOpened && (timedOut || isLogout)) {
        // Half-finished pairing leaves registered:true but never connects.
        console.log(`[bridge] pairing did not finish (${reason}) — clearing session, trying again…`)
        wipeAuth()
        setTimeout(startBridge, 2000)
      } else if (!isLogout) {
        const wait = timedOut ? 5000 : RECONNECT_WAIT
        console.log(`[bridge] disconnected (${reason}), retrying in ${wait}ms…`)
        setTimeout(startBridge, wait)
      } else {
        console.log('[bridge] logged out — run: npm run reset-auth  then restart')
      }
    }
  })

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    if (type !== 'notify') return
    for (const msg of messages) {
      try {
        await handleInbound(msg)
      } catch (err) {
        console.error('[bridge] handler error:', err)
      }
    }
  })

  if (USE_PAIR_CODE && !registered) {
    console.log(`[bridge] pairing CODE mode — phone +${PAIR_NUMBER}`)
  } else if (!registered) {
    startQrPage()
    console.log('[bridge] QR mode — open the browser link when QR appears')
  }
}

// ── Entry point ────────────────────────────────────────────────────────────

console.log(`[bridge] starting — Python backend at ${PYTHON_URL}`)
console.log(`[bridge] link mode: ${USE_PAIR_CODE ? 'pairing code' : 'QR browser'}`)
if (PAIR_NUMBER) console.log(`[bridge] your number: +${PAIR_NUMBER}`)
startBridge().catch(console.error)
