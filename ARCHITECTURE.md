# Architecture

## System diagram

```mermaid
flowchart LR
  TMS[Transport Management System] -->|poll / NDR webhook| API[FastAPI routes]
  API --> S[Service orchestration]
  S --> P[Policy state machine]
  P <--> N[Rule-based NLU]
  P -. optional redacted label only .-> L[LLM fallback]
  P -->|confirmed intent| IL[Write-intent ledger]
  IL -->|idempotent write / reconcile| TMS
  S <--> DB[(Encrypted SQLite / PostgreSQL)]
  C[Customer web chat] <--> API
  O[Operations console] <--> API
  O -->|human takeover| S
  API -->|scheduled tick| S
```

The diagram describes the deployed `main` application. Provider adapters and experimental customer-channel branches are not assumed to be live merely because integration code exists.

## Request and decision flow

1. The service polls or receives an NDR event from the TMS.
2. It creates or resumes a tenant-scoped conversation and presents a reason-specific prompt.
3. Rule-based NLU extracts a small supported intent in English, Hindi, Hinglish or Tamil. An optional LLM may label redacted text when rules cannot classify it; it has no tools.
4. The policy state machine gathers missing information and asks the customer to confirm the proposed action.
5. Only a confirmed intent is persisted to the write-intent ledger and sent to the TMS.
6. On timeout or server error, the service checks the shipment timeline and retries with the same idempotency key. If the result remains uncertain, it marks the intent unknown and escalates to a human.
7. The operations console displays conversation state, timeline and takeover controls.

## Data model

The store persists the following logical records (the physical schema is implemented in `app/store.py`):

| Record | Important fields / purpose | Protection and relationship |
|---|---|---|
| Conversation | conversation ID, tenant, AWB, state, version, encrypted customer/context document | Tenant-scoped; optimistic version used to prevent stale updates |
| Event | event ID, conversation ID, event type, timestamp, encrypted payload | Append-style conversation timeline |
| Write intent | tenant, AWB, action, NDR ID, idempotency key, status, attempt metadata | Unique intent identity; one idempotency key reused across retries |
| Opt-out | keyed phone hash and tenant scope | Checked before inbound messages, reminders and operator actions |
| Rate-limit window | tenant and request timestamps | Shared database-backed sliding window |
| Brand configuration | brand key, tone, supported languages, allowed actions and signoffs | Validated from `config/brands.json`; invalid brand config fails safely |

The exact database columns are an implementation detail; this table describes the logical entities and their responsibilities rather than claiming a separate ORM schema.

## Decisions and trade-offs

**Rules first, LLM as a fallback.** Outcomes are a small closed set, rules are testable and cost nothing per message, and customer text need not leave the system. The trade-off is weaker handling of unusual phrasing. If configured, the model sees redacted text and returns a label only; the label still passes through the same confirmation policy.

**Confirm before every write.** A parser mistake becomes a clarification question rather than an incorrect courier instruction. Agreement is strict: every word must be agreement or filler, so "yes but not tomorrow" does not confirm.

**Idempotent writes and reconciliation.** A unique intent is stored before sending; retries reuse one idempotency key. After a lost response or 5xx, the service checks the shipment timeline before retrying. If the outcome remains unknown after the retry budget, it tells the customer the action is unconfirmed and hands off to operations. This favours avoiding duplicate courier actions over optimistic success reporting.

**Rescued means delivered.** `resolved` means the TMS accepted a write. `rescued` requires a later shipment status of `delivered`, avoiding inflated recovery metrics.

**Tenant isolation.** The tenant identifier is derived as an HMAC of the TMS key. Documents and events are tenant-scoped. The shared admin token can view all tenants; a TMS key is restricted to its own tenant. This is simple for a pilot but is not a replacement for per-user enterprise identity.

**Rate limiting and concurrency.** A database-backed sliding window shares limits across instances. Per-conversation locks, optimistic versions and the intent ledger reduce duplicate work. A simultaneous conflicting message across instances returns HTTP 409 without writing.

**STOP handling.** Opt-outs are stored using a keyed hash of the phone number and checked across the tenant’s shipments. The trade-off is that a hash is not reversible for display; it is used as a suppression key.

**Storage choice.** SQLite supports local development with minimal setup; PostgreSQL is intended for hosted multi-instance use. Encryption protects persisted sensitive documents, but operational controls such as key rotation, retention and per-user access remain incomplete.

## Modules

| File | Responsibility |
|---|---|
| `app/main.py` | HTTP routes, authentication and response headers |
| `app/service.py` | Conversation creation, messages, tick and NDR ingestion |
| `app/agent.py` | Policy state machine and confirmed TMS write boundary |
| `app/nlu.py` | Four-language rule-based parsing |
| `app/copy.py` | Customer-facing wording |
| `app/brands.py` | Brand settings and validation |
| `app/voice.py` | Voice adapter boundary; live conversational voice is not complete |
| `app/tms.py` | TMS client, retry and reconciliation |
| `app/store.py` | SQLite / PostgreSQL persistence |
| `app/security.py` | Encryption, identity, hashing and redaction |

## Conversation states

`awaiting_intent → awaiting_day | awaiting_address → confirming → resolved`, plus `human`, `closed_abuse` and `opted_out`. STOP works from every state.

## Security and deployment boundary

- Keep all real secrets in the deployment environment, not in source control.
- Use distinct random values for `APP_SECRET`, `OPS_ADMIN_TOKEN`, `CRON_SECRET` and `WEBHOOK_SECRET`.
- Do not expose evaluator endpoints in a production deployment unless the evaluator requires them.
- The project has not completed a production security audit, load test or full provider-channel verification.
