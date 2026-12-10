# ESTARA setup guide

How to run ESTARA on your computer, connect it to Supabase and Vapi, test it and deploy it.
More detail for each step is in [docs/](docs/).

## 1. What you need

- Python 3.12 or 3.13, Node 20 or newer, Git
- PostgreSQL 16 locally, **or** a Supabase project
- For live voice: a Vapi account and a public https address for the API (Render, or a tunnel
  such as `cloudflared tunnel --url http://localhost:8000` while developing)

## 2. Database

**Local PostgreSQL**

```bash
createuser -s estara            # or create a user with a password in psql
createdb -O estara estara
```

**Supabase**: Project > Connect > *Session pooler* URI. Use it as `DATABASE_URL` (a
`postgres://` address works; ESTARA adds the driver name). Never put the service-role key in the
website: the website talks only to the ESTARA API. See [docs/supabase.md](docs/supabase.md).

Migrations are additive and version-controlled in `backend/alembic/versions/`:

| Revision | Adds |
| --- | --- |
| 0001 | the original schema (21 tables) |
| 0002_property_gps | property coordinates |
| 0003 | buyer requirements, knowledge base, transfer events, notifications, integration settings and history, lead identity, Row Level Security on every table |
| 0004_conversation_state | `calls.state` (per-call conversation state and the post-call fact check), `calls.language`, `leads.language` |

`0003` changes no existing data. It can be rolled back with `alembic downgrade 0002_property_gps`
(offered/accepted visits without a time are then marked cancelled).

## 3. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate            # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
cp .env.example .env                 # then edit it
```

Required in `.env`:

| Setting | Value |
| --- | --- |
| `DATABASE_URL` | your database |
| `SESSION_SECRET` | 32+ random characters: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `SECRETS_ENCRYPTION_KEY` | 32+ random characters (encrypts the Vapi key saved from the dashboard) |
| `SEED_ADMIN_PASSWORD` | the administrator's password (`owner@estara-demo.com`) |
| `CORS_ORIGINS` | the website address, `http://localhost:3000` locally |
| `INTERNAL_SECRET` | secret for the scheduled ping (transcript retention) |

Useful optional settings: `RECORDING_ENABLED` (default `false`), `TRANSCRIPT_RETENTION_DAYS`,
`NOTIFY_WEBHOOK_URL`, `HUMAN_TRANSFER_NUMBER`, `DEMO_MODE` (set `false` for real use: live
transfers allowed, demo accounts not offered). All settings are documented in
`backend/.env.example`.

Start it (migrates, seeds roles and the admin, loads the demo data into an empty database, serves):

```bash
bash start.sh                        # http://localhost:8000/api/health
```

On Windows without bash: `python -m alembic upgrade head`, then `python -m app.demo.seed --auto`,
then `python -m uvicorn app.main:app --port 8000`.

## 4. Website and dashboard

```bash
cd frontend
cp .env.example .env.local           # NEXT_PUBLIC_API_URL=http://localhost:8000
npm ci
npm run dev                          # http://localhost:3000
```

Production build: `npm run build` writes a static site to `frontend/out`.

Sign in at `/login/`: administrator `owner@estara-demo.com` with `SEED_ADMIN_PASSWORD`; demo
manager and agent accounts use `DEMO_PASSWORD`. Add real staff on **Team** with the roles
administrator, sales manager, sales agent or viewer.

## 5. Connect Vapi (from the dashboard)

1. Make the API reachable over https and set `PUBLIC_BASE_URL` (Render does this for you), or
   enter the address on the Vapi integration page.
2. Sign in as the administrator and open **Vapi integration**.
3. **Connect**: paste the Vapi *private* API key. It is checked with Vapi, then stored encrypted.
4. **Choose the assistant** (or create one).
5. **Sync tools**, then **Verify in Vapi**. Both are recorded in the history with any error.
6. **Test all tools**, then make a real call from *Talk to Priya* (add the Vapi public key on the
   same page first).

Step by step, with the alternative environment-variable setup: [docs/vapi-setup.md](docs/vapi-setup.md).
Tool registry and command-line sync: [docs/tool-sync.md](docs/tool-sync.md).

## 6. Load your company's data

- **Properties**: Import data (CSV/JSON with automatic column mapping, preview, then commit). See
  [docs/import.md](docs/import.md). To start from an empty inventory, set `DEMO_MODE=false` before
  the first start, or use the demo reset only in demo mode (it touches demo rows only).
- **Knowledge**: upload brochures, policies, FAQs and project updates on **Knowledge**, then verify
  each one. Only verified documents are used. See
  [docs/knowledge-and-memory.md](docs/knowledge-and-memory.md).
- **Common answers**: Settings > Answers to common questions.

## 7. Tests

```bash
cd backend
createdb -O estara estara_new_test   # or set TEST_DATABASE_URL
python -m pytest -q                  # 145 tests
python ../scripts/run_evaluation.py  # evaluation report: docs/EVALUATION_REPORT.md
ruff check app tests
cd ../frontend && npm run typecheck && npm run lint && npm run build
```

Browser tests and what is and is not covered: [docs/test-results.md](docs/test-results.md).

## 8. Deploy

The Render Blueprint (`render.yaml`) creates the API and the static site; it generates
`SESSION_SECRET`, `SECRETS_ENCRYPTION_KEY`, `INTERNAL_SECRET`, `VAPI_WEBHOOK_SECRET` and
`SEED_ADMIN_PASSWORD`. Set `DATABASE_URL` (Supabase) and `CORS_ORIGINS`. `supabase/cron.sql` sets
up the scheduled ping. Full steps: [docs/deployment.md](docs/deployment.md).

Nothing in this guide pushes code, changes a live Vapi assistant or touches production data on
its own: those happen only when you run the steps above.
