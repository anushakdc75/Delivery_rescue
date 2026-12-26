"""Verify the integration against the REAL sandbox (and optionally your deployment).

    python scripts/smoke_live.py
    python scripts/smoke_live.py --app-url https://your-app.vercel.app

Creates a throwaway sandbox tenant and test NDRs. Prints response SHAPES only.
Exit code is non-zero if any check fails. Run it before trusting the deployment.
"""
import argparse
import asyncio
import os
import sys
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("APP_SECRET", "smoke-" + uuid.uuid4().hex)

from app.config import now, tms_base  # noqa: E402
from app.store import Store  # noqa: E402
from app.tms import TMSClient, rows_of  # noqa: E402

failures = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{info}]" if info else ""))
    if not ok:
        failures.append(name)


def shape(data):
    if isinstance(data, dict):
        return {k: shape(v) for k, v in data.items()}
    if isinstance(data, list):
        return [shape(data[0])] if data else []
    return type(data).__name__


def working_day(offset=1):
    day = now().date() + timedelta(days=offset)
    return (day + timedelta(days=1) if day.weekday() == 6 else day).isoformat()


def key_of(body):
    for name in ("api_key", "apiKey", "key", "token"):
        if body.get(name):
            return body[name]
    nested = body.get("tenant") or body.get("data")
    return key_of(nested) if isinstance(nested, dict) else None


async def new_ndr(http, key, reason):
    r = await http.post("/v1/sandbox/ndr", headers={"Authorization": f"Bearer {key}"},
                        json={"reason_code": reason, "language": "en", "customer_name": "Smoke Test"})
    body = r.json()
    print("create-ndr", r.status_code, shape(body))
    for item in (body, body.get("ndr"), body.get("data"), body.get("event")):
        if isinstance(item, dict) and item.get("awb"):
            return item["awb"]


async def main(app_url):
    async with httpx.AsyncClient(base_url=tms_base(), timeout=30) as http:
        for _ in range(5):
            r = await http.post("/v1/sandbox/tenants", json={"name": "smoke-" + uuid.uuid4().hex[:6]})
            if r.status_code < 500:
                break
        key = key_of(r.json())
        check("create sandbox key", bool(key), shape(r.json()))
        if not key:
            return
        store = Store(str(Path(tempfile.mkdtemp()) / "smoke.db"))
        async with TMSClient(key, store) as t:
            page = await t.get("/v1/ndr", {"status": "open", "page": 1, "per_page": 50})
            print("ndr page shape", shape(page))
            check("list NDRs", len(rows_of(page)) == 50)
            check("pagination has next_page", bool(page.get("next_page")))
            ok, city = await t.serviceable("560038")
            check("pincode response understood", isinstance(ok, bool), f"serviceable={ok}")
            awb = await new_ndr(http, key, "CUSTOMER_NOT_REACHABLE")
            check("create test NDR", bool(awb))
            check("lookup by awb", bool(await t.ndr(awb)))
            body = {"date": working_day(), "slot": "evening", "note": "smoke"}
            check("reattempt write", await t.write(awb, "reattempt", body, scope="smoke") == "written")
            shipment = await t.shipment(awb)
            print("shipment shape", shape(shipment))
            check("reconciliation recognises the write on the timeline", t.applied(shipment, "reattempt", body),
                  "if this fails, adjust TMSClient.applied to the shape above")
            intent = store.get("intent", t.tenant, f"{awb}:reattempt:smoke")[0]
            before = len(shipment.get("timeline") or shipment.get("events") or [])
            await t.client.post(f"/v1/shipments/{awb}/reattempt", json=body, headers={"Idempotency-Key": intent["key"]})
            after = await t.shipment(awb)
            check("same Idempotency-Key does not add a second event",
                  len(after.get("timeline") or after.get("events") or []) == before)
        if app_url:
            awb = await new_ndr(http, key, "FUTURE_DELIVERY_REQUESTED")
            async with httpx.AsyncClient(base_url=app_url.rstrip("/"), timeout=90) as app:
                r = await app.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
                check("deployed: start conversation", r.status_code == 200, r.status_code)
                cid = r.json()["conversation_id"]
                for text in ("tomorrow evening please", "Yes, correct"):
                    r = await app.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
                    check(f"deployed: message '{text}'", r.status_code == 200 and bool(r.json()["messages"]))
                check("deployed: confirmation is a success", "Done" in r.json()["messages"][0]["text"])
                async with TMSClient(key, store) as t:
                    check("deployed: write visible in TMS",
                          t.applied(await t.shipment(awb), "reattempt", {"date": working_day(), "slot": "evening"}))


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--app-url", default="")
    try:
        asyncio.run(main(args.parse_args().app_url))
    except Exception as e:  # report, do not hide
        check("smoke run completed", False, f"{type(e).__name__}: {e}")
    print(f"\n{len(failures)} failed")
    sys.exit(1 if failures else 0)
