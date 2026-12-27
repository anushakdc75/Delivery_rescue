"""Encryption, tenant identity, operator auth and PII redaction."""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
from typing import Any

from cryptography.fernet import Fernet

from .config import env

PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
LONG_NUMBER = re.compile(r"(?<!\d)\d{5,}(?!\d)")
ADDRESS = re.compile(
    r"(?i)\b(flat|house|plot|h\.?no|door|sector|block|lane|cross|road|street|nagar|colony|apartments?|extension|"
    r"near|opposite|behind|landmark|pin ?code|ke paas)\b|के पास|அருகில்|फ्लैट|मकान|गली|தெரு|வீடு"
)
SENSITIVE_KEYS = {"phone", "mobile", "email", "address", "line1", "landmark", "pincode", "name",
                  "customer_name", "customer", "text", "tms_api_key", "tms_key", "authorization"}
_DEV_SECRET = "dev-only-insecure-secret"


def _secret() -> bytes:
    value = env("APP_SECRET")
    if not value:
        if env("APP_ENV") == "production":
            raise RuntimeError("APP_SECRET must be set in production")
        value = _DEV_SECRET
    return value.encode()


def fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"enc:" + _secret()).digest()))


def digest(value: str, purpose: str) -> str:
    return hmac.new(_secret(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def tenant_id(tms_key: str) -> str:
    """Each TMS key owns its own copy of the data, so the key defines the tenant."""
    return digest(tms_key, "tenant")[:24]


def is_admin(token: str) -> bool:
    expected = env("OPS_ADMIN_TOKEN")
    return bool(expected) and hmac.compare_digest(token.encode(), expected.encode())


def mask_text(text: str, known: tuple[str, ...] = ()) -> str:
    """Redact text bound for logs or an LLM. Address-like messages are withheld entirely."""
    text = EMAIL.sub("[EMAIL]", text)
    text = PHONE.sub("[PHONE]", text)
    for item in known:
        for part in [item, *str(item).split()]:
            if part and len(part) > 2:
                text = re.sub(re.escape(part), "[PII]", text, flags=re.I)
    if ADDRESS.search(text) or text.count(",") >= 3:
        return "[ADDRESS WITHHELD]"
    return LONG_NUMBER.sub("[NUMBER]", text)


def mask_pii(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: "[REDACTED]" if str(k).lower() in SENSITIVE_KEYS else mask_pii(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_pii(v) for v in value]
    if isinstance(value, str):
        return LONG_NUMBER.sub("[NUMBER]", PHONE.sub("[PHONE]", EMAIL.sub("[EMAIL]", value)))
    return value


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = mask_pii(record.getMessage()), ()
        return True


def logger() -> logging.Logger:
    log = logging.getLogger("rescue")
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(RedactingFilter())
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    return log
