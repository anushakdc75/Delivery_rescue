# Dellivery Rescue

A multilingual NDR recovery agent for failed cash-on-delivery (COD) deliveries. It reads failed-delivery events from a Transport Management System (TMS), guides customers through web chat in English, Hindi, Hinglish and Tamil, writes customer-confirmed outcomes back idempotently, and provides an operations console with human takeover.

## Project status and feature matrix

| Capability | Status |
|---|---|
| NDR ingestion and TMS read/write path | Implemented; hosted TMS checks were performed, but latest changes should be revalidated |
| Customer web chat | Implemented |
| English, Hindi, Hinglish and Tamil handling | Implemented with rule-based parsing |
| Confirmation before TMS writes | Implemented |
| Idempotency ledger and retry/reconciliation | Implemented and covered by mock-TMS tests |
| STOP / opt-out handling | Implemented |
| Operations dashboard and human takeover | Implemented |
| PostgreSQL | Supported; integration test requires `TEST_DATABASE_URL` |
| LLM fallback | Optional; not verified against a live model API |
| SMS / Exotel | Integration code is present; live delivery depends on credentials, approved DLT setup and provider configuration |
| Conversational voice | Not production-ready; a bidirectional voice streaming endpoint is not implemented |
| WhatsApp / Telegram | Not part of the deployed `main` version; see open development PRs before treating as available |
| Load testing / production hardening | Not completed |

Automated test result recorded for the current `main` version: **105 passed, 1 skipped**. The skipped PostgreSQL test requires `TEST_DATABASE_URL`. Tests use a mock TMS; they do not establish real-world provider delivery or unseen-customer accuracy.

## Quick start (Windows, macOS or Linux)

Python 3.12+ is recommended.

```bash
python -m venv .venv
# Windows PowerShell:
.venv\\Scripts\\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/dev_mock.py
```

Open http://127.0.0.1:8000.

### Local demo login

- Operations token: `dev-admin`
- Mock TMS key: `mock-tms-key-0001`
- Sample shipment IDs: `MOCK000000` through `MOCK000039`

These credentials are created only by `scripts/dev_mock.py` for the local mock. **Do not use them in production.** The deployed application uses a separately configured operations token; no production credentials are published in this repository.

### Environment configuration

Copy `.env.example` to `.env` for a manual deployment and replace every blank required value with a newly generated secret. Never commit `.env`. The local mock script sets its own development values and uses an in-process mock TMS.

Important variables:
- `APP_SECRET`: encryption key for stored application data.
- `OPS_ADMIN_TOKEN`: operations-console login token.
- `DATABASE_URL`: PostgreSQL connection string (required for the Vercel deployment).
- `TMS_BASE_URL` and `TMS_API_KEY`: external TMS access.
- `CRON_SECRET` and `WEBHOOK_SECRET`: protect internal tick and webhook routes.
- `ANTHROPIC_API_KEY`: optional LLM fallback; leave unset to use deterministic rules only.
- Exotel variables: configure only after provider account, Flow and India DLT approvals are ready.

See [`.env.example`](.env.example) and [deployment instructions](docs/DEPLOYMENT.md). Do not paste credentials into issues, chat, screenshots or logs.

## Run tests

```bash
python -m pytest -q
```

The automated suite uses a mock TMS. To run the PostgreSQL integration test, set `TEST_DATABASE_URL` to a disposable test database. Do not point tests at production data.

## Evaluator API

Set `ENABLE_EVAL_ENDPOINTS=true` to expose the evaluator routes. Their exact paths and names are intentionally preserved:

- `POST /api/eval/conversations`
- `POST /api/eval/conversations/{conversation_id}/messages`

The first endpoint accepts an AWB and TMS API key. The second accepts a customer message. Keep these paths unchanged for automated evaluation.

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
python eval/run_eval.py
python eval/run_eval.py path/to/sample_conversations.jsonl
```

The 12-case synthetic smoke evaluation is available in the repository. On the 300 pilot conversations (mock TMS, LLM off), recorded results were: outcomes 300/300, language 261/265, incorrect writes 0/300. **The rules were developed with these cases in view, so this is a regression check, not accuracy on unseen customers.** The 300-case dataset is not committed.

## Brand configuration

`config/brands.json` sets `tone` (friendly or formal salutation), `languages`, `allowed_actions` and a per-language `signoff` for each brand. Unlisted brands use `default`. An invalid brand entry hands every action to a person; an invalid default stops the app.

## AI usage log

AI-assisted development tools (ChatGPT and Claude) were used as coding and review assistants during development for:
- discussing architecture and implementation options;
- helping draft and revise code, tests, documentation and troubleshooting steps;
- reviewing error messages and suggesting debugging approaches.

The application’s core customer decision path is rule-based by default. The optional LLM fallback is limited to message labelling, receives redacted text and does not directly invoke TMS tools. The fallback has not been verified against a live model API. AI-generated suggestions were reviewed and integrated by the project author; the author remains responsible for the submitted code and should be prepared to explain and demonstrate it.

## Documentation

- [Architecture and data model](ARCHITECTURE.md)
- [Requirements and feature status](docs/REQUIREMENTS.md)
- [Discovery](docs/discovery.md)
- [Threat model](docs/THREAT_MODEL.md)
- [Testing](docs/TESTING.md)
- [Deployment](docs/DEPLOYMENT.md)
- [Walkthrough](docs/WALKTHROUGH.md)
- [Exotel setup and limitations](docs/EXOTEL_SETUP.md)

## Known limitations

- The deployed customer channel is web chat. Nothing in the deployed `main` version automatically sends the customer the chat link; reminders appear only inside the chat.
- Delivery-instruction requests (office, guard, neighbour) and "already paid" go to a person; the TMS has no field for them.
- Voice is not a production conversational voice agent. Live Exotel calling needs a bidirectional WebSocket voice endpoint that does not exist. Keep `EXOTEL_ENABLED=false` until the full integration is implemented and tested.
- The LLM fallback has not been tested against the real API, so model cost per rescue is unmeasured.
- Operations login uses shared tokens. There are no per-user accounts, MFA, login/chat rate limiting, retention job or key rotation.
- No load test has been completed. Lists and metrics decrypt every conversation.
- Vercel request logs may record chat and webhook tokens that appear in URLs; avoid putting long-lived secrets in URLs where possible.
- Real provider delivery and production-scale reliability have not been independently verified.

## License

MIT
