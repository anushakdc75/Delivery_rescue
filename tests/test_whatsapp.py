from app.whatsapp import normalize_phone, whatsapp_enabled


def test_normalize_indian_phone_number():
    assert normalize_phone("98765 01234") == "919876501234"
    assert normalize_phone("+91 98765-01234") == "919876501234"
    assert normalize_phone("09876501234") == "919876501234"


def test_whatsapp_requires_complete_signed_webhook_configuration(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ENABLED", "true")
    for key in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_TEMPLATE_NAME",
                "WHATSAPP_TEMPLATE_LANGUAGE", "APP_BASE_URL", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN"):
        monkeypatch.setenv(key, "configured")
    assert whatsapp_enabled()
    monkeypatch.delenv("WHATSAPP_APP_SECRET")
    assert not whatsapp_enabled()
