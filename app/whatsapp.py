"""WhatsApp Cloud API adapter for Dellivery customer conversations."""
from __future__ import annotations

import httpx
from .config import env, flag


def whatsapp_enabled() -> bool:
    return flag("WHATSAPP_ENABLED") and all(env(k) for k in (
        "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_TEMPLATE_NAME",
        "WHATSAPP_TEMPLATE_LANGUAGE", "APP_BASE_URL", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN"))


def normalize_phone(value: str) -> str:
    number = "".join(ch for ch in str(value) if ch.isdigit())
    if number.startswith("0"):
        number = "91" + number[1:]
    elif len(number) == 10:
        number = "91" + number
    return number


async def send_template_invitation(phone: str, chat_url: str) -> dict:
    """Send the approved first-contact template with the unique shipment chat URL."""
    if not whatsapp_enabled():
        return {"status": "not_configured", "provider": "whatsapp"}
    number = normalize_phone(phone)
    if len(number) < 10:
        return {"status": "failed", "provider": "whatsapp", "reason": "invalid_phone"}
    endpoint = f"https://graph.facebook.com/{env('WHATSAPP_GRAPH_VERSION', 'v23.0')}/{env('WHATSAPP_PHONE_NUMBER_ID')}/messages"
    payload = {"messaging_product": "whatsapp", "recipient_type": "individual",
        "to": number, "type": "template",
        "template": {"name": env("WHATSAPP_TEMPLATE_NAME"),
            "language": {"code": env("WHATSAPP_TEMPLATE_LANGUAGE")},
            "components": [{"type": "body", "parameters": [
                {"type": "text", "text": chat_url}]}]}}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(endpoint, json=payload,
                headers={"Authorization": f"Bearer {env('WHATSAPP_ACCESS_TOKEN')}"})
        if response.status_code >= 400:
            return {"status": "failed", "provider": "whatsapp", "reason": f"http_{response.status_code}"}
        data = response.json()
        return {"status": "queued", "provider": "whatsapp",
                "message_id": (data.get("messages") or [{}])[0].get("id")}
    except (httpx.HTTPError, ValueError):
        return {"status": "failed", "provider": "whatsapp", "reason": "provider_unavailable"}


async def send_text(phone: str, text: str) -> None:
    """Send a reply inside the WhatsApp customer-service window."""
    if not whatsapp_enabled():
        raise RuntimeError("WhatsApp is not configured")
    number = normalize_phone(phone)
    endpoint = f"https://graph.facebook.com/{env('WHATSAPP_GRAPH_VERSION', 'v23.0')}/{env('WHATSAPP_PHONE_NUMBER_ID')}/messages"
    payload = {"messaging_product": "whatsapp", "recipient_type": "individual",
        "to": number, "type": "text", "text": {"preview_url": False, "body": text[:4096]}}
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(endpoint, json=payload,
            headers={"Authorization": f"Bearer {env('WHATSAPP_ACCESS_TOKEN')}"})
        response.raise_for_status()
