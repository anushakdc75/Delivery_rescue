"""Typed policy: the only code path that may ask the TMS client to write."""
from __future__ import annotations

from datetime import date, timedelta

from . import llm, nlu
from .brands import FORMAL, brand_config
from .config import now
from .copy import T
from .tms import TMSClient, TMSError, TMSUncertain

CLOSED = {"resolved", "closed_abuse", "opted_out"}
SILENT = {"human", "closed_abuse"}
SLOT_END = {"morning": 12, "afternoon": 17, "evening": 21}
OUTCOMES = {"reattempt": "reattempt_scheduled", "address": "address_updated",
            "prepaid": "prepaid_requested", "rto": "rto_confirmed"}
REASONS = {"CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED", "FUTURE_DELIVERY_REQUESTED"}


def say(c: dict, key: str, **values) -> str:
    return T[c["language"]][key].format(**values)


def greeting(c: dict) -> str:
    reason = c["reason"] if c["reason"] in REASONS else "OTHER"
    cfg = brand_config(c["brand"])
    ask_key = f"a_{reason}" if reason != "OTHER" else "ask_day"
    if reason == "COD_NOT_READY" and "prepaid" not in cfg["allowed_actions"]:
        ask_key = "ask_day"  # never advertise an action the brand has switched off
    text = say(c, "hello", name=(c["name"].split() or [""])[0], brand=c["brand"], awb=c["awb"],
               reason=say(c, f"r_{reason}"), ask=say(c, ask_key))
    text = text.replace("  ", " ").replace(" ,", ",")
    if cfg["tone"] == "formal":
        plain, formal = (s.split(" {")[0] for s in FORMAL[c["language"]])
        text = text.replace(plain, formal, 1)
    signoff = cfg.get("wording", {}).get(c["language"], {}).get("signoff")
    return f"{text}\n{signoff}" if signoff else text


def day_allowed(day: date, slot: str | None) -> bool:
    today = now().date()
    if not today <= day <= today + timedelta(days=3) or day.weekday() == 6:
        return False
    return not (slot and day == today and now().hour >= SLOT_END[slot])


