"""Conversation lifecycle: create, message, remind, verify delivery, ingest and voice handoff."""
from __future__ import annotations

import asyncio
import secrets
import uuid
from datetime import datetime, timedelta
from weakref import WeakValueDictionary

from . import agent
from .brands import brand_config
from .config import env, now
from .security import digest, logger, tenant_id
from .store import Conflict, Store
from .tms import TMSClient, TMSError
from .voice import place_no_reply_call, voice_enabled
from .sms import send_chat_link, sms_enabled
from .whatsapp import send_template_invitation, whatsapp_enabled, normalize_phone

_store: Store | None = None
_locks: WeakValueDictionary = WeakValueDictionary()
LANGS = {"en": "en", "hi": "hi", "ta": "ta", "hinglish": "hinglish"}


class NotFound(Exception):
    pass


def store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store


def reset_store(value: Store | None = None):
    global _store
    previous = _store
    _store = value
    if previous is not None and previous is not value:
        previous.close()


def lock_for(cid: str) -> asyncio.Lock:
    lock = _locks.get(cid)
    if lock is None:
        _locks[cid] = lock = asyncio.Lock()
    return lock


def reminder_delay() -> timedelta:
    return timedelta(minutes=float(env("REMINDER_AFTER_MINUTES", "120")))


def message(role: str, text: str) -> dict:
    return {"role": role, "text": text, "at": now().isoformat()}


def load(cid: str) -> tuple[str, dict, int]:
    ref = store().get("ref", "", cid)
    if not ref:
        raise NotFound
    tenant = ref[0]["tenant"]
    data, version = store().get("conv", tenant, cid)
    return tenant, data, version


async def create(key: str, ndr: dict) -> tuple[dict, list[str]]:
    """One conversation per NDR. Calling again returns the existing one and sends nothing new."""
    s, tenant = store(), tenant_id(key)
    awb = str(ndr["awb"])
    ndr_id = str(ndr.get("ndr_id") or f"{awb}-{ndr.get('attempt_no', 1)}")
    cid = str(uuid.uuid4())
    if not s.insert("by_ndr", tenant, ndr_id, {"cid": cid}):
        cid = s.get("by_ndr", tenant, ndr_id)[0]["cid"]
        found = s.get("conv", tenant, cid)
        if found:
            c = found[0]
            first = [m["text"] for m in c["messages"][:1] if m["role"] == "agent"]
            return c, [] if c["state"] == "opted_out" else first
    customer, address = ndr.get("customer") or {}, ndr.get("address") or {}
    brand = str(ndr.get("brand") or "")
    lang = LANGS.get(str(customer.get("preferred_language") or "").lower(), "en")
    allowed = brand_config(brand)["languages"]
    if lang not in allowed:
        lang = "en" if "en" in allowed else allowed[0]
    contact = digest(str(customer.get("phone") or awb), "contact")
    c = {"id": cid, "chat_token": secrets.token_urlsafe(24), "awb": awb, "ndr_id": ndr_id, "brand": brand,
         "reason": str(ndr.get("reason_code") or "OTHER").upper(), "name": str(customer.get("name") or ""),
         "contact_hash": contact, "customer_phone": str(customer.get("phone") or ""), "city": str(address.get("city") or ""),
         "payment_mode": str(ndr.get("payment_mode") or "").upper(), "tms_key": key, "language": lang,
         "state": "awaiting_intent", "messages": [], "pending": None, "partial": None, "day": None, "slot": None,
         "strikes": 0, "pin_strikes": 0, "reminded": False, "needs_human": False, "outcome": None,
         "delivery_verified": False, "verified_at": None, "created_at": now().isoformat(), "resolved_at": None,
         "due_at": (now() + reminder_delay()).isoformat(), "llm_in": 0, "llm_out": 0}
    first = []
    if s.get("optout", tenant, contact):
        c["state"] = "opted_out"
    else:
        first = [agent.greeting(c)]
        c["messages"] = [message("agent", first[0])]
    s.insert("conv", tenant, cid, c)
    s.insert("ref", "", cid, {"tenant": tenant})
    s.insert("chat", "", c["chat_token"], {"cid": cid})
    if c.get("customer_phone") and not s.get("optout", tenant, contact):
        s.put("whatsapp_contact", "", digest(normalize_phone(c["customer_phone"]), "whatsapp"), {"cid": cid, "tenant": tenant})
    s.event(tenant, awb, "conversation_started" if first else "suppressed_opted_out",
            reason=c["reason"], conversation=cid)
    if first and c.get("customer_phone") and sms_enabled() and not whatsapp_enabled() and not s.get("optout", tenant, contact):
        c["sms_invitation_status"] = "pending"
        _, c, version = load(cid)
        s.update("conv", tenant, cid, c, version)
        base = env("APP_BASE_URL").rstrip("/")
        link = f"{base}/chat#{c['chat_token']}"
        sms_result = await send_chat_link(c["customer_phone"], link)
        _, c, version = load(cid)
        c["sms_invitation_status"] = sms_result["status"]
        c["sms_invitation_attempted"] = True
        s.update("conv", tenant, cid, c, version)
        s.event(tenant, awb, "chat_link_sms_" + sms_result["status"],
                provider=sms_result.get("provider", "exotel"), reason=sms_result.get("reason", ""))
    if first and c.get("customer_phone") and whatsapp_enabled() and not s.get("optout", tenant, contact):
        base = env("APP_BASE_URL").rstrip("/")
        wa_result = await send_template_invitation(c["customer_phone"], f"{base}/chat#{c['chat_token']}")
        _, c, version = load(cid)
        c["whatsapp_invitation_status"] = wa_result["status"]
        c["whatsapp_invitation_attempted"] = True
        s.update("conv", tenant, cid, c, version)
        s.event(tenant, awb, "whatsapp_invitation_" + wa_result["status"],
                provider="whatsapp", reason=wa_result.get("reason", ""))

    return c, first


