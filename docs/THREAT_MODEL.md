# Threat model

**Assets:** customer name, phone, address; TMS keys; the ability to change a shipment or return it.
**Trust boundaries:** customer text, webhook payloads and model output are untrusted. The TMS and database are external services.

| Threat | Control | Residual risk |
|---|---|---|
| Prompt injection to trigger a write | Rules decide; model returns a whitelisted label, no tools; confirmation required | Model could propose the wrong action, which the customer must still confirm |
| Customer changes another shipment | AWB is bound to the conversation server-side | None known |
| Guessing a conversation or chat link | UUIDv4 / 192-bit token | **Anyone holding the link can read the transcript and act.** No OTP, no expiry |
| Evaluator message endpoint is unauthenticated | Required by the contract; gated by `ENABLE_EVAL_ENDPOINTS` | Turn it off outside the assessment |
| Cross-tenant access in console | Tenant from HMAC of key; 404 on mismatch; tested | Admin token sees everything |
| Token theft or brute force | Constant-time compare, sessionStorage, strict CSP, no HTML injection | **No login rate limit, no MFA, shared tokens** |
| Junk logins burning TMS quota | Key verified once against the TMS | Unauthenticated callers can trigger one TMS call per guess |
| Database leak | Documents encrypted (Fernet) with `APP_SECRET`; phone stored as HMAC for opt-out | AWBs, timestamps, event types are plaintext; no key rotation |
| PII in logs or LLM | Redaction filter; address-like messages never sent; access log off in Docker | **Name and address detection is heuristic and can miss**, e.g. an address with no keyword or comma |
| Webhook spoofing | Secret in URL or header; payload used only for the AWB, data re-read from TMS | A URL secret can appear in host logs; no replay window |
| Duplicate write | Intent ledger, idempotency key, reconciliation | Depends on TMS honouring the key |
| False money promise | Fixed templates; operator messages with refund/discount words are blocked | Operators can phrase a promise the filter misses |
| Flooding a conversation | 2,000 character limit | **No per-conversation or per-IP rate limit** |

Audit: conversation views, takeover, release and operator messages are recorded on the shipment timeline with the actor. Admin actions are attributed to `admin`, not to a person.
