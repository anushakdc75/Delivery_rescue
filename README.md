# Dellivery Rescue

A multilingual NDR recovery agent for failed COD deliveries. It reads failed-delivery events from a TMS, communicates with customers through web chat or an optional Telegram bot in English, Hindi, Hinglish and Tamil, writes confirmed outcomes back idempotently, and provides an operations console with human takeover. Optional outbound voice integrations support Twilio speech recognition/replies or an Exotel Flow.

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

## Customer messaging integrations

### Web chat

The built-in customer chat is available at `/chat`. Each shipment conversation has an unguessable chat token; the operator detail API returns the corresponding chat URL.

### Telegram bot

Telegram is an optional customer channel. It is **disabled by default** and requires a Telegram bot created with [@BotFather](https://t.me/BotFather).

Set these server-side environment variables:

- `TELEGRAM_ENABLED=true`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_BOT_USERNAME` (without the leading `@`)
- `TELEGRAM_WEBHOOK_SECRET` (a long random secret)

Register `https://YOUR_PUBLIC_HOST/api/webhooks/telegram` with Telegram's `setWebhook` API. Pass the same value as `secret_token`; Telegram sends it in the `X-Telegram-Bot-Api-Secret-Token` header. The webhook validates this header, deduplicates update IDs, connects a Telegram chat to the shipment using its one-time deep-link token, and sends customer messages through the existing conversation agent and TMS write-back flow.

The operator conversation detail includes a `telegram_url` when `TELEGRAM_BOT_USERNAME` is configured. Share that shipment-specific link with the customer through an approved channel. Telegram bots cannot start a private conversation with a customer who has not opened the bot first. A generic bot username link does not identify a shipment.

### Outbound voice

Voice is also **disabled by default**. The scheduler makes at most one no-reply call attempt after the configured reminder, then hands the case to operations unless a Twilio speech call has been queued.

**Twilio speech integration** uses Twilio Calls API and authenticated TwiML callbacks. Twilio Gather transcribes the customer's speech; the transcript is passed into the same conversation agent/TMS workflow and the response is spoken back. Configure:

- `TWILIO_VOICE_ENABLED=true`
- `TWILIO_ACCOUNT_SID`
- `TWILIO_AUTH_TOKEN`
- `TWILIO_CALLER_ID` (a voice-enabled number permitted for the destination)
- `APP_BASE_URL` (public HTTPS application URL)
- `VOICE_WEBHOOK_SECRET` (a long random secret)

Twilio calls the authenticated `/api/voice/twiml/{conversation_id}` and `/api/voice/respond/{conversation_id}` callbacks. Test only with a number you control and confirm your Twilio account supports calls to the destination country before enabling.

**Exotel** remains available through its configured Flow adapter. It requires Exotel credentials, an assigned ExoPhone and a working Exotel Flow URL. A conversational Exotel voice experience also requires a configured Voicebot/Stream applet and provider-side audio endpoint.

Provider setup is completed by adding the account credentials, approved caller ID, public callback URL and webhook secret in the deployment environment, then validating a test call with an authorized number. Keep customer consent and STOP handling enabled for every channel.


- Architecture: `ARCHITECTURE.md`
- Discovery: `docs/discovery.md`
- Threat model: `docs/THREAT_MODEL.md`
- Testing: `docs/TESTING.md`
- Deployment: `docs/DEPLOYMENT.md`
- Walkthrough: `docs/WALKTHROUGH.md`

## Operations and deployment configuration

- **Customer channels:** Web chat is available out of the box. Telegram, Twilio voice and Exotel can be enabled through their provider credentials and webhook/Flow settings.
- **Human-in-the-loop handling:** Requests that need information or actions not represented by the TMS are routed to the operations team for review.
- **AI configuration:** The rules-based workflow remains available independently of an external LLM provider. Configure the model endpoint and API key to enable the LLM fallback.
- **Production operations:** Configure individual operator access, monitoring, retention, rate limits and secret rotation according to the deployment environment's security requirements.
- **Scale and observability:** Run load testing and review application, database and platform logs before increasing production traffic.
- **Privacy:** Apply the deployment's log-retention and URL-redaction policies to customer chat and webhook data.

## License

MIT  

--------------------------------------------------------------------------------------------------------
