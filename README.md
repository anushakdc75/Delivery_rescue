# Dellivery Rescue

A multilingual NDR recovery agent. It reads failed-delivery events from the TMS, talks to the customer on a web chat in English, Hindi, Hinglish or Tamil, writes the confirmed outcome back exactly once, and gives the NDR desk a console with takeover.

**Status:** tested against an in-process mock TMS and PostgreSQL. **Not yet verified against the live sandbox or deployed.** See [Unfinished](#unfinished).

## Quick start (no network or keys needed)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/dev_mock.py      # http://127.0.0.1:8000, token dev-admin
python -m pytest -q
```

## Evaluator API

Enable with `ENABLE_EVAL_ENDPOINTS=true`.

- `POST /api/eval/conversations` with `{"awb","tms_api_key"}` returns `{"conversation_id","messages":[{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` with `{"text"}` returns `{"messages":[{"text"}]}` after any TMS write has finished

One conversation exists per NDR: starting it again returns the same id. An opted-out customer gets `messages: []`.

## How a conversation works

1. Greeting that matches the failure reason, in the customer's preferred language.
2. Collect a day and slot, a corrected address (house number, landmark, serviceable pincode), prepaid, or return.
3. Read it back. **Nothing is written until the customer clearly agrees.** STOP is the only exception.
4. Write once, confirm, and log it on the shipment timeline.
5. No reply: one reminder, then hand to the desk. Abuse: close politely, no write.

## Sample evaluation

```bash
python eval/run_eval.py path/to/sample_conversations.jsonl
```

Result on the 300 supplied samples, LLM disabled, mock TMS, clock pinned to a Monday: **300/300** expected TMS outcomes (`eval/report.json`). The rules were written with these samples in view and they are highly templated, so **this is not an estimate of accuracy on unseen customers**. Hand-written probes outside the samples found real misses (see [docs/TESTING.md](docs/TESTING.md)).

## Documents

[Architecture](ARCHITECTURE.md), [Discovery](docs/discovery.md), [Threat model](docs/THREAT_MODEL.md), [Testing](docs/TESTING.md), [Deployment](docs/DEPLOYMENT.md), [Walkthrough](docs/WALKTHROUGH.md)

## Unfinished

- Live sandbox verification: response shapes are assumed (`scripts/smoke_live.py` checks them).
- No public deployment yet.
- LLM fallback is tested with a fake only; never run against the real API. ₹ cost per rescue is therefore unmeasured, and channel and hosting costs are not counted.
- Customer channel is a web chat with no push delivery: someone must send the customer the chat link, and reminders appear only inside the chat. No WhatsApp, Telegram or SMS.
- The 30-minute contact target depends on the poller or webhook running; it has not been measured, and polling 2,000 events at 28 calls/minute competes with conversation traffic on the same key.
- Brand config covers allowed actions and languages; `tone` is stored but not applied.
- No voice call bonus.
- Ops auth is shared tokens, not per-user accounts or MFA.
- No data retention or deletion job, no key rotation.
- No load test. Lists and metrics decrypt every conversation, which will not scale past a pilot.

## License

MIT
