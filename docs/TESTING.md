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

## Results (27 Dec 2026)
- `pytest`: 56 passed, 1 skipped (PostgreSQL test without a URL).
- PostgreSQL (embedded server): store test passed; 49 flow and recovery tests passed (restart test excluded, it is SQLite-specific).
- Samples: 300/300 (see the caveat in the README).
- Browser check: console sign-in, takeover, reply and customer chat STOP at 390 px, no console errors.
- `smoke_live.py`: rehearsed against the mock only. **Not run against the real sandbox.**
- Not tested: real LLM API, Docker build, Vercel build, GitHub workflows, load.

## Misses found by probing phrases outside the samples
Fixed, with tests: "yes but not tomorrow" confirmed the booking; "I am free tomorrow" read as asking for something free; "cancel nahi karna" read as cancel; "mat bhejo message" not treated as STOP.

Still not understood (the agent asks again, then hands off after 3): "next week", "send it to my office instead", "leave it with the guard", "I already paid". Treat unseen-phrasing accuracy as unmeasured.
