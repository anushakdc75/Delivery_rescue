# Discovery note: Dellivery NDR rescue pilot

## Users
- **Customer:** wants the parcel, or wants to be left alone. Replies in English, Hindi script, Hinglish or Tamil; sometimes angry or off-topic.
- **NDR desk (40 people, Gurugram; lead: Fatima):** needs a queue, the conversation, and takeover.
- **Head of last-mile operations (Ritu):** needs RTO rate, rescue count and cost per rescue.
- **TMS team (Karan):** needs us to respect the limit and never double-book.
- **Brands:** pay the RTO; will not accept promises made in their name.

## Today
The desk calls from a spreadsheet, reaches about 35% of customers, usually after the courier has marked the shipment for return. About 18% of COD orders fail first attempt; each RTO costs the brand ₹150 to ₹200. Pilot-brand RTO rate is 31%.

## What the data says (2,000 events)
- All COD, 10 brands, average ₹926, half already on attempt 2.
- Reasons: not reachable 757 (38%), address 462 (23%), future delivery 270 (14%), refused 266 (13%), cash not ready 245 (12%).
- Preferred language: Hindi 675, unknown 613 (31%), English 452, Tamil 260. Unknown-language customers are greeted in English and we switch on their first reply. This is a risk to reply rate; a bilingual greeting is worth testing.

## Success metrics
| Metric | Definition | Target (4 weeks) |
|---|---|---|
| RTO rate | RTO / NDR shipments, 7-day outcome window | 31% to below 24% |
| Re-attempt success | delivered / confirmed re-attempts | above 70% |
| Time to resolve | median, NDR to accepted TMS write | under 2 h |
| Reach | NDRs messaged within 30 min | above 95% (our proposal) |
| Cost per rescued shipment | LLM + channel + hosting / delivered after intervention | below ₹10 |
| Safety | duplicate writes, messages after STOP, money promises | 0 each |

Compare against a holdout of the same brands and weeks, or we will claim improvements the desk or season produced.

## Scope
**In:** polling and webhook ingestion; web chat; re-attempt, address, prepaid, return; pincode check; one reminder; STOP; desk console; audit trail.

**Out, and why:** WhatsApp Business onboarding (template approval does not fit 5 days); voice (higher cost and risk); refunds, discounts, order changes (policy forbids); predicting RTO (no outcome history); per-user staff accounts (needs their identity provider).

**Trade-offs:** rules over an LLM for predictability, privacy and cost; an extra confirmation turn for safety at the price of some drop-off; handoff over guessing, which puts load on the desk that we must watch.

## Open questions for Dellivery
1. How does a customer receive the chat link: SMS, WhatsApp template? Without this, reach is zero.
2. Which TMS status values mean delivered, and how quickly do they update?
3. Does "they insist" for never-ordered mean one confirmation, or a desk call?
4. Does STOP apply per shipment, per brand or for all of Dellivery? We apply it to the phone number within one TMS account.
5. Can a re-attempt and an address change both apply to one NDR? We currently close after the first outcome.

## Risks
| Risk | Response |
|---|---|
| Double-booked courier run | intent ledger, stable key, timeline check, human on doubt |
| Misread customer | read-back and strict confirmation; daily review in week 1 |
| PII to third parties | rules locally; redaction before any model call |
| Messaging after STOP | suppressed locally first, TMS retried |
| Wrong RTO | only after explicit confirmation |
| Quota exhaustion at 30/min | shared limiter; measure backlog before widening |

## Week one of a real rollout
One or two brands, 10% of NDRs, matched holdout. Daily: reach within 30 min, reply rate by language, completion of the confirmation step, handoff reasons, unconfirmed writes, a hand review of every return and address change, and delivery result of each re-attempt. Stop on any duplicate write or message after STOP.
