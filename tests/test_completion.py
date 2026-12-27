"""Regressions for assessment gaps: safety, edge intents, languages, brands, TMS limits."""
import asyncio
import json
import re

import pytest

from app import brands, security, service, tms
from app.tms import TMSClient, TMSError, retry_after
from tests.conftest import KEY

ADMIN = {"Authorization": "Bearer admin-token"}
REASONS = ["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED", "FUTURE_DELIVERY_REQUESTED"]


# ---- STOP and safety
def test_stop_covers_other_shipments_of_the_same_customer(env):
    a = env.start("STOPA001", phone="9000000001")["conversation_id"]
    b = env.start("STOPB001", phone="9000000001")["conversation_id"]
    env.say(b, "tomorrow evening")  # a write is waiting for confirmation
    env.say(a, "STOP")
    assert env.say(b, "yes") == []
    assert [w[1] for w in env.tms.writes] == ["opt-out"]
    for path, body in (("takeover", None), ("messages", {"text": "hello"}), ("release", None)):
        r = env.client.post(f"/api/ops/conversations/{b}/{path}", headers=ADMIN, json=body)
        assert r.status_code == 409


def test_validation_errors_do_not_echo_input(env):
    r = env.client.post("/api/eval/conversations", json={"awb": "!!", "tms_api_key": "super-secret-key-1"})
    assert r.status_code == 422 and "!!" not in r.text and "secret" not in r.text


def test_landmark_text_is_withheld_from_the_model():
    for text in ("near SBI ATM opposite temple", "SBI ATM के पास", "SBI ATM அருகில்"):
        assert security.mask_text(text) == "[ADDRESS WITHHELD]"


def test_operator_logs_redact_pii(caplog):
    record = __import__("logging").LogRecord("rescue", 20, "", 0, "call %s at %s", ("9876543210", "a@b.com"), None)
    security.RedactingFilter().filter(record)
    assert record.getMessage() == "call [PHONE] at [EMAIL]"


# ---- intents that must not be turned into a made-up success
@pytest.mark.parametrize("text", ["deliver to my office tomorrow evening", "leave it with the security guard",
                                  "पड़ोसी को दे देना", "I already paid online", "मैंने पैसे दे दिए",
                                  "already paid, give refund"])
def test_unsupported_requests_go_to_a_person(env, text):
    cid = env.start()["conversation_id"]
    env.say(cid, text)
    assert env.state(cid) == "human" and env.tms.writes == []


@pytest.mark.parametrize("text", ["next week", "अगले हफ्ते", "அடுத்த வாரம்", "agle hafte"])
def test_next_week_offers_the_window_then_escalates(env, text):
    cid = env.start()["conversation_id"]
    env.say(cid, text)
    assert env.state(cid) == "awaiting_day"
    env.say(cid, text)
    assert env.state(cid) == "human" and env.tms.writes == []


def test_office_road_inside_an_address_is_not_an_instruction(env):
    cid = env.start(reason="ADDRESS_ISSUE")["conversation_id"]
    env.say(cid, "House 4, Post Office Road, near Metro, pincode 560038")
    assert env.state(cid) == "confirming"


def test_rejected_pincode_blocks_address_and_reschedule(env):
    env.tms.unserviceable.add("560099")
    cid = env.start(reason="ADDRESS_ISSUE")["conversation_id"]
    env.say(cid, "House 4, MG Road, near Metro, pincode 560099")
    env.say(cid, "just come tomorrow evening")
    env.say(cid, "yes")
    assert env.tms.writes == []
    env.say(cid, "560038")
    env.say(cid, "yes")
    assert [w[1] for w in env.tms.writes] == ["address"]


def test_change_of_mind_after_confirmation_is_flagged_not_rewritten(env):
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow evening")
    env.say(cid, "yes")
    env.say(cid, "actually cancel it")
    assert [w[1] for w in env.tms.writes] == ["reattempt"]
    assert service.load(cid)[1]["needs_human"]


# ---- every reason, every language
ALLOWED_LATIN = {"STOP", "YES", "NO", "PREPAID", "Kavya", "Plum"}


@pytest.mark.parametrize("reason", REASONS)
@pytest.mark.parametrize("language,script", [("hi", r"[\u0900-\u097F]"), ("ta", r"[\u0B80-\u0BFF]")])
def test_greeting_uses_native_script(env, reason, language, script):
    text = env.start(language=language, reason=reason)["messages"][0]["text"]
    assert re.search(script, text)
    assert set(re.findall(r"[A-Za-z]+", text.replace("AWB100001", ""))) <= ALLOWED_LATIN


@pytest.mark.parametrize("language", ["en", "hi", "hinglish", "ta"])
def test_each_reason_has_its_own_greeting(env, language):
    seen = {env.start(f"RSN{language[:2]}{i:03d}", language=language, reason=r)["messages"][0]["text"]
            .replace(f"RSN{language[:2]}{i:03d}", "") for i, r in enumerate(REASONS)}
    assert len(seen) == len(REASONS)


