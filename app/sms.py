"""Exotel transactional SMS adapter for customer chat invitations."""
from __future__ import annotations
import httpx
from .config import env, flag

def sms_enabled() -> bool:
    return flag("EXOTEL_SMS_ENABLED") and all(env(k) for k in (
        "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_ACCOUNT_SID",
        "EXOTEL_SMS_SENDER", "EXOTEL_DLT_ENTITY_ID", "EXOTEL_DLT_TEMPLATE_ID", "APP_BASE_URL"))

async def send_chat_link(phone: str, url: str) -> dict:
    if not sms_enabled(): return {"status": "not_configured", "provider": "exotel"}
    number = phone.strip().replace(" ", "").replace("-", "")
    if number.startswith("0"): number = "+91" + number[1:]
    elif number.isdigit() and len(number) == 10: number = "+91" + number
    if not number.startswith("+") or len(number) < 11:
        return {"status": "failed", "provider": "exotel", "reason": "invalid_phone"}
    body = env("EXOTEL_SMS_BODY", "Dellivery: Please confirm your delivery: {link}").replace("{link}", url)
    host = env("EXOTEL_API_HOST", "https://api.in.exotel.com").rstrip("/")
    endpoint = f"{host}/v1/Accounts/{env('EXOTEL_ACCOUNT_SID')}/Sms/send"
    data = {"From": env("EXOTEL_SMS_SENDER"), "To": number, "Body": body,
            "DltEntityId": env("EXOTEL_DLT_ENTITY_ID"), "DltTemplateId": env("EXOTEL_DLT_TEMPLATE_ID")}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(endpoint, data=data, auth=(env("EXOTEL_API_KEY"), env("EXOTEL_API_TOKEN")))
        if response.status_code >= 400:
            return {"status": "failed", "provider": "exotel", "reason": f"http_{response.status_code}"}
        payload = response.json()
        return {"status": "queued", "provider": "exotel", "message_sid": (payload.get("SMSMessage", {}) or {}).get("Sid")}
    except (httpx.HTTPError, ValueError):
        return {"status": "failed", "provider": "exotel", "reason": "provider_unavailable"}
