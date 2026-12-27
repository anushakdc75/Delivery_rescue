"""HTTP surface. The two /api/eval routes keep the assessment's exact contract."""
from __future__ import annotations

import asyncio
import hmac
import json
import statistics
import uuid
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import service
from .config import ROOT, env, flag
from .nlu import PROMISE
from .security import is_admin, logger, mask_text, tenant_id, digest
from .store import Conflict
from .tms import TMSClient, TMSError
from .telegram import telegram_enabled, send_telegram_message, telegram_deep_link
from .whatsapp import whatsapp_enabled, send_text as send_whatsapp_text, normalize_phone
from xml.sax.saxutils import escape as xml_escape
from twilio.request_validator import RequestValidator


@asynccontextmanager
async def lifespan(app: FastAPI):
    async def loop():
        while True:
            await asyncio.sleep(60)
            try:
                if env("TMS_API_KEY"):
                    await service.ingest(env("TMS_API_KEY"), int(env("INGEST_BATCH", "5")))
                await service.tick()
            except Exception as e:  # keep the scheduler alive
                logger().error("scheduler error: %s", type(e).__name__)

    service.store()
    task = None if env("VERCEL") or flag("DISABLE_SCHEDULER") else asyncio.create_task(loop())
    yield
    if task:
        task.cancel()


