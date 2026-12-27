"""TMS client: shared rate limit, retries with backoff, pagination, exactly-once writes."""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from .config import env, now, tms_base
from .security import logger, tenant_id
from .store import Conflict, Store

ACTIONS = {"reattempt", "address", "payment-mode", "rto", "opt-out"}


class TMSError(Exception):
    """Read failed, or a write definitely did not happen."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class TMSUncertain(TMSError):
    """A write may or may not have been applied. A human must check; never send a new one."""


def transport() -> httpx.AsyncBaseTransport | None:
    return None  # tests replace this with the in-process mock


def rows_of(data: Any) -> list[dict]:
    if isinstance(data, list):
        return data
    for key in ("items", "data", "ndr", "events", "results"):
        if isinstance(data.get(key), list):
            return data[key]
    return [data] if data.get("awb") else []


def retry_after(value: str | None, default: float = 2.0, cap: float = 30.0) -> float:
    """Retry-After is either seconds or an HTTP date; never crash on it, never wait unbounded."""
    if not value:
        return default
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError):
            return default
    return min(max(seconds, 0.0), cap) if seconds == seconds else default


class TMSClient:
    def __init__(self, key: str, store: Store, max_attempts: int = 5, base_delay: float | None = None):
        self.store, self.tenant = store, tenant_id(key)
        self.max_attempts = max_attempts
        self.base_delay = float(env("TMS_BACKOFF_SECONDS", "0.4")) if base_delay is None else base_delay
        self.client = httpx.AsyncClient(base_url=tms_base(), timeout=float(env("TMS_TIMEOUT_SECONDS", "8")),
                                        transport=transport(),
                                        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()

    async def _slot(self):
        limit = int(env("TMS_RATE_LIMIT_PER_MINUTE", "28"))
        while wait := self.store.take_slot(self.tenant, limit, 60.0):
            await asyncio.sleep(wait)

    async def _backoff(self, attempt: int):
        await asyncio.sleep(min(self.base_delay * 2 ** attempt, 6) * random.uniform(0.7, 1.3))

    async def _send(self, method: str, path: str, **kw) -> httpx.Response:
        await self._slot()
        return await self.client.request(method, path, **kw)

    async def get(self, path: str, params: dict | None = None) -> Any:
        last = "no response"
        for attempt in range(self.max_attempts):
            try:
                r = await self._send("GET", path, params=params)
            except httpx.TransportError as e:
                last = type(e).__name__
            else:
                if r.status_code == 429:
                    await asyncio.sleep(retry_after(r.headers.get("Retry-After")))
                    last = "429"
                    continue
                if r.status_code < 400:
                    try:
                        return r.json()
                    except ValueError:
                        last = "invalid JSON"
                elif r.status_code < 500:
                    raise TMSError(f"TMS rejected read ({r.status_code})", r.status_code)
                else:
                    last = str(r.status_code)
            await self._backoff(attempt)
        raise TMSError(f"TMS read exhausted retries ({last})")

    async def ndr_page(self, page: int, status: str = "open", per_page: int = 50) -> tuple[list[dict], int | None]:
        data = await self.get("/v1/ndr", {"status": status, "page": page, "per_page": per_page})
        return rows_of(data), data.get("next_page") if isinstance(data, dict) else None

    async def all_ndrs(self, status: str = "open") -> list[dict]:
        page, seen, out = 1, set(), []
        while page and page not in seen:
            seen.add(page)
            rows, page = await self.ndr_page(page, status)
            out.extend(rows)
        return out

    async def ndr(self, awb: str) -> dict | None:
        return next((r for r in rows_of(await self.get("/v1/ndr", {"awb": awb})) if r.get("awb") == awb), None)

    async def shipment(self, awb: str) -> dict:
        data = await self.get(f"/v1/shipments/{quote(awb, safe='')}")
        return data.get("shipment", data)

    async def serviceable(self, pincode: str) -> tuple[bool, str]:
        """Returns (serviceable, city). An unrecognised response is an error, never a 'yes'."""
        try:
            data = await self.get(f"/v1/pincodes/{quote(pincode, safe='')}")
        except TMSError as e:
            if e.status in (400, 404, 422):
                return False, ""
            raise
        for key in ("serviceable", "is_serviceable", "deliverable"):
            if key in data:
                return bool(data[key]), str(data.get("city") or "")
        raise TMSError("Unrecognised pincode response")

    @staticmethod
    def applied(shipment: dict, action: str, body: dict) -> bool:
        """Conservative evidence that the write is visible on the shipment. False is always safe."""
        timeline = shipment.get("timeline") or shipment.get("events") or []
        wanted = {"reattempt": ["date", "slot"], "address": ["line1", "pincode"], "payment-mode": ["mode"]}.get(action, [])
        marker = {"reattempt": "reattempt", "address": "address", "payment-mode": "payment",
                  "rto": "rto", "opt-out": "opt"}[action]
        for entry in timeline:
            text = json.dumps(entry, ensure_ascii=False).lower()
            if marker in text and all(str(body[k]).lower() in text for k in wanted):
                return True
        return False

    async def write(self, awb: str, action: str, body: dict, *, scope: str) -> str:
        """Perform one business action exactly once per (shipment, action, NDR attempt).

        The intent is persisted before the first send. Retries reuse its key and body.
        Returns 'written', 'duplicate' or 'reconciled'.
        """
        if action not in ACTIONS:
            raise TMSError("Action not allowed")
        intent_id = f"{awb}:{action}:{scope}"
        canonical = json.dumps([self.tenant, awb, action, scope, body], sort_keys=True, ensure_ascii=False)
        intent = {"awb": awb, "action": action, "body": body, "status": "pending",
                  "key": hashlib.sha256(canonical.encode()).hexdigest(), "created": now().isoformat()}
        fresh = self.store.insert("intent", self.tenant, intent_id, intent)
        intent, version = self.store.get("intent", self.tenant, intent_id)
        if intent["body"] != body and intent["status"] != "failed":
            raise TMSUncertain("A different write of this type already exists for this attempt")
        if not fresh:
            if intent["status"] == "confirmed":
                return "duplicate"
            if intent["status"] == "failed":
                canonical = json.dumps([self.tenant, awb, action, scope, body], sort_keys=True, ensure_ascii=False)
                intent.update(body=body, status="pending", key=hashlib.sha256(canonical.encode()).hexdigest())
            elif self.applied(await self.shipment(awb), action, body):
                self._finish(intent_id, intent, version, "confirmed")
                return "reconciled"

        path = f"/v1/shipments/{quote(awb, safe='')}/{action}"
        ambiguous = not fresh and intent["status"] in {"pending", "unknown"}
        for attempt in range(self.max_attempts):
            try:
                r = await self._send("POST", path, json=intent["body"], headers={"Idempotency-Key": intent["key"]})
            except httpx.ConnectError:
                r = None  # never reached the server
            except httpx.TransportError:
                r, ambiguous = None, True
            if r is not None:
                if r.status_code < 300:
                    self._finish(intent_id, intent, version, "confirmed")
                    return "written"
                if r.status_code == 429:
                    await asyncio.sleep(retry_after(r.headers.get("Retry-After")))
                    continue
                if r.status_code < 500:
                    if ambiguous:
                        break  # an earlier send may have landed; do not call this a failure
                    self._finish(intent_id, intent, version, "failed")
                    raise TMSError(f"TMS rejected the {action} request", r.status_code)
                ambiguous = True
            if ambiguous:
                try:
                    if self.applied(await self.shipment(awb), action, intent["body"]):
                        self._finish(intent_id, intent, version, "confirmed")
                        return "reconciled"
                except TMSError:
                    pass
            await self._backoff(attempt)
        self._finish(intent_id, intent, version, "unknown" if ambiguous else "failed")
        logger().warning("write unresolved action=%s awb=%s ambiguous=%s", action, awb, ambiguous)
        if ambiguous:
            raise TMSUncertain(f"Could not confirm the {action} write")
        raise TMSError(f"TMS unavailable for {action}")

    def _finish(self, intent_id: str, intent: dict, version: int, status: str):
        try:
            self.store.update("intent", self.tenant, intent_id, {**intent, "status": status}, version)
        except Conflict:
            pass  # a concurrent worker recorded the result under the same key
