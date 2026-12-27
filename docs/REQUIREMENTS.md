# Requirement matrix

"Done" means implemented and passing against the mock TMS.

| Req | Files | Status | Tests | Missing, or evidence still needed |
|---|---|---|---|---|
| M1 discovery | `docs/discovery.md` | Done | none (document) | Check it fits 2 pages when rendered |
| M2 TMS client | `app/tms.py`, `app/store.py` | Done | `test_recovery.py`, `test_completion.py`, pagination in `test_flows.py` | Lost-response recovery against a real TMS |
| M3 agent | `agent.py`, `nlu.py`, `copy.py`, `service.py` | Done, rule based | `test_flows.py`, `test_completion.py` | Accuracy on unseen phrasing; reminder timing on the deployment |
| M4 write-back, timeline | `agent.py`, `tms.py`, `store.py` | Done | both | Author reports re-attempt and RTO seen in the hosted TMS; address write not reported verified |
| M5 console | `main.py`, `web/` | Done | API tests | Browser check on the deployment |
| M6 safety | `security.py`, `agent.py`, `main.py` | Done, with limits in `THREAT_MODEL.md` | `test_security.py`, `test_completion.py` | Name and address redaction is heuristic |
| G1 evaluation | `eval/` | Done | `test_eval.py` | Unseen labelled data; real LLM cost; delivery data for rescue |
| G2 brands | `brands.py`, `config/brands.json` | Done; wording override limited to a sign-off | `test_completion.py` | Real brand wording |
| Bonus: pincode | `tms.py`, `agent.py` | Done | both | One live rejected-pincode run |
| Bonus: Hindi, Tamil script | `copy.py` | Done | `test_completion.py` | Native-speaker review |
| Bonus: voice | `voice.py`, `service.py`, `main.py` | Implemented: outbound Twilio speech flow and Exotel Flow call adapter | `test_flows.py` | Provider account configuration |

Customer channels include the built-in web chat, Telegram Bot API and WhatsApp Cloud API adapters. WhatsApp supports approved-template invitations, signed webhook verification, deduplicated inbound messages and agent replies. Twilio speech callbacks and Exotel Flow are implemented for outbound voice.

# Submission checklist

- [ ] Merge the branch, push, and wait for the Vercel deployment to finish.
- [ ] `<APP_URL>/health` returns ok and `eval_endpoints: true`.
- [ ] Vercel Deployment Protection is off for production.
- [ ] `DATABASE_URL`, `APP_SECRET`, `OPS_ADMIN_TOKEN` are set in production.
- [ ] GitHub Actions secrets `APP_URL` and `CRON_SECRET` exist and the `tick` workflow has run green. Without it, reminders do not fire on Vercel.
- [ ] Repo is public and has no `.env` or keys.
- [ ] Database will stay up until 31 January.
- [ ] You can explain `agent.py` and `tms.py` yourself.
- [ ] Submit repo URL, live URL and the 3-line description.
