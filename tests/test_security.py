import sqlite3

from app import llm, security
from tests.conftest import KEY

OTHER = "other-tenant-key-999"


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def test_ops_requires_auth(env):
    cid = env.start()["conversation_id"]
    for path in ("/api/ops/conversations", "/api/ops/metrics", f"/api/ops/conversations/{cid}",
                 "/api/ops/shipments/AWB100001/timeline"):
        assert env.client.get(path).status_code == 401
    assert env.client.get("/api/ops/metrics", headers=bearer("bad-key-000000")).status_code == 401
    assert env.client.post("/api/internal/tick").status_code == 401


def test_tenant_isolation(env):
    cid = env.start()["conversation_id"]
    assert env.client.get("/api/ops/conversations", headers=bearer(KEY)).json()["total"] == 1
    assert env.client.get("/api/ops/conversations", headers=bearer(OTHER)).json()["total"] == 0
    assert env.client.get(f"/api/ops/conversations/{cid}", headers=bearer(OTHER)).status_code == 404
    assert env.client.post(f"/api/ops/conversations/{cid}/takeover", headers=bearer(OTHER)).status_code == 404
    assert env.client.get("/api/ops/shipments/AWB100001/timeline", headers=bearer(OTHER)).json()["events"] == []


def test_nothing_sensitive_at_rest(env):
    cid = env.start(phone="9876501234")["conversation_id"]
    env.say(cid, "Flat 302, Shanti Apartments, near SBI ATM, pincode 560038, call 9876501234")
    db = sqlite3.connect(env.tmp / "t.db")
    dump = "\n".join(db.iterdump())
    for secret in (KEY, "9876501234", "Shanti", "Kavya"):
        assert secret not in dump


def test_redaction():
    assert security.mask_text("call 98765 43210 or a@b.com", ()) == "call [PHONE] or [EMAIL]"
    assert security.mask_text("I am Kavya Rao", ("Kavya Rao",)) == "I am [PII]"
    assert security.mask_text("Flat 3, MG Road") == "[ADDRESS WITHHELD]"
    assert security.mask_pii({"tms_api_key": "x", "note": "9876543210"}) == {"tms_api_key": "[REDACTED]", "note": "[PHONE]"}


def test_llm_payload_is_redacted_and_cannot_write(env, monkeypatch):
    import httpx
    sent = []

    class Fake(httpx.AsyncClient):
        async def post(self, url, **kw):
            sent.append(kw["json"])
            return httpx.Response(200, request=httpx.Request("POST", url), json={
                "content": [{"type": "text", "text": '{"intent":"rto","action":"delete_everything"}'}],
                "usage": {"input_tokens": 10, "output_tokens": 5}})

    cid = env.start()["conversation_id"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    monkeypatch.setattr(llm.httpx, "AsyncClient", Fake)
    env.say(cid, "Kavya here 9876543210 zzz qqq")
    assert "9876543210" not in str(sent) and "Kavya" not in str(sent)
    assert env.tms.writes == [] and env.state(cid) == "confirming"


def test_production_requires_secret(monkeypatch):
    import pytest
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("APP_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        security.fernet()
