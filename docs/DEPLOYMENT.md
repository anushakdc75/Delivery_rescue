# Deployment

## 1. Verify the sandbox first (10 minutes)
```bash
pip install -r requirements.txt
python scripts/smoke_live.py
```
If anything fails, fix it before deploying. The likeliest places: `rows_of`, `serviceable` and `applied` in `app/tms.py`, which assume response shapes.

## 2. Vercel + free PostgreSQL (e.g. Neon)
1. Push the repo to a public GitHub repository.
2. Create a PostgreSQL database and copy its connection string.
3. Import the repo in Vercel. Set `APP_ENV=production`, `APP_SECRET`, `OPS_ADMIN_TOKEN`, `CRON_SECRET`, `DATABASE_URL`, `ENABLE_EVAL_ENDPOINTS=true`. Generate secrets with `python -c "import secrets;print(secrets.token_urlsafe(32))"`.
4. Turn Deployment Protection off for production, or the tests get a login page.
5. In GitHub add Actions secrets `APP_URL` and `CRON_SECRET` so the tick workflow runs.
6. Optional ingestion: set `TMS_API_KEY`; optionally register the webhook with `POST /v1/webhooks {"url": "<APP_URL>/api/webhooks/ndr?token=<WEBHOOK_SECRET>"}`.
7. Verify: `curl <APP_URL>/health`, then `python scripts/smoke_live.py --app-url <APP_URL>`.

## Alternative: one container with a disk
```bash
docker build -t rescue . && docker run --env-file .env -p 8000:8000 -v rescue-data:/data rescue
```
The volume is required, otherwise conversations are lost on restart. Free tiers that sleep will miss reminders and may time out the tests.

## Keep it up until 31 January
Check `/health` with an uptime monitor. Do not rotate `APP_SECRET`: stored data becomes unreadable.
