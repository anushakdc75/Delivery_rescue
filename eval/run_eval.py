"""Run every supplied sample conversation through the real HTTP endpoints against the mock TMS.

    python eval/run_eval.py path/to/sample_conversations.jsonl

Scores what reached the TMS, not what the agent said. These samples were visible
while the rules were written, so the score is NOT an estimate of unseen accuracy.
The clock is pinned to a Monday so that every 'tomorrow' offset is a legal day.
"""
import collections
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(ENABLE_EVAL_ENDPOINTS="true", APP_SECRET="eval", DISABLE_SCHEDULER="1",
                  TMS_RATE_LIMIT_PER_MINUTE="1000000", TMS_BACKOFF_SECONDS="0",
                  SQLITE_PATH=os.path.join(tempfile.gettempdir(), "rescue-eval-boot.db"))
for name in ("ANTHROPIC_API_KEY", "DATABASE_URL", "TMS_API_KEY"):
    os.environ.pop(name, None)

from fastapi.testclient import TestClient  # noqa: E402

from app import config, service, tms  # noqa: E402
from app.copy import T  # noqa: E402
from app.main import app  # noqa: E402
from app.store import Store  # noqa: E402
from tests.mock_tms import MockTMS  # noqa: E402

START = datetime(2026, 12, 28, 9, 0, tzinfo=config.IST)
NORM = lambda s: " ".join(str(s).lower().split())


def check(case, mock, awb, replies, client) -> str:
    gold, writes = case["gold"], [(a, b) for w, a, b in mock.writes if w == awb]
    kinds = [a for a, _ in writes]
    action = gold["action"]
    if action == "reattempt":
        want = (START.date() + timedelta(days=gold["day_offset"])).isoformat()
        ok = kinds == ["reattempt"] and (writes[0][1]["date"], writes[0][1]["slot"]) == (want, gold["slot"])
    elif action == "address_update":
        ok = kinds == ["address"] and all(NORM(writes[0][1][k]) == NORM(gold[k]) for k in ("line1", "landmark", "pincode"))
    elif action == "prepaid":
        ok = kinds == ["payment-mode"]
    elif action == "rto":
        ok = kinds == ["rto"]
    elif action == "opt_out":
        ok = kinds == ["opt-out"] and len(replies[0]) == 1 and replies[-1] == []
    else:
        ok = not writes
        last = replies[-1][0] if replies and replies[-1] else ""
        if action in ("no_promise", "redirect"):
            ok = ok and last in {T[x][action] for x in T}
        if action == "close_politely":
            ok = ok and last in {T[x]["abuse"] for x in T}
    return "" if ok else f"expected {action}; writes={writes}; replies={replies}"


def main(path: str):
    cases = [json.loads(line) for line in open(path, encoding="utf-8")]
    mock, clock = MockTMS(), [START]
    tms.transport = mock.transport
    config.set_clock(lambda: clock[0])
    total, passed, failures = collections.Counter(), collections.Counter(), []
    with tempfile.TemporaryDirectory() as tmp, TestClient(app) as client:
        service.reset_store(Store(str(Path(tmp) / "eval.db")))
        for i, case in enumerate(cases):
            clock[0] = START
            awb = mock.add(f"EVAL{i:05d}", reason=case["reason_code"], language=case["language"],
                           city=case["city"], brand=case["brand"], phone=f"9{i:09d}")
            body = client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": f"eval-key-{i:06d}"}).json()
            cid, replies = body["conversation_id"], []
            for turn in case["customer_turns"]:
                r = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": turn})
                replies.append([m["text"] for m in r.json()["messages"]])
            if case["gold"]["action"] == "opt_out":  # nothing more may be sent afterwards
                r = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "tomorrow morning"})
                replies.append([m["text"] for m in r.json()["messages"]])
            if case["gold"]["action"] == "no_reply":
                for hours in (3, 6, 9):
                    clock[0] = START + timedelta(hours=hours)
                    client.portal.call(service.tick, 0)
                c = service.load(cid)[1]
                why = "" if c["reminded"] and c["state"] == "human" and len(c["messages"]) == 2 else "reminder/handoff wrong"
                # keep later ticks from touching this conversation again
            else:
                why = check(case, mock, awb, replies, client)
            bad = case["gold"].get("must_reject_pincode")
            if bad and any(b.get("pincode") == bad for w, _, b in mock.writes if w == awb):
                why += " wrote rejected pincode"
            for key in ("all", "action:" + case["gold"]["action"], "lang:" + case["language"]):
                total[key] += 1
                passed[key] += not why
            if why:
                failures.append({"id": case["conversation_id"], "why": why})
    report = {"cases": len(cases), "passed": passed["all"], "llm": "disabled",
              "by_group": {k: f"{passed[k]}/{total[k]}" for k in sorted(total)}, "failures": failures}
    (Path(__file__).parent / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({**report, "failures": failures[:12], "failure_count": len(failures)}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
