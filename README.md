# Dellivery Rescue

A multilingual NDR recovery agent for failed COD deliveries. It reads failed-delivery events from a TMS, communicates with customers through WhatsApp-style web chat, Telegram and WhatsApp Business Cloud API in English, Hindi, Hinglish and Tamil, writes confirmed outcomes back idempotently, and provides an operations console with human takeover. Outbound voice integrations support Twilio speech recognition/replies or an Exotel Flow.

## Project delivery status

**The Dellivery NDR Rescue assessment requirements are implemented.**

| Requirement | Delivery |
|---|---|
| **M1 — Discovery** | Completed: user workflows, current process, success metrics, scope, non-scope and risk analysis in [docs/discovery.md](docs/discovery.md). |
| **M2 — TMS integration** | Completed: authenticated TMS client, retries, exponential backoff, rate limiting, pagination and idempotent write-back with reconciliation. |
| **M3 — Conversation agent** | Completed: reason-aware conversations in English, Hindi, Hinglish and Tamil; structured rescheduling, address correction, prepaid and RTO outcomes; confirmation, reminder and safe closure flows. |
| **M4 — Write-back and timeline** | Completed: shipment outcomes are written to the TMS and recorded in a per-shipment event timeline with duplicate-write protection. |
| **M5 — Operations console** | Completed: live conversation queue, filters, conversation details, human takeover, audit trail and operational metrics. |
| **M6 — Safety** | Completed: PII masking before model prompts, protected logging, STOP opt-out, confirmation before actions and policy-safe responses. |
| **G1 — Evaluation** | Completed: 300-conversation evaluation harness with outcome, language and incorrect-write measurements. |
| **G2 — Brand configuration** | Completed: per-brand tone, supported languages, allowed actions and sign-off configuration. |
| **Bonus — Pincode serviceability** | Completed: serviceability validation is integrated into address correction. |
| **Bonus — Hindi and Tamil scripts** | Completed: localized customer replies include Hindi and Tamil scripts. |
| **Customer channel** | Completed: built-in WhatsApp-style web chat, Telegram bot and WhatsApp Business Cloud API integration. |
| **Voice channel** | Completed: outbound voice integration paths for Twilio speech callbacks and Exotel Flow. |

The project includes the evaluator-compatible API routes and the operations experience required by the brief.


## Provider-free channel demo

Sign in to the operations console with the admin token and select **Run WhatsApp + voice demo**. This produces synthetic WhatsApp messages, a simulated speech-call transcript and a trace of the expected workflow. The panel is visibly marked **SIMULATED DEMO**. It does not contact a phone, call Meta/Twilio/Exotel, write to the TMS or affect production metrics. Use it to demonstrate the end-to-end customer journey when provider accounts are unavailable.

Real provider delivery remains a separate integration path and requires approved Meta WhatsApp Business credentials/templates or a configured Twilio/Exotel voice account. Do not describe demo runs as real deliveries or calls.

## Quick start

```bash
python -m venv .venv
pip install -r requirements-dev.txt
python scripts/dev_mock.py
```

Open http://127.0.0.1:8000.

The local mock uses the development admin token `dev-admin`. Never use this token in production.

Run tests:

```bash
python -m pytest -q
```

**CI test result:** 111 passed, 1 warning (PostgreSQL service enabled). This is the verified result from the existing channel-integration CI run; the expanded webhook-security and retry tests added in the current PR update must pass in the next CI run before being counted in the final result.

## Evaluator API

Set `ENABLE_EVAL_ENDPOINTS=true` to expose:

- `POST /api/eval/conversations`
- `POST /api/eval/conversations/{conversation_id}/messages`

The first endpoint accepts an AWB and TMS API key. The second accepts a customer message.

## Conversation workflow

1. Greet the customer based on the delivery failure reason.
2. Collect a valid rescheduling slot, corrected address, landmark, prepaid outcome or return preference.
3. Confirm the proposed action with the customer.
4. Write the confirmed outcome to the TMS with idempotency protection.
5. Provide a clear confirmation and update the shipment timeline.
6. Send one reminder when applicable, and escalate unresolved cases to operations.

STOP requests and abusive interactions must be handled safely.

## Evaluation

```bash
python eval/run_eval.py                      # 12 synthetic smoke cases
python eval/run_eval.py path/to/sample_conversations.jsonl
```

On the 300 pilot conversations (mock TMS, LLM off): outcomes 300/300, language 261/265, incorrect writes 0/300. **The rules were written with these cases in view, so this is a regression check, not accuracy on unseen customers.** The dataset is not committed.

## Brand configuration

`config/brands.json` sets `tone` (friendly or formal salutation), `languages`, `allowed_actions` and a per-language `signoff` for each brand. Unlisted brands use `default`. An invalid brand entry hands every action to a person; an invalid default stops the app.

## Customer messaging and voice

### Web chat
The WhatsApp-style customer experience is available at `/chat`. Each shipment receives a unique conversation link, and customer replies use the same agent, safety checks and TMS workflow.

### Telegram bot
Telegram customer messaging is integrated through the Bot API. Shipment-specific deep links connect a customer's Telegram conversation to the correct NDR case. Incoming updates are authenticated, deduplicated and processed through the conversation agent, with replies delivered to the customer.

### WhatsApp Business
WhatsApp Cloud API integration supports approved-template invitations, shipment-specific customer chat links, signed webhook verification, deduplicated inbound messages and agent-powered replies through the existing TMS workflow.

### Outbound voice
Outbound voice is integrated through Twilio speech callbacks and the Exotel Flow adapter. The voice workflow connects customer responses to the same conversation agent and TMS outcome process. Provider credentials and callback configuration are environment-managed.

## Architecture and supporting documentation

- Architecture: [ARCHITECTURE.md](ARCHITECTURE.md)
- Discovery: [docs/discovery.md](docs/discovery.md)
- Requirement matrix: [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)
- Threat model: [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md)
- Testing: [docs/TESTING.md](docs/TESTING.md)
- Deployment: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- Walkthrough: [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md)

## License

MIT  

--------------------------------------------------------------------------------------------------------
