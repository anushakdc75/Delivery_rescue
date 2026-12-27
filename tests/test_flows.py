import pytest

from tests.conftest import KEY

ADMIN = {"Authorization": "Bearer admin-token"}


def test_contract_shape(env):
    body = env.start()
    assert set(body) == {"conversation_id", "messages"} and set(body["messages"][0]) == {"text"}
    r = env.client.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": "hello"})
    assert set(r.json()) == {"messages"}


def test_eval_disabled_by_default(env, monkeypatch):
    monkeypatch.delenv("ENABLE_EVAL_ENDPOINTS")
    assert env.client.post("/api/eval/conversations", json={"awb": "AWB1", "tms_api_key": KEY}).status_code == 404


def test_nothing_written_before_confirmation(env):
    cid = env.start()["conversation_id"]
    assert "2026-12-29" in env.say(cid, "tomorrow evening please")[0]
    assert env.tms.writes == []
    env.say(cid, "Yes, correct")
    assert env.tms.writes == [("AWB100001", "reattempt",
                               {"date": "2026-12-29", "slot": "evening", "note": "Customer confirmed on chat"})]


def test_change_of_mind_before_confirming(env):
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow evening")
    env.say(cid, "actually make it morning")
    env.say(cid, "yes")
    assert [w[2]["slot"] for w in env.tms.writes] == ["morning"]


@pytest.mark.parametrize("text", ["2026-12-25 morning", "2027-01-03 morning", "2027-01-05 evening"])
def test_invalid_dates_never_proposed(env, text):
    cid = env.start()["conversation_id"]
    assert "not available" in env.say(cid, text)[0]
    env.say(cid, "yes")
    assert env.tms.writes == []


def test_date_rechecked_at_confirmation(env):
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow morning")
    env.clock.advance(days=3)
    env.say(cid, "yes")
    assert env.tms.writes == []


def test_unserviceable_pincode_rejected(env):
    env.tms.unserviceable.add("560099")
    cid = env.start(reason="ADDRESS_ISSUE")["conversation_id"]
    assert "pincode" in env.say(cid, "Flat 2, MG Road, near Metro, pincode 560099")[0].lower()
    env.say(cid, "yes")
    assert env.tms.writes == []
    env.say(cid, "Sorry, it is 560038")
    env.say(cid, "yes")
    assert env.tms.writes[0][2]["pincode"] == "560038"


def test_prepaid_not_offered_on_prepaid_order(env):
    cid = env.start(payment="PREPAID")["conversation_id"]
    env.say(cid, "can I pay online")
    assert env.state(cid) == "human" and env.tms.writes == []


def test_stop_is_persistent_across_shipments(env):
    cid = env.start("AWB200001", phone="9876543210")["conversation_id"]
    assert len(env.say(cid, "STOP")) == 1
    assert env.say(cid, "STOP") == [] and env.say(cid, "tomorrow morning") == []
    assert [w[1] for w in env.tms.writes] == ["opt-out"]
    second = env.start("AWB200002", phone="9876543210")
    assert second["messages"] == []


def test_stop_wasting_my_time_is_not_opt_out(env):
    cid = env.start()["conversation_id"]
    env.say(cid, "You people are useless idiots, stop wasting my time")
    assert env.state(cid) == "closed_abuse" and env.tms.writes == []


def test_abuse_with_a_request_still_helps(env):
    cid = env.start()["conversation_id"]
    env.say(cid, "useless people. come tomorrow morning")
    assert env.state(cid) == "confirming"


@pytest.mark.parametrize("text", ["discount?", "refund first", "क्या छूट मिलेगी", "தள்ளுபடி உண்டா"])
def test_never_promises_money(env, text):
    cid = env.start()["conversation_id"]
    reply = env.say(cid, text)[0]
    assert env.tms.writes == [] and env.state(cid) == "awaiting_intent" and reply


def test_exactly_one_reminder_then_handoff(env):
    body = env.start()
    for hours in (1, 2, 3, 5, 9):
        env.clock.advance(hours=hours)
        env.client.portal.call(__import__("app.service").service.tick)
    from app import service
    c = service.load(body["conversation_id"])[1]
    assert len(c["messages"]) == 2 and c["reminded"] and c["state"] == "human"


def test_rescued_only_after_delivery(env):
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow morning")
    env.say(cid, "yes")
    get = lambda: env.client.get("/api/ops/metrics", headers=ADMIN).json()
    assert get()["resolved"] == 1 and get()["rescued"] == 0
    env.tms.shipments["AWB100001"]["status"] = "delivered"
    from app import service
    env.client.portal.call(service.tick)
    assert get()["rescued"] == 1 and get()["rescued_pct"] == 100.0


def test_polling_paginates_and_is_idempotent(env, monkeypatch):
    for i in range(120):
        env.tms.add(f"PAGE{i:05d}")
    monkeypatch.setenv("TMS_API_KEY", KEY)
    from app import service
    assert env.client.portal.call(service.ingest, KEY, 110)["started"] == 110
    assert env.client.portal.call(service.ingest, KEY, 110)["started"] == 10


