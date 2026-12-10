# Troubleshooting

| What you see | Why | Fix |
| --- | --- | --- |
| Website says "server is starting up" | Render's free API was asleep | Wait up to a minute; the site retries. Schedule `supabase/cron.sql` to keep it awake |
| Sign-in works, then every page fails with a network error | `CORS_ORIGINS` doesn't match the website address exactly | In Render, set `CORS_ORIGINS` to the website's address: `https://`, no trailing slash |
| Website calls `localhost:8000` in production | `NEXT_PUBLIC_API_URL` was missing at build time | Set it on **estara-web**, then **Clear build cache & deploy** |
| API deploy fails: `could not translate host name` or `Network is unreachable` | Direct Supabase address (IPv6) used | Use the **Session pooler** URI (port 5432) |
| API deploy fails: `password authentication failed` | Wrong database password in the URI | Reset it in Supabase > Database > Settings and update `DATABASE_URL` |
| API deploy fails: `SESSION_SECRET must be at least 32 characters` | Secret too short or empty | Let Render generate it, or paste a 48-character random string |
| owner@estara-demo.com can't sign in | `SEED_ADMIN_PASSWORD` wasn't set before the first start | Set it on Render, then restart: the account is created on start |
| Voice card says live voice is not configured | One of the Vapi values is missing | Set `VAPI_PUBLIC_KEY` and `VAPI_ASSISTANT_ID` on Render (see [vapi-setup.md](vapi-setup.md)) |
| Voice call starts but Priya says she can't look anything up | Tools not synced, wrong credential, or the API was asleep | Dashboard > Voice tools: **Test the gateway**, then **Sync**, then **Verify** |
| Tools page shows "drift" | Someone changed a tool in Vapi by hand | Choose **Sync to Vapi** again |
| Voice paused for 6 hours | Vapi reported no credit | Add credit in Vapi or wait; the simulated call keeps working |
| Import preview shows many invalid rows | Required columns not matched | Fix the matching list on the import page, or download the error CSV |
| Tests fail with `database ... does not exist` | No test database | Create `estara_test` and set `TEST_DATABASE_URL` |
| `Activate.ps1 cannot be loaded` on Windows | PowerShell policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |

To see what's happening, open Render > **estara-api** > **Logs**. The health page
`/api/health` shows the database status, the migration version and whether Vapi is configured.
