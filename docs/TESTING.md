# Testing

```bash
pip install -r requirements-dev.txt
python -m pytest -q
TEST_DATABASE_URL=postgresql://user:pass@host/db python -m pytest -q tests/test_postgres.py   # deletes rows in that database
python eval/run_eval.py path/to/sample_conversations.jsonl
python scripts/smoke_live.py [--app-url https://your-app]     # needs internet; writes to a throwaway sandbox tenant
```

| File | Covers |
|---|---|
| `test_flows.py` | contract shape, confirmation rules, dates, pincode, STOP, abuse, money requests, reminder, rescue counting, pagination, webhook, restart, takeover, phrasing regressions |
| `test_recovery.py` | lost response, 502 after apply, 500/429, unresolved write, concurrent confirms, rate limiter |
| `test_security.py` | auth, tenant isolation, encryption at rest, redaction, LLM payload |
| `test_postgres.py` | store contract on PostgreSQL |

`test_completion.py` covers STOP across shipments, unsupported requests, next week, rejected pincodes, native-script greetings, brand configuration and TMS limits. `test_eval.py` runs the harness.

## Results (27 Dec 2026)
- Previous verified channel-integration CI run: **111 passed, 1 warning** (PostgreSQL service enabled). The additional WhatsApp retry and Twilio signature tests in the current PR update are pending the next CI run.
- Pilot samples: outcomes 300/300, language 261/265, incorrect writes 0/300. Seen during development.
- Synthetic fixture: 12/12. Smoke test only.
- Not tested: real LLM API, Docker build, live voice, load. No linter is configured.
- Not re-run for these changes: the hosted TMS workflows and the deployed app.

## For a genuine accuracy number
Collect conversations nobody writing the rules has seen, in all four languages, with outcome labels in the same JSONL format, run them once before any tuning, and report that first score.

## Misses found by probing
Fixed, with tests: "yes but not tomorrow" confirmed a booking; "I am free tomorrow" read as a money request; STOP did not cover the customer's other shipment; "deliver to my office" booked without the instruction; a rejected pincode could be followed by a reschedule.
