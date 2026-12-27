# Dellivery Rescue

A multilingual NDR recovery agent for failed COD deliveries. It reads failed-delivery events from a TMS, communicates with customers through web chat in English, Hindi, Hinglish and Tamil, writes confirmed outcomes back idempotently, and provides an operations console with human takeover.

## Project status

Local tests: **56 passed, 1 skipped** against the local test environment. This does not establish live TMS integration or production readiness.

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

The archived evaluation report records 300/300 expected outcomes with the LLM disabled and a mock TMS.

Important: the underlying 300-case dataset is not included in this repository. The score was obtained using templated cases available during development and must not be treated as evidence of accuracy on unseen customers.

## Documentation

- Architecture: `ARCHITECTURE.md`
- Discovery: `docs/discovery.md`
- Threat model: `docs/THREAT_MODEL.md`
- Testing: `docs/TESTING.md`
- Deployment: `docs/DEPLOYMENT.md`
- Walkthrough: `docs/WALKTHROUGH.md`

## Remaining verification and limitations

- Live TMS sandbox integration has not yet been verified.
- Production deployment has not yet been completed.
- PostgreSQL production configuration still needs verification.
- Customer messaging is web chat only; WhatsApp and SMS are not implemented. A mock-only no-reply voice-call hook is available for deterministic testing (`VOICE_MOCK_ENABLED=true`). Live Exotel voice-bot calling is not implemented; it requires a deployed bidirectional WebSocket voice endpoint. Keep `EXOTEL_ENABLED=false`.
- Reminder delivery depends on scheduled polling or webhook execution.
- Brand tone configuration is not fully applied.
- Real LLM API behaviour and cost per rescued shipment are unverified.
- Operations authentication uses shared credentials rather than individual accounts and MFA.
- Load testing and data-retention/deletion procedures remain to be completed.

## License

MIT  

--------------------------------------------------------------------------------------------------------
