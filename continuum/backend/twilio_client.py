"""DEPRECATED — Twilio removed. This shim prevents import errors.

All functionality has moved to:
  - wa_registry.py  → phone↔customer mapping + onboarding
  - bridge/index.ts → message delivery via Baileys (no Twilio)
  - mem0_memory.py  → persistent cross-channel memory

Safe to delete this file once you confirm nothing else imports it.
"""
from wa_registry import (  # noqa: F401
    normalise,
    get_customer_id,
    get_phone_for_customer,
    get_registered_name,
    get_preferred_lang,
    set_preferred_lang,
    register_new_customer,
    onboarding_state,
    set_onboarding_state,
    DEMO_PHONE_MAP,
    WELCOME_MSG,
    CONFIRM_MSG,
)

# Stubs for old twilio-specific attributes (no-op)
ACCOUNT_SID   = None
AUTH_TOKEN    = None
WHATSAPP_FROM = None


def send_whatsapp(to: str, body: str) -> None:
    """No-op: Twilio removed. Use Baileys bridge (bridge/index.ts)."""
    print(f"[twilio_client SHIM] Twilio removed — start Baileys bridge. "
          f"Discarded message to {to}: {body[:60]}")
