# Dellivery Rescue

A multilingual NDR recovery agent for failed COD deliveries. It reads failed-delivery events from a TMS, communicates with customers through web chat in English, Hindi, Hinglish and Tamil, writes confirmed outcomes back idempotently, and provides an operations console with human takeover.

## Project status

- Automated tests: **105 passed, 1 skipped** (the skip is the PostgreSQL test, which needs `TEST_DATABASE_URL`). All use a mock TMS.
- Hosted TMS: the author reports verifying reschedule, refusal to RTO, and STOP. Those runs predate the latest changes. A lost write response has only been tested against the mock.
- Requirement by requirement: [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).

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

```bash
python eval/run_eval.py                      # 12 synthetic smoke cases
python eval/run_eval.py path/to/sample_conversations.jsonl
```

On the 300 pilot conversations (mock TMS, LLM off): outcomes 300/300, language 261/265, incorrect writes 0/300. **The rules were written with these cases in view, so this is a regression check, not accuracy on unseen customers.** The dataset is not committed.

## Brand configuration

`config/brands.json` sets `tone` (friendly or formal salutation), `languages`, `allowed_actions` and a per-language `signoff` for each brand. Unlisted brands use `default`. An invalid brand entry hands every action to a person; an invalid default stops the app.

## Documentation

- Architecture: `ARCHITECTURE.md`
- Discovery: `docs/discovery.md`
- Threat model: `docs/THREAT_MODEL.md`
- Testing: `docs/TESTING.md`
- Deployment: `docs/DEPLOYMENT.md`
- Walkthrough: `docs/WALKTHROUGH.md`

## Known limitations

- Customer channels: secure web chat plus an optional Telegram Bot API webhook. Telegram requires bot credentials, webhook registration, and a per-shipment deep link shared with the customer; the bot cannot initiate a private chat before the customer starts it.
- Delivery-instruction requests (office, guard, neighbour) and "already paid" go to a person; the TMS has no field for them.
- Outbound voice supports optional Twilio speech Gather callbacks (requires Twilio credentials, a voice-enabled caller ID, public callback URL and webhook secret) or an Exotel Flow adapter. Neither provider is live-tested without account credentials; Exotel conversational voice still depends on a configured provider Voicebot/Stream flow.
- The LLM fallback has never run against the real API, so model cost per rescue is unmeasured.
- Operations login uses shared tokens. No per-user accounts, MFA, rate limiting on login or chat, retention job or key rotation.
- No load test. Lists and metrics decrypt every conversation.
- Vercel's own request logs may record chat and webhook tokens that appear in URLs.

## License

MIT  

--------------------------------------------------------------------------------------------------------