class Turn:
    """One customer message applied to one conversation."""

    def __init__(self, c: dict, tms: TMSClient, store):
        self.c, self.tms, self.store = c, tms, store

    def log(self, type: str, **data):
        self.store.event(self.tms.tenant, self.c["awb"], type, **data)

    def handoff(self, why: str, key: str = "human") -> list[str]:
        self.c.update(state="human", needs_human=True, pending=None)
        self.log("handoff_to_ops", why=why)
        return [say(self.c, key)]

    async def opt_out(self) -> list[str]:
        if self.c["state"] == "opted_out":
            return []
        c = self.c
        c.update(state="opted_out", pending=None)
        # Suppress locally first, so a TMS outage can never cause another message.
        self.store.put("optout", self.tms.tenant, c["contact_hash"], {"at": now().isoformat()})
        try:
            await self.tms.write(c["awb"], "opt-out", {}, scope="consent")
            self.log("tms_write", action="opt-out", result="confirmed")
        except TMSError:
            c["needs_human"] = True
            c["optout_pending"] = True
            self.log("tms_write", action="opt-out", result="pending_retry")
        return [say(c, "stop")]

    async def run(self, text: str) -> list[str]:
        c = self.c
        p = nlu.parse(text, now().date())
        lang = nlu.language(text)
        if lang and lang in brand_config(c["brand"])["languages"]:
            c["language"] = lang
        if p.stop:
            return await self.opt_out()
        if c["state"] == "opted_out" or c["state"] in SILENT:
            return []
        if c["state"] == "resolved":
            c["needs_human"] = True
            self.log("message_after_close")
            return [say(c, "closed")]
        if p.abuse and not p.actionable:
            c.update(state="closed_abuse", needs_human=True, pending=None)
            self.log("closed_abusive")
            return [say(c, "abuse")]
        if p.paid:
            return self.handoff("customer_says_already_paid")
        if p.promise:
            c["pending"] = None
            c["state"] = "awaiting_intent"
            self.log("promise_refused")
            return [say(c, "no_promise")]

        if p.special and not p.address and c["state"] != "awaiting_address":
            # The TMS has no delivery-instruction field, so do not book and silently drop the request.
            return self.handoff("delivery_instruction_needs_ops")
        if p.later and not p.day:
            c.update(pending=None, day=None, slot=None, state="awaiting_day")
            c["later_count"] = c.get("later_count", 0) + 1
            if c["later_count"] >= 2:
                return self.handoff("wants_delivery_outside_window")
            return [say(c, "bad_day")]

        pending = c.get("pending")
        if pending:
            changed = p.address or p.day or p.slot or (p.rto and pending["action"] != "rto") \
                or (p.prepaid and pending["action"] != "prepaid")
            if not changed:
                if nlu.is_confirmation(text):
                    return await self.execute()
                if p.no:
                    c.update(pending=None, state="awaiting_intent")
                    return [say(c, "unclear_no")]
                return self.confirm_again()
            c["pending"] = None

        if p.rto:
            return self.propose("rto", {"reason": "Customer declined on chat"})
        if p.prepaid:
            if c["payment_mode"] != "COD":
                return self.handoff("prepaid_requested_for_non_cod")
            return self.propose("prepaid", {"mode": "prepaid"})
        partial = c.get("partial")
        if p.address or (partial and nlu.PIN.search(text)) or c["state"] == "awaiting_address" and not (p.day or p.slot):
            return await self.address(text)
        if p.day or (p.slot and c.get("day")) or (p.slot and c["state"] in {"awaiting_intent", "awaiting_day"}):
            if p.day and not (p.slot or p.cue or c["state"] in {"awaiting_day", "awaiting_intent"} and len(text.split()) <= 3):
                return await self.unknown(text)
            return self.schedule(p.day, p.slot)
        if p.no and len(text.split()) <= 3:
            return self.propose("rto", {"reason": "Customer declined on chat"})
        if p.yes or text.strip().lower() in {"address", "change address"}:
            if "address" in text.lower() or c["reason"] == "ADDRESS_ISSUE":
                c["state"] = "awaiting_address"
                return [say(c, "ask_address")]
            c["state"] = "awaiting_day"
            return [say(c, "ask_day")]
        return await self.unknown(text)

    async def unknown(self, text: str) -> list[str]:
        c = self.c
        out, used_in, used_out = await llm.classify(text, (c["name"],))
        c["llm_in"] += used_in
        c["llm_out"] += used_out
        intent = out.get("intent")
        if intent == "rto":
            return self.propose("rto", {"reason": "Customer declined on chat"})
        if intent == "prepaid" and c["payment_mode"] == "COD":
            return self.propose("prepaid", {"mode": "prepaid"})
        if intent == "address":
            c["state"] = "awaiting_address"
            return [say(c, "ask_address")]
        if intent == "reattempt":
            offset = out.get("day_offset")
            day = None if offset is None else now().date() + timedelta(days=offset)
            return self.schedule(day, out.get("slot"))
        c["strikes"] += 1
        if c["strikes"] >= 3:
            return self.handoff("not_understood")
        return [say(c, "redirect")]

    def schedule(self, day: date | None, slot: str | None) -> list[str]:
        c = self.c
        if c.get("pin_rejected"):
            c["pin_strikes"] += 1
            if c["pin_strikes"] >= 3:
                return self.handoff("pincode_not_corrected")
            c["state"] = "awaiting_address"
            return [say(c, "bad_pin")]
        day = day or (date.fromisoformat(c["day"]) if c.get("day") else None)
        slot = slot or c.get("slot")
        if day and not day_allowed(day, slot):
            c.update(day=None, slot=None, state="awaiting_day")
            return [say(c, "bad_day")]
        c.update(day=day.isoformat() if day else None, slot=slot)
        if not day:
            c["state"] = "awaiting_day"
            return [say(c, "ask_day")]
        if not slot:
            c["state"] = "awaiting_day"
            return [say(c, "ask_slot", date=c["day"])]
        return self.propose("reattempt", {"date": c["day"], "slot": slot, "note": "Customer confirmed on chat"})

    async def address(self, text: str) -> list[str]:
        c = self.c
        new = nlu.parse_address(text)
        old = c.get("partial") or {}
        # A short correction such as "Sorry, it is 400021" only replaces the pincode.
        if old and new["pincode"] and len(text.split()) <= 6:
            new = {"line1": "", "landmark": "", "pincode": new["pincode"]}
        # A follow-up without a house number never replaces a street address we already hold.
        if old.get("line1") and not any(ch.isdigit() for ch in new["line1"]):
            reply = new["line1"]
            new["line1"] = ""
            if c.get("asked_landmark") and reply and not nlu.YES.search(reply) and not nlu.NO.search(reply):
                new["landmark"] = new["landmark"] or reply
        merged = {k: new[k] or old.get(k, "") for k in ("line1", "landmark", "pincode")}
        c["partial"], c["state"] = merged, "awaiting_address"
        if not merged["line1"]:
            return [say(c, "ask_address")]
        if not any(ch.isdigit() for ch in merged["line1"]):
            merged["line1"] = ""
            return [say(c, "need_house")]
        if not merged["pincode"]:
            return [say(c, "ask_address")]
        ok, city = False, ""
        if len(merged["pincode"]) == 6 and merged["pincode"][0] != "0":
            try:
                ok, city = await self.tms.serviceable(merged["pincode"])
            except TMSError:
                return self.handoff("pincode_check_unavailable")
        if not ok:
            merged["pincode"] = ""
            c.update(pin_rejected=True, pending=None, day=None, slot=None)
            c["pin_strikes"] += 1
            self.log("pincode_rejected")
            return self.handoff("pincode_rejected_repeatedly") if c["pin_strikes"] >= 3 else [say(c, "bad_pin")]
        c["pin_rejected"] = False
        if not merged["landmark"] and not c.get("asked_landmark"):
            c["asked_landmark"] = True
            return [say(c, "need_landmark")]
        if not merged["landmark"]:
            return [say(c, "need_landmark")]
        city = city or c["city"]
        line1 = ", ".join(x for x in merged["line1"].split(", ") if x.lower() != city.lower())
        return self.propose("address", {"line1": line1, "landmark": merged["landmark"], "city": city,
                                        "pincode": merged["pincode"]})

    def propose(self, action: str, body: dict) -> list[str]:
        c = self.c
        if action not in brand_config(c["brand"])["allowed_actions"]:
            return self.handoff(f"{action}_not_allowed_for_brand")
        c.update(state="confirming", pending={"action": action, "body": body}, strikes=0)
        return self.confirm_again()

    def confirm_again(self) -> list[str]:
        c = self.c
        action, body = c["pending"]["action"], c["pending"]["body"]
        values = dict(body)
        if "slot" in values:
            values["slot"] = say(c, f"slot_{values['slot']}")
        return [say(c, f"c_{action}", **values)]

    async def execute(self) -> list[str]:
        c = self.c
        action, body = c["pending"]["action"], c["pending"]["body"]
        if action == "reattempt" and not day_allowed(date.fromisoformat(body["date"]), body["slot"]):
            c.update(pending=None, day=None, slot=None, state="awaiting_day")
            return [say(c, "bad_day")]
        tms_action = "payment-mode" if action == "prepaid" else action
        try:
            status = str((await self.tms.shipment(c["awb"])).get("status", "")).lower()
            if status == "delivered" or status.startswith(("rto", "cancel")):
                return self.handoff("shipment_already_final")
            result = await self.tms.write(c["awb"], tms_action, body, scope=c["ndr_id"])
        except TMSUncertain:
            self.log("tms_write", action=tms_action, result="unconfirmed")
            return self.handoff("write_unconfirmed", "uncertain")
        except TMSError as e:
            self.log("tms_write", action=tms_action, result="not_applied", status=e.status)
            if action == "address" and e.status in (400, 422):
                c.update(pending=None, state="awaiting_address")
                c["partial"]["pincode"] = ""
                return [say(c, "bad_pin")]
            if e.status and e.status < 500:
                return self.handoff("tms_rejected_write")
            return [say(c, "retry")]
        self.log("tms_write", action=tms_action, result=result)
        values = dict(body)
        if "slot" in values:
            values["slot"] = say(c, f"slot_{values['slot']}")
        c.update(state="resolved", pending=None, resolved_at=now().isoformat(),
                 outcome={"type": OUTCOMES[action], **({k: body[k] for k in ("date", "slot") if k in body}),
                          **({"pincode": body["pincode"]} if action == "address" else {})})
        self.log("outcome", outcome=OUTCOMES[action])
        return [say(c, f"d_{action}", **values)]
