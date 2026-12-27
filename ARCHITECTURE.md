# Architecture

```
TMS  --poll / webhook-->  service ----> policy (agent.py) <---- nlu.py (rules)
 ^                          |                |                    llm.py (optional, label only)
 |                          v                v
 +---- TMSClient <----- write-intent ledger  replies
        rate limit, retry,  |
        reconcile           v
                      encrypted store (SQLite or PostgreSQL): conversations, events, intents, opt-outs
                            |
        customer chat (/chat#token)      ops console (/)      tick (reminder, opt-out retry, delivery check)
```

## Decisions and why

**Rules first, LLM as a fallback.** Outcomes are a small closed set, rules are testable and cost nothing per message, and no customer text has to leave the system. The cost is weaker handling of unusual phrasing. With a key set, a model may label a message the rules could not read; it sees redacted text, has no tools, and its label still goes through confirmation.

**Confirm before every write.** A parser mistake becomes a wrong question, not a wrong courier run. Agreement is strict: every word must be agreement or filler, so "yes but not tomorrow" does not confirm.

**Exactly-once writes.** Three layers:
1. A unique intent row per `(tenant, awb, action, ndr_id)`, saved before the first send. A second, different write of that type for the same attempt is refused.
2. One idempotency key per intent, reused on every retry.
3. After a lost response or 5xx, read the shipment timeline. If the write is visible, stop; otherwise resend with the same key, which the TMS deduplicates. If still unknown after 5 attempts, mark `unknown`, tell the customer it is unconfirmed, and hand to the desk.

**Rescued means delivered.** `resolved` is a write the TMS accepted. `rescued` requires a later shipment status of `delivered`.

**Tenancy.** `tenant = HMAC(TMS key)`. Every document and event is keyed by it. The admin token sees all tenants; a TMS key sees its own.

**Rate limit.** A sliding window of 28 calls per 60 seconds per tenant, held in the database so instances share it. 429 honours `Retry-After`.

**Concurrency.** An in-process lock per conversation, optimistic versions on documents, and the intent ledger. Across instances a simultaneous second message gets HTTP 409 and writes nothing.

**STOP.** Stored against a keyed hash of the phone number, and checked on every inbound message, reminder and operator action, so it covers the customer's other shipments under the same TMS account.

**Brands.** `brands.py` validates `config/brands.json`; the greeting and policy read it.

## Modules

| File | Job |
|---|---|
| `app/main.py` | HTTP routes, auth, headers |
| `app/service.py` | create, message, tick, ingest |
| `app/agent.py` | state machine; the only caller of `TMSClient.write` besides opt-out retry |
| `app/nlu.py` | four-language parsing |
| `app/copy.py` | all customer wording |
| `app/brands.py` | per-brand settings and validation |
| `app/voice.py` | mock-only voice boundary |
| `app/tms.py` | TMS client |
| `app/store.py` | SQLite/PostgreSQL store |
| `app/security.py` | encryption, identity, redaction |

## States

`awaiting_intent → awaiting_day | awaiting_address → confirming → resolved`, plus `human`, `closed_abuse`, `opted_out`. STOP works from every state.
