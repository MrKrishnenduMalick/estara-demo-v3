# Local development

## 1. A database

Pick one.

**A. Supabase (nothing to install).**
1. Create a free project at supabase.com.
2. Open **Connect**, then copy the **Session pooler** URI.
3. Replace `[YOUR-PASSWORD]` in the URI with your database password.

**B. PostgreSQL on your computer.**
1. Install PostgreSQL 16 from postgresql.org.
2. In *SQL Shell (psql)*, run:
   ```sql
   create user estara with password 'estara';
   create database estara owner estara;
   create database estara_test owner estara;
   ```
3. Your URL is `postgresql+psycopg://estara:estara@localhost:5432/estara`.

## 2. Settings

```powershell
copy backend\.env.example backend\.env
copy frontend\.env.example frontend\.env.local
notepad backend\.env
```

In `backend\.env`, set these three values:

- `DATABASE_URL`: the URL from step 1.
- `SESSION_SECRET`: a long random string. To make one, run:
  `py -c "import secrets; print(secrets.token_urlsafe(48))"`
- `SEED_ADMIN_PASSWORD`: a password of your choice for owner@estara-demo.com.

Leave the Vapi values empty: the simulated call works without them.

## 3. Run the API

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head
python -m app.demo.seed --auto
uvicorn app.main:app --reload --port 8000
```

- The first seed imports the 1,182 properties and creates 40 demo leads. It takes about 30 seconds.
- Check that it's running: open http://localhost:8000/api/health. It should say `"status":"ok"`.
- Mac and Linux can do all of the above in one step with `bash backend/start.sh`.

## 4. Run the website

Open a second terminal:

```powershell
cd frontend
npm run dev
```

Open http://localhost:3000.

- **Simulated call:** go to *Talk to Priya*.
- **Dashboard:** choose *Sign in*, then *Use sales manager*.

## 5. Checks

```powershell
# API tests (needs an empty test database)
cd backend
$env:TEST_DATABASE_URL = "postgresql+psycopg://estara:estara@localhost:5432/estara_test"
python -m pytest -q
ruff check app tests

# Website
cd ..\frontend
npm run typecheck
npm run lint
npm run build

# Dataset
cd ..
py dataset\validate.py

# Browser test (needs the API and a built site; run "npx serve out -l 3000" in frontend first)
npm install --no-save playwright
npx playwright install chromium
node e2e\smoke.mjs
```

- The tests wipe their database on every run, so never point `TEST_DATABASE_URL` at real data.
- The browser test creates a lead called "Test Buyer". A demo reset removes it.
