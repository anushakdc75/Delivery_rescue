import hashlib
import hmac
import json

import pytest
from twilio.request_validator import RequestValidator

from app import main as main_module
from app.security import digest
from tests.conftest import KEY


def whatsapp_request(env, payload):
    raw = json.dumps(payload, separators=(",", ":")).encode()
    signature = "sha256=" + hmac.new(b"wa-app-secret", raw, hashlib.sha256).hexdigest()
    return env.client.post(
        "/api/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"},
    )


def enable_whatsapp(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ENABLED", "true")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123")
    monkeypatch.setenv("WHATSAPP_TEMPLATE_NAME", "delivery_update")
    monkeypatch.setenv("WHATSAPP_TEMPLATE_LANGUAGE", "en")
    monkeypatch.setenv("APP_BASE_URL", "https://example.test")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "wa-app-secret")
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "verify-token")
    monkeypatch.setattr(main_module, "whatsapp_enabled", lambda: True)

    async def no_external_template_send(*args, **kwargs):
        return {"status": "queued", "provider": "whatsapp", "message_id": "wamid.template-test"}

    monkeypatch.setattr(main_module.service, "send_template_invitation", no_external_template_send)


def test_whatsapp_webhook_rejects_invalid_signature(env, monkeypatch):
    enable_whatsapp(monkeypatch)
    response = env.client.post(
        "/api/webhooks/whatsapp",
        content=b'{"entry":[]}',
        headers={"X-Hub-Signature-256": "sha256=invalid"},
    )
    assert response.status_code == 401


def test_whatsapp_webhook_processes_and_deduplicates_inbound_message(env, monkeypatch):
    enable_whatsapp(monkeypatch)
    env.start(phone="9876501234")
    sender = "919876501234"
    assert main_module.service.store().get(
        "whatsapp_contact", "", digest(sender, "whatsapp")
    )

    sent = []
    async def record_send(phone, text):
        _record(sent, phone, text)

    monkeypatch.setattr(main_module, "send_whatsapp_text", record_send)
    original = main_module.service.customer_message
    calls = []

    async def counted(cid, text):
        calls.append((cid, text))
        return await original(cid, text)

    monkeypatch.setattr(main_module.service, "customer_message", counted)
    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "from": sender, "id": "wamid.dedup-1", "text": {"body": "hello"}
    }]}}]}]}
    first = whatsapp_request(env, payload)
    second = whatsapp_request(env, payload)
    assert first.status_code == 200 and second.status_code == 200
    assert len(calls) == 1 and len(sent) >= 1
    saved = main_module.service.store().get("whatsapp_update", "", "wamid.dedup-1")
    assert saved[0]["status"] == "processed"


def _record(target, phone, text):
    target.append((phone, text))


def test_whatsapp_failed_send_retries_reply_without_reprocessing_agent(env, monkeypatch):
    enable_whatsapp(monkeypatch)
    env.start(phone="9876501234")
    original = main_module.service.customer_message
    calls = []

    async def counted(cid, text):
        calls.append((cid, text))
        return await original(cid, text)

    monkeypatch.setattr(main_module.service, "customer_message", counted)
    attempts = []

    async def flaky_send(phone, text):
        attempts.append((phone, text))
        if len(attempts) == 1:
            raise RuntimeError("temporary provider failure")

    monkeypatch.setattr(main_module, "send_whatsapp_text", flaky_send)
    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "from": "919876501234", "id": "wamid.retry-1", "text": {"body": "hello"}
    }]}}]}]}
    assert whatsapp_request(env, payload).status_code == 502
    saved = main_module.service.store().get("whatsapp_update", "", "wamid.retry-1")
    assert saved[0]["status"] == "reply_pending"
    assert whatsapp_request(env, payload).status_code == 200
    assert len(calls) == 1 and len(attempts) == 2
    assert main_module.service.store().get("whatsapp_update", "", "wamid.retry-1")[0]["status"] == "processed"


def test_whatsapp_delivery_status_events_are_recorded(env, monkeypatch):
    enable_whatsapp(monkeypatch)
    payload = {"entry": [{"changes": [{"value": {"statuses": [{
        "id": "wamid.outbound-1", "status": "delivered",
        "recipient_id": "919876501234", "timestamp": "1798370000"
    }]}}]}]}
    response = whatsapp_request(env, payload)
    assert response.status_code == 200
    status = main_module.service.store().get("whatsapp_delivery_status", "", "wamid.outbound-1")
    assert status[0]["status"] == "delivered"


def test_twilio_callbacks_require_valid_provider_signature(env, monkeypatch):
    monkeypatch.setenv("TWILIO_VOICE_ENABLED", "true")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-test-auth-token")
    monkeypatch.setenv("APP_BASE_URL", "https://example.test")
    cid = env.start()["conversation_id"]
    validator = RequestValidator("twilio-test-auth-token")

    start_url = f"https://example.test/api/voice/twiml/{cid}"
    bad = env.client.post(
        f"/api/voice/twiml/{cid}",
        headers={"X-Twilio-Signature": "not-a-real-signature"},
    )
    assert bad.status_code == 403

    signature = validator.compute_signature(start_url, {})
    start = env.client.post(
        f"/api/voice/twiml/{cid}",
        headers={"X-Twilio-Signature": signature},
    )
    assert start.status_code == 200
    assert "<Gather" in start.text and "api/voice/respond/" in start.text

    reply_url = f"https://example.test/api/voice/respond/{cid}"
    form = {"SpeechResult": "tomorrow morning"}
    reply_signature = validator.compute_signature(reply_url, form)
    reply = env.client.post(
        f"/api/voice/respond/{cid}",
        data=form,
        headers={"X-Twilio-Signature": reply_signature},
    )
    assert reply.status_code == 200
    assert "<Response>" in reply.text
