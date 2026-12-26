"""In-process stand-in for the TMS sandbox, with fault injection.

Request paths and bodies follow the published sandbox docs. RESPONSE shapes are
assumptions; scripts/smoke_live.py checks them against the real sandbox.
"""
from __future__ import annotations

import json
import re

import httpx


class MockTMS:
    def __init__(self):
        self.ndrs, self.shipments, self.seen_keys = {}, {}, {}
        self.writes: list[tuple[str, str, dict]] = []  # effects actually applied
        self.posts: list[tuple[str, str]] = []  # (action, idempotency key) received
        self.faults: list[tuple[str, str]] = []  # (method, kind), consumed in order
        self.unserviceable: set[str] = set()
        self.calls = 0

    def add(self, awb: str, reason="CUSTOMER_NOT_REACHABLE", language=None, payment="COD", city="Bengaluru",
            brand="Plum", phone=None):
        self.ndrs[awb] = {"ndr_id": "NDR" + awb, "awb": awb, "brand": brand, "reason_code": reason, "attempt_no": 1,
                          "payment_mode": payment, "cod_amount": 499,
                          "customer": {"name": "Kavya Rao", "phone": phone or "9" + str(abs(hash(awb)))[:9].zfill(9),
                                       "preferred_language": language},
                          "address": {"line1": "46, Indiranagar", "city": city, "pincode": "560038"}}
        self.shipments[awb] = {"awb": awb, "status": "ndr", "timeline": []}
        return awb

    def transport(self):
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        method, path, query = request.method, request.url.path, request.url.params
        fault = None
        if method == "POST" and "/shipments/" in path:
            self.posts.append((path.rsplit("/", 1)[-1], request.headers.get("Idempotency-Key")))
        if self.faults and self.faults[0][0] == method:
            fault = self.faults.pop(0)[1]
        if fault == "500":
            return httpx.Response(500)
        if fault == "429":
            return httpx.Response(429, headers={"Retry-After": "0"})
        if request.headers.get("Authorization") == "Bearer bad-key-000000":
            return httpx.Response(401)
        response = self.route(method, path, query, request)
        if fault == "lost":  # applied, but the client never hears back
            raise httpx.ReadTimeout("response lost", request=request)
        if fault == "lost500":
            return httpx.Response(502)
        return response

    def route(self, method, path, query, request):
        if path == "/v1/ndr":
            if awb := query.get("awb"):
                return httpx.Response(200, json={"items": [self.ndrs[awb]] if awb in self.ndrs else [], "next_page": None})
            page, size = int(query.get("page", 1)), int(query.get("per_page", 50))
            rows = list(self.ndrs.values())
            more = page * size < len(rows)
            return httpx.Response(200, json={"items": rows[(page - 1) * size:page * size],
                                             "next_page": page + 1 if more else None})
        if m := re.fullmatch(r"/v1/pincodes/(\d+)", path):
            code = m[1]
            return httpx.Response(200, json={"pincode": code, "serviceable": len(code) == 6 and code not in self.unserviceable})
        if m := re.fullmatch(r"/v1/shipments/([^/]+)(?:/([a-z-]+))?", path):
            awb, action = m[1], m[2]
            if awb not in self.shipments:
                return httpx.Response(404)
            if method == "GET":
                return httpx.Response(200, json=self.shipments[awb])
            key = request.headers.get("Idempotency-Key")
            if key and key in self.seen_keys:
                return httpx.Response(200, json=self.seen_keys[key])
            body = json.loads(request.content or b"{}")
            self.writes.append((awb, action, body))
            self.shipments[awb]["timeline"].append({"type": action, **body})
            if key:
                self.seen_keys[key] = {"ok": True}
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)