# ---- per-brand configuration (two mock brands)
BASE = {"allowed_actions": ["reattempt", "address", "prepaid", "rto"], "languages": ["en", "hi", "hinglish", "ta"],
        "tone": "friendly"}


@pytest.fixture
def two_brands(monkeypatch, tmp_path):
    path = tmp_path / "brands.json"
    path.write_text(json.dumps({"default": BASE, "brands": {
        "Alpha": {"tone": "formal", "wording": {"en": {"signoff": "Team Alpha"}}},
        "Beta": {"languages": ["hi"], "allowed_actions": ["reattempt"]},
        "Broken": {"tone": "sarcastic"}}}), encoding="utf-8")
    monkeypatch.setattr(brands, "PATH", path)


def test_brand_tone_wording_languages_and_actions(env, two_brands):
    alpha = env.start("ALPHA001", brand="Alpha")
    text = alpha["messages"][0]["text"]
    assert text.startswith("Dear Kavya") and text.endswith("Team Alpha")
    beta = env.start("BETA0001", brand="Beta", reason="COD_NOT_READY")
    assert re.search(r"[\u0900-\u097F]", beta["messages"][0]["text"]) and "PREPAID" not in beta["messages"][0]["text"]
    env.say(beta["conversation_id"], "can I pay online")
    assert env.state(beta["conversation_id"]) == "human" and env.tms.writes == []


def test_invalid_brand_only_hands_over(env, two_brands):
    cid = env.start("BROKEN01", brand="Broken")["conversation_id"]
    env.say(cid, "tomorrow evening")
    assert env.state(cid) == "human" and env.tms.writes == []


@pytest.mark.parametrize("bad", [{"tone": "rude"}, {"languages": []}, {"languages": ["fr"]},
                                 {"allowed_actions": ["delete"]}, {"surprise": 1},
                                 {"wording": {"en": {"signoff": "Free delivery for you"}}},
                                 {"wording": {"en": {"signoff": "{name}"}}}])
def test_invalid_configuration_is_rejected(bad):
    with pytest.raises(brands.ConfigError):
        brands.validate({**BASE, **bad}, "x")


def test_shipped_brand_file_is_valid():
    assert brands.load(json.loads(brands.PATH.read_text(encoding="utf-8")))[2] == []


def test_console_filters_by_brand(env):
    env.start("FILTER01", brand="Plum")
    env.start("FILTER02", brand="boAt")
    data = env.client.get("/api/ops/conversations?brand=boAt", headers=ADMIN).json()
    assert data["total"] == 1 and data["brands"] == ["Plum", "boAt"]


# ---- TMS limits
def test_retry_after_parsing():
    assert retry_after("7") == 7 and retry_after("999") == 30 and retry_after(None) == 2
    assert retry_after("garbage") == 2 and retry_after("Wed, 01 Jan 2020 00:00:00 GMT") == 0


def run(env, fn):
    async def go():
        async with TMSClient(KEY, service.store()) as client:
            return await fn(client)
    return env.client.portal.call(go)


def test_backoff_grows_exponentially_and_retries_stop(env, monkeypatch):
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setenv("TMS_BACKOFF_SECONDS", "1")
    monkeypatch.setattr(tms.random, "uniform", lambda a, b: 1.0)
    monkeypatch.setattr(tms.asyncio, "sleep", fake_sleep)
    env.tms.faults = [("GET", "500")] * 10
    before = env.tms.calls
    with pytest.raises(TMSError):
        run(env, lambda c: c.get("/v1/ndr"))
    assert env.tms.calls - before == 5 and delays == [1, 2, 4, 6, 6]


def test_write_stays_bounded_under_429_and_reports_not_applied(env):
    env.tms.add("LIMIT001")
    env.tms.faults = [("POST", "429")] * 5
    with pytest.raises(TMSError):
        run(env, lambda c: c.write("LIMIT001", "reattempt", {"date": "2026-12-29", "slot": "morning"}, scope="n"))
    assert env.tms.writes == [] and len(env.tms.posts) == 5


def test_pagination_returns_every_row_once(env):
    for i in range(130):
        env.tms.add(f"MANY{i:04d}")
    rows = run(env, lambda c: c.all_ndrs())
    assert len(rows) == 130 == len({r["awb"] for r in rows})

def test_reminder_tick_survives_tms_poll_error(env, monkeypatch):
    cid = env.start()["conversation_id"]
    env.clock.advance(hours=3)
    monkeypatch.setenv("CRON_SECRET", "cron-secret")
    monkeypatch.setenv("TMS_API_KEY", "bad-key-000000")
    response = env.client.post("/api/internal/tick", headers={"Authorization": "Bearer cron-secret"})
    assert response.status_code == 200
    assert response.json()["reminded"] == 1
    assert response.json()["ingest_error"] == 401
