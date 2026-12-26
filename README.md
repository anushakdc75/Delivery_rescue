# Dellivery Rescue

A multilingual NDR recovery agent for failed COD deliveries. It reads failed-delivery events from a TMS, helps customers confirm a safe next action in English, Hindi, Hinglish or Tamil, writes confirmed outcomes back idempotently, and provides an operations console with human takeover.

## Project status

The source project has been tested locally against an in-process mock TMS: **56 tests passed, 1 skipped**. This is not evidence of a live TMS integration or production deployment. The real sandbox and production deployment must be verified before this project is presented as operational.

## Local setup

```bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/dev_mock.py
```

Open http://127.0.0.1:8000. The local mock uses the development admin token `dev-admin`. Do not use this token in production.

Run tests:

```bash
python -m pytest -q
```

## Evaluator API

Set `ENABLE_EVAL_ENDPOINTS=true` to expose the assessment routes:

- `POST /api/eval/conversations` with `{"awb":"...","tms_api_key":"..."}`
- `POST /api/eval/conversations/{conversation_id}/messages` with `{"text":"..."}`

## Deployment and verification

Read [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) before deploying. A production deployment requires a persistent PostgreSQL database, strong secrets, evaluator endpoint configuration, and a successful run of `scripts/smoke_live.py` against the actual sandbox and deployed URL.

## Honest limitations

- Live TMS integration and deployment have not yet been verified.
- The archived evaluation report states 300/300 on templated examples, but the underlying sample dataset is not included in this repository. The score is not an estimate of performance on unseen conversations.
- The customer surface is web chat only; there is no WhatsApp, SMS, or voice transport.
- Reminder delivery relies on scheduled polling/tick execution.
- Brand tone is configured but not fully applied; LLM fallback and live API cost have not been validated.
- Ops authentication uses shared credentials rather than individual operator accounts/MFA.

See [ARCHITECTURE.md](ARCHITECTURE.md), [docs/discovery.md](docs/discovery.md), [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md), [docs/TESTING.md](docs/TESTING.md), and [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md).