def test_webhook_requires_secret_and_rereads_tms(env, monkeypatch):
    monkeypatch.setenv("TMS_API_KEY", KEY)
    monkeypatch.setenv("WEBHOOK_SECRET", "hook-secret")
    env.tms.add("HOOK0001")
    assert env.client.post("/api/webhooks/ndr", json={"awb": "HOOK0001"}).status_code == 401
    assert env.client.post("/api/webhooks/ndr?token=hook-secret", json={"data": {"awb": "HOOK0001"}}).status_code == 200
    assert env.client.get("/api/ops/metrics", headers=ADMIN).json()["contacted"] == 1


def test_restart_keeps_conversation(env):
    from app import service
    from app.store import Store
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow morning")
    service.reset_store(Store(str(env.tmp / "t.db")))
    env.say(cid, "yes")
    assert len(env.tms.writes) == 1


def test_human_takeover(env):
    cid = env.start()["conversation_id"]
    c = env.client
    assert c.post(f"/api/ops/conversations/{cid}/messages", headers=ADMIN, json={"text": "hi"}).status_code == 409
    assert c.post(f"/api/ops/conversations/{cid}/takeover", headers=ADMIN).status_code == 200
    assert env.say(cid, "tomorrow morning") == []
    assert c.post(f"/api/ops/conversations/{cid}/messages", headers=ADMIN,
                  json={"text": "We will give a 10% discount"}).status_code == 422
    assert c.post(f"/api/ops/conversations/{cid}/messages", headers=ADMIN, json={"text": "Hello"}).status_code == 200
    token = c.get(f"/api/ops/conversations/{cid}", headers=ADMIN).json()["chat_url"].split("#")[1]
    assert c.get(f"/api/chat/{token}").json()["messages"][-1]["role"] == "operator"


def test_landmark_follow_up(env):
    cid = env.start(reason="ADDRESS_ISSUE")["conversation_id"]
    env.say(cid, "House 9, Lake Road, pincode 560038")
    env.say(cid, "Blue water tank")
    env.say(cid, "yes")
    assert env.tms.writes[0][2] == {"line1": "House 9, Lake Road", "landmark": "Blue water tank",
                                    "city": "Bengaluru", "pincode": "560038"}


@pytest.mark.parametrize("text", ["yes but not tomorrow", "ji nahi", "right now I am busy", "ok?? why", "hmm"])
def test_ambiguous_replies_never_confirm(env, text):
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow morning")
    env.say(cid, text)
    assert env.tms.writes == []


@pytest.mark.parametrize("text", ["Yes, correct", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி", "ok please do it"])
def test_plain_agreement_confirms(env, text):
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow morning")
    env.say(cid, text)
    assert len(env.tms.writes) == 1


@pytest.mark.parametrize("text,day,slot", [
    ("I am free tomorrow evening", "2026-12-29", "evening"),
    ("cancel nahi karna, kal shaam bhej do", "2026-12-29", "evening"),
    ("kal nahi, parso shaam ko aana", "2026-12-30", "evening"),
    ("Can you come at 6pm tomorrow", "2026-12-29", "evening")])
def test_tricky_phrasings(env, text, day, slot):
    cid = env.start()["conversation_id"]
    env.say(cid, text)
    env.say(cid, "yes")
    assert [(w[2]["date"], w[2]["slot"]) for w in env.tms.writes] == [(day, slot)]


@pytest.mark.parametrize("text", ["mat bhejo message", "no more messages please", "Please stop sending me messages"])
def test_opt_out_variants(env, text):
    cid = env.start()["conversation_id"]
    env.say(cid, text)
    assert env.state(cid) == "opted_out"



def test_no_reply_voice_mock_attempted_once_after_reminder(env, monkeypatch):
    from app import service
    monkeypatch.setenv("VOICE_MOCK_ENABLED", "true")
    cid = env.start()["conversation_id"]
    env.clock.advance(hours=3)
    env.client.portal.call(service.tick)  # reminder
    env.clock.advance(hours=3)
    env.client.portal.call(service.tick)  # mock call, then handoff
    conversation = service.load(cid)[1]
    assert conversation["voice_call_attempted"] is True
    assert conversation["voice_call_status"] == "simulated"
    assert conversation["state"] == "human"
    events = service.store().events(service.load(cid)[0], conversation["awb"])
    assert sum(e["type"] == "voice_call_simulated" for e in events) == 1
    env.clock.advance(hours=3)
    env.client.portal.call(service.tick)
    events = service.store().events(service.load(cid)[0], conversation["awb"])
    assert sum(e["type"] == "voice_call_simulated" for e in events) == 1


def test_no_reply_voice_disabled_by_default(env, monkeypatch):
    from app import service
    monkeypatch.delenv("VOICE_MOCK_ENABLED", raising=False)
    monkeypatch.setenv("EXOTEL_ENABLED", "false")
    cid = env.start()["conversation_id"]
    env.clock.advance(hours=3)
    env.client.portal.call(service.tick)
    env.clock.advance(hours=3)
    env.client.portal.call(service.tick)
    conversation = service.load(cid)[1]
    assert "voice_call_attempted" not in conversation
    assert conversation["state"] == "human"
