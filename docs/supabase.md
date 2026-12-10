# Supabase (database and scheduled jobs)

ESTARA uses Supabase only for its PostgreSQL database and for the `pg_cron` scheduler. Sign-in is
handled by ESTARA's own API, so Supabase Auth is not used.

1. **Create the project.**
   1. Go to supabase.com and choose **New project** (Free plan).
   2. Pick the region nearest your buyers, for example Mumbai.
   3. Choose a strong database password and save it in your password manager.
2. **Copy the connection string.**
   1. Choose **Connect**, then **Session pooler**, then copy the URI. It looks like
      `postgresql://postgres.abcd:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`.
   2. Replace `[YOUR-PASSWORD]` with your password. This full URI is your `DATABASE_URL`. Use the
      session pooler (port 5432): it works from Render's free plan, which has no IPv6.
   3. Paste the URI only into Render's environment settings or your local `backend\.env`, never
      into chat or Git.
3. **Tables.** You don't create any. The API runs its migrations (`alembic upgrade head`) every
   time it starts, then loads the demo data if the database is empty.
4. **Scheduled jobs**, once the API is live on Render.
   1. In Render, open **estara-api**, then **Environment**, and copy `INTERNAL_SECRET`.
   2. In Supabase, open **SQL Editor** and paste in `supabase/cron.sql`.
   3. Replace `YOUR-API-ADDRESS` with the API's address without `https://`, for example
      `estara-api.onrender.com`.
   4. Replace `YOUR-INTERNAL-SECRET` with the secret you copied.
   5. Choose **Run**.
   6. Check the jobs with `select jobname, schedule, active from cron.job;`. You should see
      `estara-ping` and `estara-demo-reset`.
5. **Backups.** The free plan has no automatic backups you can download. For a demo that's fine:
   the demo data can always be rebuilt. For real client data, see
   [production-upgrade.md](production-upgrade.md).
