"""Sarvam AI layer — Indian language intelligence for the real WhatsApp bot.

Three capabilities used by the Twilio webhook:
  1. transcribe(audio_url)          — voice note → text (Saarika STT v2.5)
  2. detect_and_translate(text)     — detect language + translate to English (Mayura)
  3. speak(text, lang)              — English reply → Indian language voice note (Bulbul)

All functions degrade gracefully: if the API key is missing or the call fails,
they return the input unchanged (text) or None (audio), so the rest of the
pipeline keeps working in template-fallback mode.

Sarvam language codes used here:
  hi-IN  Hindi
  ta-IN  Tamil
  te-IN  Telugu
  kn-IN  Kannada
  mr-IN  Marathi
  gu-IN  Gujarati
  bn-IN  Bengali
  ml-IN  Malayalam
  pa-IN  Punjabi
  en-IN  English (Indian)
"""
from __future__ import annotations

import base64
import os
import tempfile

import requests
from dotenv import load_dotenv

load_dotenv()

SARVAM_API_KEY: str | None = os.environ.get("SARVAM_API_KEY")
BASE_URL = "https://api.sarvam.ai"

# Languages Sarvam can detect/translate. "en-IN" means already English.
INDIAN_LANGS = {"hi-IN", "ta-IN", "te-IN", "kn-IN", "mr-IN", "gu-IN", "bn-IN", "ml-IN", "pa-IN"}

# Human-readable names for the WhatsApp onboarding message
LANG_NAMES = {
    "hi-IN": "Hindi", "ta-IN": "Tamil", "te-IN": "Telugu",
    "kn-IN": "Kannada", "mr-IN": "Marathi", "gu-IN": "Gujarati",
    "bn-IN": "Bengali", "ml-IN": "Malayalam", "pa-IN": "Punjabi",
    "en-IN": "English",
}

STT_MODEL = "saarika:v2.5"
TTS_MODEL = "bulbul:v2"

# Bulbul v2 speakers (meera/pavithra etc. were removed in newer API)
_TTS_VOICES: dict[str, str] = {
    "hi-IN": "anushka", "ta-IN": "anushka", "te-IN": "anushka",
    "kn-IN": "anushka", "mr-IN": "anushka", "gu-IN": "anushka",
    "bn-IN": "anushka", "ml-IN": "anushka", "pa-IN": "anushka",
    "en-IN": "anushka",
}


def _headers() -> dict[str, str]:
    return {"api-subscription-key": SARVAM_API_KEY or ""}


def has_key() -> bool:
    return bool(SARVAM_API_KEY)


def _stt_upload_mime(content_type: str | None, ext: str) -> str:
    """Sarvam rejects WhatsApp's 'audio/ogg; codecs=opus' — send a plain MIME."""
    ct = (content_type or "").split(";")[0].strip().lower()
    if ext == ".ogg" or "ogg" in ct or "opus" in (content_type or "").lower():
        return "audio/ogg"
    if ext == ".wav" or "wav" in ct:
        return "audio/wav"
    if ext in (".m4a", ".mp4") or "mp4" in ct or "m4a" in ct:
        return "audio/mp4"
    if ext == ".mp3" or "mpeg" in ct or "mp3" in ct:
        return "audio/mpeg"
    return ct or "application/octet-stream"


