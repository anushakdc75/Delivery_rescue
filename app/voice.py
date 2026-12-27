"""Safe outbound voice-call boundary.

The mock provider records an attempted call for deterministic demos/tests.
Live Exotel calls are intentionally not implemented here: Exotel's voice-bot
flow requires a separately deployed bidirectional WebSocket endpoint.
"""
from __future__ import annotations

from .config import env, flag


def voice_enabled() -> bool:
    # Never enable live calling just because credentials happen to exist.
    return flag("VOICE_MOCK_ENABLED") or flag("EXOTEL_ENABLED")


async def place_no_reply_call(conversation: dict) -> dict:
    """Return a provider result; this implementation is deliberately mock-only."""
    if flag("EXOTEL_ENABLED"):
        return {"status": "blocked", "provider": "exotel",
                "reason": "Live voice bot endpoint is not configured"}
    if not flag("VOICE_MOCK_ENABLED"):
        return {"status": "disabled", "provider": "none"}
    if conversation.get("state") == "opted_out":
        return {"status": "suppressed", "provider": "mock", "reason": "opted_out"}
    return {"status": "simulated", "provider": "mock",
            "destination": "masked", "reason": "no_reply_after_reminder"}
