"""Exotel outbound voice integration."""
from __future__ import annotations
import httpx
from .config import env, flag

def voice_enabled() -> bool:
    return flag("VOICE_MOCK_ENABLED") or (flag("TWILIO_VOICE_ENABLED") and all(env(k) for k in (
        "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_CALLER_ID", "APP_BASE_URL", "VOICE_WEBHOOK_SECRET"))) or (flag("EXOTEL_ENABLED") and all(env(k) for k in (
        "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_ACCOUNT_SID",
        "EXOTEL_CALLER_ID", "EXOTEL_VOICE_FLOW_URL")) )

async def place_no_reply_call(conversation: dict) -> dict:
    if conversation.get("state") == "opted_out":
        return {"status": "suppressed", "provider": "exotel", "reason": "opted_out"}
    if flag("VOICE_MOCK_ENABLED") and not flag("EXOTEL_ENABLED") and not flag("TWILIO_VOICE_ENABLED"):
        return {"status": "simulated", "provider": "mock", "destination": "masked",
                "reason": "no_reply_after_reminder"}
    if not voice_enabled():
        return {"status": "not_configured", "provider": "exotel",
                "reason": "missing_credentials_caller_id_or_voice_flow"}
    phone = str(conversation.get("customer_phone") or "")
    if not phone:
        return {"status": "not_configured", "provider": "exotel", "reason": "customer_phone_missing"}
    number = phone.strip().replace(" ", "").replace("-", "")
    if number.startswith("0"): number = "+91" + number[1:]
    elif number.isdigit() and len(number) == 10: number = "+91" + number
    if not number.startswith("+") or len(number) < 11:
        return {"status": "failed", "provider": "exotel", "reason": "invalid_customer_phone"}
    if flag("TWILIO_VOICE_ENABLED") and all(env(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_CALLER_ID", "APP_BASE_URL", "VOICE_WEBHOOK_SECRET")):
        callback = f"{env('APP_BASE_URL').rstrip('/')}/api/voice/twiml/{conversation.get('id', '')}?token={env('VOICE_WEBHOOK_SECRET')}"
        endpoint = f"https://api.twilio.com/2010-04-01/Accounts/{env('TWILIO_ACCOUNT_SID')}/Calls.json"
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(endpoint, data={"To": number, "From": env("TWILIO_CALLER_ID"), "Url": callback, "Method": "POST"}, auth=(env("TWILIO_ACCOUNT_SID"), env("TWILIO_AUTH_TOKEN")))
            if response.status_code >= 400:
                return {"status": "failed", "provider": "twilio", "reason": f"http_{response.status_code}"}
            payload = response.json()
            return {"status": "queued", "provider": "twilio", "call_sid": payload.get("sid")}
        except (httpx.HTTPError, ValueError):
            return {"status": "failed", "provider": "twilio", "reason": "provider_unavailable"}
    host = env("EXOTEL_API_HOST", "https://api.in.exotel.com").rstrip("/")
    url = f"{host}/v1/Accounts/{env('EXOTEL_ACCOUNT_SID')}/Calls/connect"
    data = {"From": number, "CallerId": env("EXOTEL_CALLER_ID"),
            "Url": env("EXOTEL_VOICE_FLOW_URL"), "CallType": "trans",
            "TimeLimit": env("EXOTEL_VOICE_TIME_LIMIT", "90"),
            "TimeOut": env("EXOTEL_VOICE_TIMEOUT", "30")}
    if env("EXOTEL_STATUS_CALLBACK_URL"): data["StatusCallback"] = env("EXOTEL_STATUS_CALLBACK_URL")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, data=data, auth=(env("EXOTEL_API_KEY"), env("EXOTEL_API_TOKEN")))
        if response.status_code >= 400:
            return {"status": "failed", "provider": "exotel", "reason": f"http_{response.status_code}"}
        payload = response.json()
        call_sid = (payload.get("Call", {}) or payload.get("call", {})).get("Sid")
        return {"status": "queued", "provider": "exotel", "call_sid": call_sid}
    except (httpx.HTTPError, ValueError):
        return {"status": "failed", "provider": "exotel", "reason": "provider_unavailable"}