def _normalize_audio_for_stt(src_path: str) -> str | None:
    """Convert WhatsApp ogg/opus to 16 kHz mono WAV — Sarvam STT is far more reliable."""
    import subprocess
    dst = src_path + ".norm.wav"
    try:
        proc = subprocess.run(
            ["ffmpeg", "-y", "-i", src_path, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", dst],
            capture_output=True, timeout=45,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode(errors="replace")[:300]
            print(f"[sarvam] ffmpeg normalize failed: {err}")
            return None
        if os.path.getsize(dst) < 500:
            print("[sarvam] normalized audio too small")
            return None
        return dst
    except FileNotFoundError:
        print("[sarvam] ffmpeg not installed — voice STT may fail on WhatsApp ogg")
        return None
    except Exception as exc:
        print(f"[sarvam] normalize failed: {exc}")
        return None


def _stt_request(
    upload_path: str, upload_ext: str, content_type: str, lang: str,
) -> tuple[str | None, str | None]:
    """POST audio to Sarvam STT. Returns (transcript, detected_language_code)."""
    stt_data: dict[str, str] = {"model": STT_MODEL, "language_code": lang}
    ct = (content_type or "").lower()
    if upload_ext == ".wav":
        stt_data["input_audio_codec"] = "wav"
    elif upload_ext == ".ogg" or "ogg" in ct or "opus" in ct:
        stt_data["input_audio_codec"] = "opus" if "opus" in ct else "ogg"

    with open(upload_path, "rb") as audio_file:
        upload_mime = _stt_upload_mime(content_type, upload_ext)
        stt_resp = requests.post(
            f"{BASE_URL}/speech-to-text",
            headers=_headers(),
            files={"file": (f"audio{upload_ext}", audio_file, upload_mime)},
            data=stt_data,
            timeout=45,
        )
    if not stt_resp.ok:
        print(f"[sarvam] STT failed {stt_resp.status_code}: {stt_resp.text[:300]}")
        return None, None
    payload = stt_resp.json()
    transcript = (payload.get("transcript") or "").strip()
    detected = payload.get("language_code")
    if transcript:
        print(f"[sarvam] STT ({detected or lang}): {transcript[:120]}")
    else:
        print(f"[sarvam] STT empty ({detected or lang})")
    return transcript or None, detected


# ---------------------------------------------------------------------------
# 1. Speech-to-text (Saarika v2)
# ---------------------------------------------------------------------------
def transcribe(
    audio_url: str,
    twilio_auth: tuple[str, str] | None = None,
    language_code: str = "unknown",
    mime_hint: str | None = None,
) -> str | None:
    """Transcribe a WhatsApp voice note via Sarvam Saarika STT.

    Accepts either:
      - A local file path (e.g. /tmp/tmpXXXX.ogg) — reads directly from disk.
        This is the path used by /api/chat and /webhook/baileys, which write
        the decoded audio to a temp file before calling this function.
      - A remote Twilio media URL — downloads with HTTP Basic auth first.

    twilio_auth: (account_sid, auth_token) — only needed for Twilio URLs.

    Returns the transcript string, or None on failure.
    """
    if not has_key():
        print("[sarvam] no API key — skipping STT")
        return None

    lang = language_code if language_code and language_code != "en-IN" else "unknown"

    # ── Resolve audio bytes ────────────────────────────────────────────────
    if os.path.exists(audio_url):
        # Local file path — read directly (no HTTP download needed)
        try:
            with open(audio_url, "rb") as f:
                audio_bytes = f.read()
            _ext = os.path.splitext(audio_url)[1].lower() or ".ogg"
            _mime_map = {".ogg": "audio/ogg", ".mp3": "audio/mpeg",
                         ".wav": "audio/wav", ".m4a": "audio/mp4", ".webm": "audio/webm"}
            content_type = mime_hint or _mime_map.get(_ext, "audio/ogg")
            ext = _ext
        except Exception as exc:
            print(f"[sarvam] local file read failed: {exc}")
            return None
    else:
        # Remote URL (Twilio) — download with optional Basic auth
        try:
            resp = requests.get(audio_url, auth=twilio_auth, timeout=20)
            resp.raise_for_status()
            audio_bytes = resp.content
            content_type = resp.headers.get("Content-Type", "audio/ogg")
        except Exception as exc:
            print(f"[sarvam] audio download failed: {exc}")
            return None

        # Sarvam accepts ogg, mp3, wav, m4a
        ext = ".ogg"
        if "mp3" in content_type:
            ext = ".mp3"
        elif "wav" in content_type:
            ext = ".wav"
        elif "mp4" in content_type or "m4a" in content_type:
            ext = ".m4a"

    # ── POST to Sarvam STT ─────────────────────────────────────────────────
    tmp_path: str | None = None
    norm_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
            f.write(audio_bytes)
            tmp_path = f.name

        if len(audio_bytes) < 400:
            print(f"[sarvam] audio too small ({len(audio_bytes)} bytes) — skip STT")
            return None

        norm_path = _normalize_audio_for_stt(tmp_path)
        upload_path = norm_path or tmp_path
        upload_ext = ".wav" if norm_path else ext
        upload_ct = "audio/wav" if norm_path else content_type

        transcript, _ = _stt_request(upload_path, upload_ext, upload_ct, lang)
        if not transcript and lang != "unknown":
            transcript, _ = _stt_request(upload_path, upload_ext, upload_ct, "unknown")
        return transcript
    except Exception as exc:
        print(f"[sarvam] STT failed: {exc}")
        return None
    finally:
        if norm_path:
            try:
                os.unlink(norm_path)
            except Exception:
                pass
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 2. Language detection + translation (Mayura)
# ---------------------------------------------------------------------------
def detect_and_translate(text: str) -> tuple[str, str]:
    """Detect the language of `text` and translate it to English if needed.

    Returns (detected_language_code, english_text).
    Falls back to ("en-IN", original_text) on any error.
    """
    if not has_key() or not text.strip():
        return "en-IN", text

    try:
        resp = requests.post(
            f"{BASE_URL}/translate",
            headers={**_headers(), "Content-Type": "application/json"},
            json={
                "input": text[:500],          # Mayura max input
                "source_language_code": "auto",
                "target_language_code": "en-IN",
                "model": "mayura:v1",
                "mode": "formal",
            },
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        detected = data.get("source_language_code", "en-IN")
        translated = data.get("translated_text", text).strip()
        if detected != "en-IN":
            print(f"[sarvam] translated {detected} → en-IN: {translated[:60]}")
        return detected, translated or text
    except Exception as exc:
        print(f"[sarvam] translate failed: {exc}")
        return "en-IN", text


def translate_reply(text: str, target_language_code: str) -> str:
    """Translate an English agent reply back to the customer's language.

    Used when the customer wrote in a non-English language and we want to
    reply in kind rather than forcing them to read English.
    """
    if not has_key() or target_language_code == "en-IN":
        return text

    try:
        resp = requests.post(
            f"{BASE_URL}/translate",
            headers={**_headers(), "Content-Type": "application/json"},
            json={
                "input": text[:500],
                "source_language_code": "en-IN",
                "target_language_code": target_language_code,
                "model": "mayura:v1",
                "mode": "formal",
            },
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json().get("translated_text", text).strip() or text
    except Exception as exc:
        print(f"[sarvam] translate_reply failed: {exc}")
        return text


# ---------------------------------------------------------------------------
# 3. Text-to-speech (Bulbul v1) — optional voice reply
# ---------------------------------------------------------------------------
def speak(text: str, target_language_code: str = "hi-IN") -> bytes | None:
    """Convert text to speech in the target language.

    Returns raw WAV/PCM bytes, or None on failure.
    Caller is responsible for uploading audio somewhere accessible if they
    want to send it as a WhatsApp voice note via Twilio media_url.
    """
    if not has_key():
        return None

    speaker = _TTS_VOICES.get(target_language_code, "anushka")
    try:
        resp = requests.post(
            f"{BASE_URL}/text-to-speech",
            headers={**_headers(), "Content-Type": "application/json"},
            json={
                "inputs": [text[:500]],
                "target_language_code": target_language_code,
                "speaker": speaker,
                "model": TTS_MODEL,
                "enable_preprocessing": True,
            },
            timeout=20,
        )
        if not resp.ok:
            print(f"[sarvam] TTS failed {resp.status_code}: {resp.text[:300]}")
            return None
        audios = resp.json().get("audios", [])
        if audios:
            return base64.b64decode(audios[0])
        return None
    except Exception as exc:
        print(f"[sarvam] TTS failed: {exc}")
        return None
