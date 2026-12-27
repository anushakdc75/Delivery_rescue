# Exotel voice and SMS setup

The application includes opt-in Exotel adapters. Both are disabled until their environment variables are configured. No customer is called or messaged by default.

## Common credentials
Set in Vercel environment variables, never in source control:
- `EXOTEL_API_HOST=https://api.in.exotel.com`
- `EXOTEL_API_KEY`
- `EXOTEL_API_TOKEN`
- `EXOTEL_ACCOUNT_SID`

## Automatic SMS chat invitation
Configure `EXOTEL_SMS_ENABLED=true`, `EXOTEL_SMS_SENDER` (approved sender ID), `EXOTEL_DLT_ENTITY_ID`, `EXOTEL_DLT_TEMPLATE_ID`, and `APP_BASE_URL`.
The NDR record must contain the customer's phone. The app persists an unguessable chat token before sending the invitation link. Existing opt-outs suppress invitations.
India SMS requires DLT approvals and exact registered template text. Verify the endpoint and parameters against the Exotel account's current API documentation before production. Test only with a number you control.

## Outbound voice
Configure `EXOTEL_ENABLED=true`, `EXOTEL_CALLER_ID` (assigned ExoPhone), and `EXOTEL_VOICE_FLOW_URL`. Optional time limit, timeout and status callback settings are documented in `.env.example`.
The Exotel Flow must include a Voicebot/Stream applet and a working bidirectional WebSocket bot endpoint for conversational AI. This app initiates the call; it does not implement the Exotel audio streaming protocol. A static greeting flow is not a conversational agent.

## Safe rollout
Keep both integrations disabled until credentials, DLT template, sender ID, ExoPhone and flow are verified. Use a test shipment and test phone, confirm STOP/opt-out behaviour, then enable only for an approved small pilot. `VOICE_MOCK_ENABLED=true` is a local simulation only.

## Telegram customer bot (alternative to WhatsApp)
Create a bot with BotFather. Set TELEGRAM_ENABLED=true, TELEGRAM_BOT_TOKEN, TELEGRAM_BOT_USERNAME (without @), and a random TELEGRAM_WEBHOOK_SECRET in the hosting environment. Register https://YOUR_PUBLIC_HOST/api/webhooks/telegram with Telegram setWebhook and pass the same value as secret_token. The endpoint validates Telegram's secret header, deduplicates update IDs, maps the shipment's one-time chat token to its conversation, runs the existing agent and TMS write-back, and sends replies through Bot API. The operator conversation detail returns the unique Telegram deep link when the bot username is configured.

Telegram cannot initiate a private conversation with a user who has never started the bot. Share the per-shipment deep link through an approved outbound channel (such as an approved DLT SMS) or give it to an operator for customer handoff. A generic bot link is not enough to identify the shipment.

## Voice-call limitation
The existing Exotel adapter can initiate an outbound call only after a valid Exotel account, assigned caller ID, and configured Exotel Flow URL are supplied. A conversational voice agent additionally requires the provider's configured speech/streaming applet and audio endpoint; those cannot be provisioned from this repository without account access. Keep voice disabled until configured and tested on a number you control.

## Twilio speech-enabled voice alternative
Set TWILIO_VOICE_ENABLED=true, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_CALLER_ID (your Twilio voice-enabled number), and APP_BASE_URL. Twilio callback requests are authenticated using the X-Twilio-Signature header and your account auth token. The reminder scheduler places one outbound call after the single chat reminder and hands the case to ops afterward. Twilio fetches the authenticated /api/voice/twiml callback; speech is transcribed by Twilio Gather, passed through the same conversation agent/TMS write-back, and spoken back with TwiML. Test with a number you control and confirm supported Indian destination/caller-ID permissions in your Twilio account before enabling. The call is not placed unless all credentials are present and the feature flag is enabled.


## WhatsApp Business Cloud API

The WhatsApp channel uses Meta's Cloud API. Configure the following environment variables in the hosting environment:

- `WHATSAPP_ENABLED=true`
- `WHATSAPP_ACCESS_TOKEN`: permanent/system-user access token with WhatsApp messaging permissions
- `WHATSAPP_PHONE_NUMBER_ID`: the registered sender's phone-number ID
- `WHATSAPP_APP_SECRET`: Meta app secret used to validate webhook signatures
- `WHATSAPP_VERIFY_TOKEN`: private string used for webhook subscription verification
- `WHATSAPP_TEMPLATE_NAME`: approved utility template name
- `WHATSAPP_TEMPLATE_LANGUAGE`: approved template language code
- `APP_BASE_URL`: public HTTPS application URL

Set the Meta webhook callback to `https://YOUR_PUBLIC_HOST/api/webhooks/whatsapp`, subscribe to the `messages` field, and use the same verify token. Incoming POST requests are checked against Meta's `X-Hub-Signature-256` HMAC signature. Outbound first contact uses the approved template and a shipment-specific chat link; customer replies are routed into the existing Dellivery conversation agent and responses are sent through the Cloud API. The standard WhatsApp customer-service window applies to free-form replies; approved templates are used for business-initiated messages.

## Twilio voice callback

The Twilio speech callback uses the public `APP_BASE_URL` to construct absolute callback URLs. Configure a voice-enabled caller ID, account credentials and `VOICE_WEBHOOK_SECRET`; the call flow collects speech, applies the existing delivery conversation logic, and speaks the resulting reply. Keep customer opt-out checks active throughout the call.
