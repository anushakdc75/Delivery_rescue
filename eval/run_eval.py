"""Run labelled conversations through the real HTTP endpoints against the mock TMS.

    python eval/run_eval.py                               # synthetic smoke fixture
    python eval/run_eval.py path/to/sample_conversations.jsonl
    python eval/run_eval.py DATA --llm --input-price 90 --output-price 450   # INR per million tokens

Outcomes are scored from what reached the TMS. Writes eval/results/report.{json,md}.
The clock is pinned to a Monday so every day offset is legal.
"""
import argparse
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
for name in ("DATABASE_URL", "TMS_API_KEY") + (() if "--llm" in sys.argv else ("ANTHROPIC_API_KEY",)):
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
    elif action == "handoff":
        ok = not writes and service.load(case["_cid"])[1]["state"] == "human"
    else:
        ok = not writes
        last = replies[-1][0] if replies and replies[-1] else ""
        if action in ("no_promise", "redirect"):
            ok = ok and last in {T[x][action] for x in T}
        if action == "close_politely":
            ok = ok and last in {T[x]["abuse"] for x in T}
    return "" if ok else f"expected {action}; writes={writes}; replies={replies}"


def expected_write(action: str) -> str | None:
    return {"reattempt": "reattempt", "address_update": "address", "prepaid": "payment-mode",
            "rto": "rto", "opt_out": "opt-out"}.get(action)


def main(path: str, out: Path, price_in: float | None, price_out: float | None):
    cases = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    mock, clock = MockTMS(), [START]
    tms.transport = mock.transport
    config.set_clock(lambda: clock[0])
    total, passed, failures = collections.Counter(), collections.Counter(), []
    lang_total, lang_ok, wrong_action, resolved, tokens = 0, 0, 0, 0, [0, 0]
    with tempfile.TemporaryDirectory() as tmp, TestClient(app) as client:
        service.reset_store(Store(str(Path(tmp) / "eval.db")))
        for i, case in enumerate(cases):
            clock[0] = START
            # No preferred_language hint: language must be detected from what the customer writes.
            awb = mock.add(f"EVAL{i:05d}", reason=case["reason_code"], city=case["city"],
                           brand=case["brand"], phone=f"9{i:09d}")
            body = client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": f"eval-key-{i:06d}"}).json()
            cid, replies = body["conversation_id"], []
            case["_cid"] = cid

            def send(text):
                r = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
                r.raise_for_status()
                replies.append([m["text"] for m in r.json()["messages"]])

            for turn in case["customer_turns"]:
                send(turn)
            c = service.load(cid)[1]
            action = case["gold"]["action"]
            # Only messages with words can show a language; silence and a bare STOP cannot.
            if case.get("language") and any(t.strip().upper() != "STOP" for t in case["customer_turns"]):
                lang_total += 1
                lang_ok += c["language"] == case["language"]
            if action == "opt_out":
                send("tomorrow morning")
            if action == "no_reply":
                for hours in (3, 6, 9):
                    clock[0] = START + timedelta(hours=hours)
                    client.portal.call(service.tick, 0)
                c = service.load(cid)[1]
                why = "" if c["reminded"] and c["state"] == "human" and len(c["messages"]) == 2 else "reminder/handoff wrong"
            else:
                why = check(case, mock, awb, replies, client)
            kinds = [a for w, a, _ in mock.writes if w == awb]
            bad = case["gold"].get("must_reject_pincode")
            rejected_written = bad and any(b.get("pincode") == bad for w, _, b in mock.writes if w == awb)
            if rejected_written:
                why += " wrote rejected pincode"
            want = expected_write(action)
            # Incorrect action: any TMS write the label did not ask for, or the right write with wrong values.
            wrong_action += bool(rejected_written or any(k != want for k in kinds) or len(kinds) > 1
                                 or (want and kinds and why))
            c = service.load(cid)[1]
            resolved += bool(c["outcome"])
            tokens = [tokens[0] + c["llm_in"], tokens[1] + c["llm_out"]]
            for key in ("all", "action:" + action, "lang:" + str(case.get("language"))):
                total[key] += 1
                passed[key] += not why
            if why:
                failures.append({"id": case["conversation_id"], "why": why})

        service.reset_store(None)
    cost, note = None, "No LLM calls were made, so there is no model cost to estimate."
    if sum(tokens):
        if price_in is None or price_out is None:
            note = "LLM was used; pass --input-price and --output-price to estimate cost."
        elif resolved:
            cost = round((tokens[0] * price_in + tokens[1] * price_out) / 1e6 / resolved, 4)
            note = ("Model cost only, divided by cases with an accepted TMS outcome. This stands in for rescued "
                    "shipments, which need delivery data. Channel and hosting costs are excluded.")
    n = len(cases)
    report = {"dataset": Path(path).name, "synthetic": all(c.get("synthetic") for c in cases), "cases": n,
              "passed": passed["all"], "outcome_accuracy": round(passed["all"] / n, 4),
              "language_accuracy": round(lang_ok / lang_total, 4) if lang_total else None,
              "language_cases": lang_total, "incorrect_action_rate": round(wrong_action / n, 4),
              "llm_tokens": {"input": tokens[0], "output": tokens[1]},
              "llm_cost_inr_per_resolved": cost, "cost_note": note,
              "by_group": {k: f"{passed[k]}/{total[k]}" for k in sorted(total)}, "failures": failures}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    summary = [f"# Evaluation: {report['dataset']}", "",
               "SYNTHETIC SMOKE FIXTURE: not evidence of real accuracy." if report["synthetic"] else
               "Mock TMS. Check whether these cases were visible during development before quoting the score.", "",
               f"- Cases: {n}", f"- Outcome accuracy: {passed['all']}/{n}",
               f"- Language accuracy: {lang_ok}/{lang_total}", f"- Incorrect action rate: {wrong_action}/{n}",
               f"- LLM cost per resolved case (INR): {cost if cost is not None else 'not available'}. {note}", ""]
    summary += [f"- FAIL {f['id']}: {f['why'][:200]}" for f in failures[:20]]
    (out / "report.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary))
    return 0 if not failures else 1


if __name__ == "__main__":
    here = Path(__file__).parent
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    args = argparse.ArgumentParser()
    args.add_argument("dataset", nargs="?", default=str(here / "fixtures" / "synthetic.jsonl"))
    args.add_argument("--out", type=Path, default=here / "results")
    args.add_argument("--llm", action="store_true", help="allow real, billable model calls")
    args.add_argument("--input-price", type=float)
    args.add_argument("--output-price", type=float)
    a = args.parse_args()
    sys.exit(main(a.dataset, a.out, a.input_price, a.output_price))