async def start(key: str, awb: str) -> tuple[dict, list[str]]:
    async with TMSClient(key, store()) as tms:
        ndr = await tms.ndr(awb)
    if not ndr:
        raise NotFound
    return await create(key, ndr)


async def customer_message(cid: str, text: str) -> list[str]:
    async with lock_for(cid):
        tenant, c, version = load(cid)
        store().event(tenant, c["awb"], "customer_message")
        c["messages"].append(message("customer", text))
        c["due_at"] = (now() + reminder_delay()).isoformat()
        # Persist receipt first: a crash mid-write must not lose the message.
        version = store().update("conv", tenant, cid, c, version)
        if c["state"] != "opted_out" and is_opted_out(tenant, c):
            # STOP sent in another shipment's chat covers this one too.
            c.update(state="opted_out", pending=None)
            store().event(tenant, c["awb"], "suppressed_opted_out")
        async with TMSClient(c["tms_key"], store()) as tms:
            replies = await agent.Turn(c, tms, store()).run(text)
        for reply in replies:
            c["messages"].append(message("agent", reply))
            store().event(tenant, c["awb"], "agent_message", state=c["state"])
        store().update("conv", tenant, cid, c, version)
        return replies


def is_opted_out(tenant: str, c: dict) -> bool:
    return bool(store().get("optout", tenant, c["contact_hash"]))


def change(cid: str, edit) -> dict:
    tenant, c, version = load(cid)
    edit(tenant, c)
    store().update("conv", tenant, cid, c, version)
    return c


async def ingest(key: str, limit: int = 20) -> dict:
    """Poll open NDRs page by page and open conversations for ones not seen before."""
    started, page, tenant = 0, 1, tenant_id(key)
    async with TMSClient(key, store()) as tms:
        while page and started < limit:
            rows, page = await tms.ndr_page(page)
            for ndr in rows:
                ndr_id = str(ndr.get("ndr_id") or f"{ndr['awb']}-{ndr.get('attempt_no', 1)}")
                if started >= limit:
                    break
                if not store().get("by_ndr", tenant, ndr_id):
                    await create(key, ndr)
                    started += 1
    return {"started": started}


async def tick(verify_limit: int = 5) -> dict:
    """Idempotent housekeeping: one reminder, then handoff; retry opt-outs; verify deliveries."""
    s, done = store(), {"reminded": 0, "handed_off": 0, "verified_delivered": 0, "optouts_retried": 0}
    for tenant, cid, c in s.list("conv"):
        try:
            async with lock_for(cid):
                _, c, version = load(cid)
                open_ = c["state"] in {"awaiting_intent", "awaiting_day", "awaiting_address", "confirming"}
                if open_ and datetime.fromisoformat(c["due_at"]) <= now():
                    if s.get("optout", tenant, c["contact_hash"]):
                        c["state"] = "opted_out"
                    elif not c["reminded"]:
                        c["reminded"] = True
                        c["messages"].append(message("agent", agent.say(c, "reminder", awb=c["awb"])))
                        c["due_at"] = (now() + reminder_delay()).isoformat()
                        s.update("conv", tenant, cid, c, version)  # claim before reporting
                        s.event(tenant, c["awb"], "reminder_sent")
                        done["reminded"] += 1
                        continue
                    else:
                        # Claim the single attempt before invoking the provider so
                        # overlapping scheduler runs cannot place duplicate calls.
                        if voice_enabled() and not c.get("voice_call_attempted") and c["state"] != "opted_out":
                            c["voice_call_attempted"] = True
                            c["voice_call_status"] = "pending"
                            version = s.update("conv", tenant, cid, c, version)
                            result = await place_no_reply_call(c)
                            c["voice_call_status"] = result["status"]
                            s.event(tenant, c["awb"], "voice_call_" + result["status"],
                                    provider=result.get("provider", "none"),
                                    reason=result.get("reason", ""))
                            version = load(cid)[2]
                            if result.get("provider") == "twilio" and result.get("status") == "queued":
                                # Keep the agent state open while the live speech call is in progress.
                                c["due_at"] = (now() + timedelta(minutes=15)).isoformat()
                                s.update("conv", tenant, cid, c, load(cid)[2])
                                continue
                        c.update(state="human", needs_human=True, pending=None)
                        s.event(tenant, c["awb"], "handoff_to_ops", why="no_reply_after_reminder")
                        done["handed_off"] += 1
                    s.update("conv", tenant, cid, c, version)
                    continue
                if c.get("optout_pending"):
                    async with TMSClient(c["tms_key"], s) as tms:
                        await tms.write(c["awb"], "opt-out", {}, scope="consent")
                    c["optout_pending"] = False
                    s.update("conv", tenant, cid, c, version)
                    done["optouts_retried"] += 1
                    continue
                due = not c["verified_at"] or now() - datetime.fromisoformat(c["verified_at"]) > timedelta(hours=1)
                if (verify_limit and due and c["state"] == "resolved" and not c["delivery_verified"]
                        and c["outcome"]["type"] != "rto_confirmed"):
                    verify_limit -= 1
                    async with TMSClient(c["tms_key"], s) as tms:
                        status = str((await tms.shipment(c["awb"])).get("status", "")).lower()
                    c["verified_at"] = now().isoformat()
                    if status == "delivered":
                        c["delivery_verified"] = True
                        s.event(tenant, c["awb"], "delivery_verified")
                        done["verified_delivered"] += 1
                    s.update("conv", tenant, cid, c, version)
        except (TMSError, Conflict) as e:
            logger().warning("tick skipped one conversation: %s", type(e).__name__)
    return done
