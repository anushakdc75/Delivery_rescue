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