app = FastAPI(title="Dellivery Rescue", version="2.0.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


@app.middleware("http")
async def secure_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                             "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"})
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # The default response echoes the submitted values, which can include a TMS key or an address.
    return JSONResponse({"detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}, status_code=422)


@app.exception_handler(service.NotFound)
async def not_found(request, exc):
    return _json(404, "Not found")


@app.exception_handler(TMSError)
async def tms_failed(request, exc):
    return _json(502, "TMS unavailable or rejected the request")


@app.exception_handler(Conflict)
async def conflicted(request, exc):
    return _json(409, "Conversation changed concurrently; retry")


def _json(status: int, detail: str):
    return JSONResponse({"detail": detail}, status_code=status)


class Start(BaseModel):
    awb: str = Field(min_length=4, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    tms_api_key: str = Field(min_length=8, max_length=300, pattern=r"^[!-~]+$")


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class Ingest(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


def eval_enabled():
    if not flag("ENABLE_EVAL_ENDPOINTS"):
        raise HTTPException(404)


def replies(texts: list[str]) -> list[dict]:
    return [{"text": t} for t in texts]


@app.post("/api/eval/conversations", dependencies=[Depends(eval_enabled)])
async def eval_start(body: Start):
    c, first = await service.start(body.tms_api_key, body.awb)
    return {"conversation_id": c["id"], "messages": replies(first)}


@app.post("/api/eval/conversations/{conversation_id}/messages", dependencies=[Depends(eval_enabled)])
async def eval_message(conversation_id: str, body: Text):
    return {"messages": replies(await service.customer_message(conversation_id, body.text))}


# ---- customer web chat: the unguessable token is the credential ----
def chat_cid(token: str) -> str:
    found = service.store().get("chat", "", token)
    if not found:
        raise HTTPException(404)
    return found[0]["cid"]


@app.get("/api/chat/{token}")
async def chat_history(token: str):
    _, c, _ = service.load(chat_cid(token))
    return {"brand": c["brand"], "awb": c["awb"], "messages": c["messages"]}


@app.post("/api/chat/{token}")
async def chat_send(token: str, body: Text):
    return {"messages": replies(await service.customer_message(chat_cid(token), body.text))}


# ---- operations console ----
async def operator(authorization: str = Header(default="")) -> dict:
    """Admin token sees every tenant. A TMS key sees only its own tenant."""
    token = authorization.removeprefix("Bearer ").strip()
    if not token or not token.isascii():
        raise HTTPException(401, "Sign in required")
    if is_admin(token):
        return {"tenant": None, "who": "admin", "key": env("TMS_API_KEY")}
    tenant = tenant_id(token)
    if not service.store().get("operator", tenant, "verified"):
        try:  # a TMS key is only a login if the TMS itself accepts it
            async with TMSClient(token, service.store(), max_attempts=3) as tms:
                await tms.ndr_page(1, per_page=1)
        except TMSError as e:
            raise HTTPException(401 if e.status in (401, 403) else 502, "Could not verify this key")
        service.store().put("operator", tenant, "verified", {"at": "ok"})
    return {"tenant": tenant, "who": f"tenant:{tenant[:8]}", "key": token}


def owned(cid: str, op: dict) -> tuple[str, dict]:
    tenant, c, _ = service.load(cid)
    if op["tenant"] not in (None, tenant):
        raise HTTPException(404, "Not found")
    return tenant, c


def audit(tenant: str, awb: str, op: dict, action: str):
    service.store().event(tenant, awb, "audit", actor=op["who"], action=action)


def row(c: dict) -> dict:
    keys = ("id", "awb", "brand", "reason", "language", "state", "needs_human", "outcome", "reminded",
            "delivery_verified", "created_at", "resolved_at")
    return {k: c[k] for k in keys}


@app.get("/api/ops/conversations")
async def ops_list(state: str = "", reason: str = "", language: str = "", brand: str = "", q: str = "",
                   needs_human: bool = False, offset: int = 0, limit: int = 50, op: dict = Depends(operator)):
    rows = [row(c) for _, _, c in service.store().list("conv", op["tenant"])]
    brands = sorted({r["brand"] for r in rows if r["brand"]})
    for name, value in (("state", state), ("reason", reason), ("language", language), ("brand", brand)):
        if value:
            rows = [r for r in rows if r[name] == value]
    if q:
        rows = [r for r in rows if q.lower() in r["awb"].lower()]
    if needs_human:
        rows = [r for r in rows if r["needs_human"]]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    offset, limit = max(offset, 0), max(1, min(limit, 200))
    return {"total": len(rows), "brands": brands, "items": rows[offset:offset + limit]}


@app.get("/api/ops/conversations/{cid}")
async def ops_view(cid: str, op: dict = Depends(operator)):
    tenant, c = owned(cid, op)
    audit(tenant, c["awb"], op, "view_conversation")
    return {**row(c), "messages": c["messages"], "chat_url": f"/chat#{c['chat_token']}",
            "telegram_url": telegram_deep_link(c["chat_token"]), "whatsapp_status": c.get("whatsapp_invitation_status"), "timeline": service.store().events(tenant, c["awb"])}


@app.post("/api/ops/conversations/{cid}/takeover")
async def takeover(cid: str, op: dict = Depends(operator)):
    tenant, c = owned(cid, op)
    if c["state"] == "opted_out" or service.is_opted_out(tenant, c):
        raise HTTPException(409, "Customer opted out")
    async with service.lock_for(cid):
        service.change(cid, lambda t, x: x.update(state="human", needs_human=True, pending=None))
    audit(tenant, c["awb"], op, "takeover")
    return {"state": "human"}


@app.post("/api/ops/conversations/{cid}/release")
async def release(cid: str, op: dict = Depends(operator)):
    tenant, c = owned(cid, op)
    if service.is_opted_out(tenant, c):
        raise HTTPException(409, "Customer opted out")
    if c["state"] != "human":
        raise HTTPException(409, "Not under human takeover")
    async with service.lock_for(cid):
        service.change(cid, lambda t, x: x.update(state="awaiting_intent", needs_human=False, strikes=0))
    audit(tenant, c["awb"], op, "release")
    return {"state": "awaiting_intent"}


@app.post("/api/ops/conversations/{cid}/messages")
async def ops_send(cid: str, body: Text, op: dict = Depends(operator)):
    tenant, c = owned(cid, op)
    if service.is_opted_out(tenant, c):
        raise HTTPException(409, "Customer opted out")
    if c["state"] != "human":
        raise HTTPException(409, "Take over the conversation first")
    if PROMISE.search(body.text):
        raise HTTPException(422, "Messages may not mention refunds, discounts or free delivery")
    async with service.lock_for(cid):
        service.change(cid, lambda t, x: x["messages"].append(service.message("operator", body.text)))
    audit(tenant, c["awb"], op, "operator_message")
    return {"sent": True}


@app.get("/api/ops/shipments/{awb}/timeline")
async def ops_timeline(awb: str, op: dict = Depends(operator)):
    tenants = [op["tenant"]] if op["tenant"] else sorted({t for t, _, c in service.store().list("conv") if c["awb"] == awb})
    return {"awb": awb, "events": [e for t in tenants for e in service.store().events(t, awb)]}


@app.post("/api/ops/ingest")
async def ops_ingest(body: Ingest, op: dict = Depends(operator)):
    if not op["key"]:
        raise HTTPException(409, "Set TMS_API_KEY or sign in with a TMS key to poll NDRs")
    return await service.ingest(op["key"], body.limit)


@app.post("/api/ops/diagnostics/database")
async def database_roundtrip(op: dict = Depends(operator)):
    """Admin-only write/read/delete probe; never creates a shipment or customer record."""
    if op["who"] != "admin":
        raise HTTPException(403, "Admin access required")
    s = service.store()
    tenant, probe_id = "__diagnostic__", str(uuid.uuid4())
    payload = {"probe": probe_id, "purpose": "database_roundtrip"}
    try:
        written = s.insert("diagnostic", tenant, probe_id, payload)
        if not written:
            raise HTTPException(503, "Could not create diagnostic record")
        found = s.get("diagnostic", tenant, probe_id)
        if not found or found[0] != payload:
            raise HTTPException(503, "Database read-back did not match")
        return {"status": "ok", "write": True, "read_back": True, "cleanup": "attempted"}
    finally:
        s.delete("diagnostic", tenant, probe_id)


@app.get("/api/ops/metrics")
async def metrics(op: dict = Depends(operator)):
    cs = [c for _, _, c in service.store().list("conv", op["tenant"])]
    contacted = [c for c in cs if c["messages"]]
    resolved = [c for c in cs if c["outcome"]]
    rescued = sum(c["delivery_verified"] for c in cs)
    times = [(datetime.fromisoformat(c["resolved_at"]) - datetime.fromisoformat(c["created_at"])).total_seconds()
             for c in resolved]
    tokens_in, tokens_out = sum(c["llm_in"] for c in cs), sum(c["llm_out"] for c in cs)
    price_in, price_out = env("LLM_INR_PER_MTOK_INPUT"), env("LLM_INR_PER_MTOK_OUTPUT")
    cost = 0.0 if not tokens_in else (
        (tokens_in * float(price_in) + tokens_out * float(price_out)) / 1e6 if price_in and price_out else None)
    outcomes: dict = {}
    for c in resolved:
        outcomes[c["outcome"]["type"]] = outcomes.get(c["outcome"]["type"], 0) + 1
    return {"contacted": len(contacted),
            "replied": sum(any(m["role"] == "customer" for m in c["messages"]) for c in cs),
            "resolved": len(resolved), "outcomes": outcomes, "rescued": rescued,
            "rescued_pct": round(100 * rescued / len(contacted), 1) if contacted else 0.0,
            "needs_human": sum(c["needs_human"] for c in cs),
            "opted_out": sum(c["state"] == "opted_out" for c in cs),
            "median_seconds_to_resolve": round(statistics.median(times), 1) if times else None,
            "llm_cost_inr": cost,
            "llm_cost_per_rescued_inr": round(cost / rescued, 4) if rescued and cost is not None else None}


# ---- Telegram customer channel ----
@app.post("/api/webhooks/telegram")
async def telegram_webhook(request: Request):
    if not telegram_enabled():
        raise HTTPException(404, "Telegram channel is not configured")
    expected = env("TELEGRAM_WEBHOOK_SECRET")
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not expected or not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(401, "Invalid Telegram webhook credential")
    try:
        update = await request.json()
        update_id = str(update["update_id"])
        msg = update.get("message") or update.get("edited_message") or {}
        chat_id = str(msg.get("chat", {}).get("id", ""))
        text_in = str(msg.get("text") or "").strip()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Invalid Telegram update")
    if not chat_id or not text_in:
        return {"ok": True}
    store = service.store()
    if not store.insert("telegram_update", "", update_id, {"chat_id": chat_id}):
        return {"ok": True, "duplicate": True}
    try:
        if text_in.startswith("/start"):
            parts = text_in.split(maxsplit=1)
            token = parts[1].strip() if len(parts) == 2 else ""
            if token:
                found = store.get("chat", "", token)
                if not found:
                    await send_telegram_message(chat_id, "This delivery link is invalid or expired. Please contact Dellivery support.")
                    return {"ok": True}
                cid = found[0]["cid"]
                tenant, conversation, _ = service.load(cid)
                if conversation["state"] == "opted_out" or service.is_opted_out(tenant, conversation):
                    await send_telegram_message(chat_id, "You have opted out of delivery messages. We will not contact you here.")
                    return {"ok": True}
                store.put("telegram_chat", "", chat_id, {"cid": cid})
                store.event(tenant, conversation["awb"], "telegram_channel_connected")
                greeting = [x["text"] for x in conversation["messages"] if x["role"] == "agent"][:1]
                for reply in greeting or ["Hello! I can help resolve your delivery."]:
                    await send_telegram_message(chat_id, reply)
                return {"ok": True}
            await send_telegram_message(chat_id, "Open the unique Telegram link shared in your Dellivery delivery message to connect.")
            return {"ok": True}
        mapping = store.get("telegram_chat", "", chat_id)
        if not mapping:
            await send_telegram_message(chat_id, "Please open your unique Dellivery Telegram link first using /start.")
            return {"ok": True}
        cid = mapping[0]["cid"]
        tenant, conversation, _ = service.load(cid)
        if conversation["state"] == "opted_out":
            await send_telegram_message(chat_id, "You have opted out. We will not send further delivery messages.")
            return {"ok": True}
        for reply in await service.customer_message(cid, text_in):
            await send_telegram_message(chat_id, reply)
    except Exception as exc:
        logger().error("Telegram update failed: %s", type(exc).__name__)
        raise HTTPException(502, "Telegram message processing failed")
    return {"ok": True}

# ---- WhatsApp Cloud API customer channel ----
@app.get("/api/webhooks/whatsapp")
async def whatsapp_verify(request: Request):
    if not whatsapp_enabled():
        raise HTTPException(404, "WhatsApp channel is not configured")
    params = request.query_params
    if (params.get("hub.mode") == "subscribe" and
        hmac.compare_digest(params.get("hub.verify_token", ""), env("WHATSAPP_VERIFY_TOKEN"))):
        return Response(params.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(403, "WhatsApp webhook verification failed")


@app.post("/api/webhooks/whatsapp")
async def whatsapp_webhook(request: Request):
    if not whatsapp_enabled():
        raise HTTPException(404, "WhatsApp channel is not configured")
    raw = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")
    secret = env("WHATSAPP_APP_SECRET")
    expected = "sha256=" + hmac.new(secret.encode(), raw, "sha256").hexdigest() if secret else ""
    if not secret or not hmac.compare_digest(signature, expected):
        raise HTTPException(401, "Invalid WhatsApp webhook signature")
    try:
        payload = json.loads(raw)
        messages, statuses = [], []
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value") or {}
                messages.extend(value.get("messages") or [])
                statuses.extend(value.get("statuses") or [])
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid WhatsApp webhook payload")

    store = service.store()
    for status in statuses:
        message_id = str(status.get("id") or "")
        state = str(status.get("status") or "")
        recipient = normalize_phone(status.get("recipient_id") or "")
        if message_id and state:
            store.put("whatsapp_delivery_status", "", message_id,
                      {"status": state, "recipient": recipient, "timestamp": str(status.get("timestamp") or "")})

    for incoming in messages:
        sender = normalize_phone(incoming.get("from", ""))
        text_in = str((incoming.get("text") or {}).get("body") or "").strip()
        message_id = str(incoming.get("id") or "")
        if not sender or not text_in or not message_id:
            continue

        # A failed message can be retried. Concurrent processing is not acknowledged:
        # Meta receives 503 and can retry instead of the message being silently lost.
        record = store.get("whatsapp_update", "", message_id)
        if record and record[0].get("status") == "processed":
            continue
        if record and record[0].get("status") in ("processing", "sending"):
            raise HTTPException(503, "WhatsApp message is already being processed")
        if record and record[0].get("status") == "reply_pending":
            pass  # Agent work is durable; retry only the outbound reply.
        elif record:
            data, version = record
            data.update(status="processing", from_number=sender)
            store.update("whatsapp_update", "", message_id, data, version)
        elif not store.insert("whatsapp_update", "", message_id,
                              {"status": "processing", "from_number": sender}):
            latest = store.get("whatsapp_update", "", message_id)
            if latest and latest[0].get("status") == "processed":
                continue
            raise HTTPException(503, "WhatsApp message processing is already claimed")

        try:
            latest = store.get("whatsapp_update", "", message_id)
            if latest and latest[0].get("status") == "reply_pending":
                replies_out = latest[0].get("replies", [])
            else:
                mapping = store.get("whatsapp_contact", "", digest(sender, "whatsapp"))
                replies_out = []
                if mapping:
                    cid = mapping[0]["cid"]
                    tenant, conversation, _ = service.load(cid)
                    if conversation.get("state") != "opted_out" and not service.is_opted_out(tenant, conversation):
                        replies_out = await service.customer_message(cid, text_in)
                latest = store.get("whatsapp_update", "", message_id)
                if latest:
                    data, version = latest
                    data.update(status="reply_pending", replies=replies_out)
                    store.update("whatsapp_update", "", message_id, data, version)
            latest = store.get("whatsapp_update", "", message_id)
            if latest:
                data, version = latest
                data.update(status="sending")
                store.update("whatsapp_update", "", message_id, data, version)
            for reply in replies_out:
                await send_whatsapp_text(sender, reply)
            latest = store.get("whatsapp_update", "", message_id)
            if latest:
                data, version = latest
                data.update(status="processed")
                store.update("whatsapp_update", "", message_id, data, version)
        except Exception as exc:
            latest = store.get("whatsapp_update", "", message_id)
            if latest and latest[0].get("status") != "processed":
                data, version = latest
                data.update(status="reply_pending" if "replies" in data else "failed",
                            error=type(exc).__name__)
                store.update("whatsapp_update", "", message_id, data, version)
            logger().error("WhatsApp message failed: %s", type(exc).__name__)
            raise HTTPException(502, "WhatsApp message processing failed")
    return {"ok": True}


# ---- Twilio speech-enabled outbound voice callbacks ----
async def twilio_request_is_valid(request: Request) -> bool:
    """Validate Twilio's signature against the exact configured public callback URL."""
    auth_token = env("TWILIO_AUTH_TOKEN")
    signature = request.headers.get("X-Twilio-Signature", "")
    base_url = env("APP_BASE_URL").rstrip("/")
    if not auth_token or not signature or not base_url.startswith("https://"):
        return False
    url = f"{base_url}{request.url.path}"
    if request.url.query:
        url += f"?{request.url.query}"
    form = await request.form() if request.method == "POST" else {}
    return RequestValidator(auth_token).validate(url, dict(form), signature)


def voice_language(c: dict) -> str:
    return {"hi": "hi-IN", "ta": "ta-IN", "hinglish": "hi-IN"}.get(c.get("language"), "en-IN")

def voice_gather_xml(cid: str, c: dict, spoken: list[str] | None = None) -> str:
    action = f"{env('APP_BASE_URL').rstrip('/')}/api/voice/respond/{cid}"
    parts = ["<?xml version=\"1.0\" encoding=\"UTF-8\"?>", "<Response>"]
    for line in (spoken or []):
        parts.append(f"<Say language=\"{voice_language(c)}\">{xml_escape(line)}</Say>")
    if c.get("state") in ("resolved", "opted_out", "human"):
        parts.append("<Hangup/>")
    else:
        parts.append(f"<Gather input=\"speech\" action=\"{xml_escape(action)}\" method=\"POST\" language=\"{voice_language(c)}\" speechTimeout=\"auto\" timeout=\"7\" actionOnEmptyResult=\"true\"><Say language=\"{voice_language(c)}\">Please tell me how we can help with your delivery.</Say></Gather>")
        parts.append("<Hangup/>")
    parts.append("</Response>")
    return "".join(parts)

@app.api_route("/api/voice/twiml/{cid}", methods=["GET", "POST"])
async def twilio_voice_start(cid: str, request: Request):
    if not flag("TWILIO_VOICE_ENABLED") or not await twilio_request_is_valid(request):
        raise HTTPException(403, "Invalid Twilio webhook signature")
    tenant, c, _ = service.load(cid)
    if c.get("state") == "opted_out" or service.is_opted_out(tenant, c):
        return Response("<?xml version=\"1.0\"?><Response><Hangup/></Response>", media_type="application/xml")
    greeting = [m["text"] for m in c["messages"] if m["role"] == "agent"][:1]
    opening = "Hello, this is Dellivery calling about your delivery. "
    return Response(voice_gather_xml(cid, c, [opening] + greeting), media_type="application/xml")

@app.post("/api/voice/respond/{cid}")
async def twilio_voice_reply(cid: str, request: Request):
    if not flag("TWILIO_VOICE_ENABLED") or not await twilio_request_is_valid(request):
        raise HTTPException(403, "Invalid Twilio webhook signature")
    fields = await request.form()
    said = str(fields.get("SpeechResult") or "").strip()
    tenant, c, _ = service.load(cid)
    if c.get("state") == "opted_out" or service.is_opted_out(tenant, c):
        return Response("<?xml version=\"1.0\"?><Response><Say>We will not contact you again.</Say><Hangup/></Response>", media_type="application/xml")
    if not said:
        return Response(voice_gather_xml(cid, c, ["Sorry, I did not hear that."]), media_type="application/xml")
    replies_out = await service.customer_message(cid, said)
    _, updated, _ = service.load(cid)
    return Response(voice_gather_xml(cid, updated, replies_out), media_type="application/xml")

# ---- clearly labelled provider-free demo simulation ----
@app.post("/api/demo/simulate")
async def demo_simulate(op: dict = Depends(operator)):
    if op["who"] != "admin":
        raise HTTPException(403, "Admin access required")
    # Synthetic records only: this endpoint never calls Meta, Twilio, Exotel or the TMS.
    return {
        "mode": "SIMULATED DEMO — no real customer contacted; no provider API called; no TMS write performed",
        "whatsapp": {
            "status": "SIMULATED_DELIVERED", "awb": "DEMO-WA-1001", "customer": "Demo Customer A",
            "messages": [
                {"role": "agent", "text": "Hello! Your COD delivery could not be completed. Would you like to reschedule?", "channel": "WhatsApp (simulated)"},
                {"role": "customer", "text": "Yes, tomorrow afternoon please.", "channel": "WhatsApp (simulated)"},
                {"role": "agent", "text": "I can arrange tomorrow afternoon. Please confirm this delivery slot.", "channel": "WhatsApp (simulated)"},
                {"role": "customer", "text": "Confirmed.", "channel": "WhatsApp (simulated)"},
                {"role": "agent", "text": "Your request is confirmed in this demo. The real TMS write is intentionally skipped.", "channel": "WhatsApp (simulated)"}
            ],
            "events": ["Synthetic NDR created", "Approved-template invitation simulated", "Customer reply simulated", "Slot confirmation simulated", "TMS write-back skipped in demo"]
        },
        "voice": {
            "status": "SIMULATED_CALL_COMPLETED", "awb": "DEMO-VC-2002", "customer": "Demo Customer B",
            "transcript": [
                {"speaker": "agent", "text": "Hello, this is Dellivery calling about your delivery. Is now a good time?"},
                {"speaker": "customer", "text": "Yes. I was not at home earlier."},
                {"speaker": "agent", "text": "Would you like to reschedule for tomorrow?"},
                {"speaker": "customer", "text": "Yes, tomorrow morning."},
                {"speaker": "agent", "text": "Thank you. Your request has been captured in this simulation. No real call or TMS update was made."}
            ],
            "events": ["Synthetic no-reply NDR created", "Outbound call simulated", "Speech-to-text transcript simulated", "Agent response simulated", "Call completion simulated"]
        },
        "guardrails": ["No real phone number used", "No external provider request", "No customer PII", "No TMS mutation", "No effect on production metrics"]
    }

# ---- ingress: TMS webhook and scheduler ----
@app.post("/api/webhooks/ndr")
async def webhook(request: Request, token: str = ""):
    secret, key = env("WEBHOOK_SECRET"), env("TMS_API_KEY")
    given = token or request.headers.get("X-Webhook-Secret", "")
    if not secret or not hmac.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(401, "Invalid webhook credential")
    if not key:
        raise HTTPException(503, "TMS_API_KEY is not configured")
    try:
        payload = await request.json()
        for name in ("data", "ndr", "event"):
            if isinstance(payload.get(name), dict):
                payload = payload[name]
        awb = Start(awb=str(payload["awb"]), tms_api_key=key).awb
    except (ValueError, KeyError, AttributeError, json.JSONDecodeError):
        raise HTTPException(400, "Payload has no valid awb")
    await service.start(key, awb)  # re-read from the TMS; the payload is not trusted
    return {"accepted": True}


@app.api_route("/api/internal/tick", methods=["GET", "POST"])
async def run_tick(authorization: str = Header(default="")):
    secret = env("CRON_SECRET")
    if not secret or not hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401)
    done = await service.tick()  # reminders must not depend on NDR polling
    if env("TMS_API_KEY"):
        try:
            done.update(await service.ingest(env("TMS_API_KEY"), int(env("INGEST_BATCH", "5"))))
        except TMSError as e:
            logger().error("ndr polling failed: status %s", e.status)
            done["ingest_error"] = e.status or "unavailable"
    return done


@app.get("/health")
async def health():
    service.store().get("ref", "", "health")
    return {"status": "ok", "service": "dellivery-rescue", "eval_endpoints": flag("ENABLE_EVAL_ENDPOINTS")}


@app.get("/")
async def console():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/chat")
async def chat_page():
    return FileResponse(ROOT / "web" / "chat.html")
