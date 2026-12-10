# Deployment, free plans only

The live demo uses four free services:

```
 GitHub (private repo) ──auto-deploy──▶ Render: estara-api  (Python web service, free)
                                    └─▶ Render: estara-web  (static site, free)
 Supabase (free): PostgreSQL database + pg_cron (keep-awake ping, demo reset)
 Vapi (free credit): voice. Calls the API's /api/vapi/tools during a call.
```

No credit card is needed for GitHub, Render's free services or Supabase's free project. Vapi gives
free starting credit; when it runs out, the website switches to the simulated call on its own.

Do these in order:

1. **GitHub.**
   1. Create a private repository and push this code. You don't need to add a remote first: pass
      the address straight to `git push`.
      ```powershell
      git push https://github.com/YOUR-NAME/YOUR-REPO.git main
      ```
   2. Check that `.env` files are not in the repository. `.gitignore` already excludes them.
2. **Supabase.** Create the database. See [supabase.md](supabase.md).
3. **Render.** Create both services from `render.yaml`. See [render.md](render.md).
4. **Supabase again.** Schedule the ping and the demo reset with `supabase/cron.sql`. See
   [supabase.md](supabase.md), step 4.
5. **Vapi.** This step is optional. Create the assistant, store the tool secret as a credential,
   set the keys on Render, then sync the tools. See [vapi-setup.md](vapi-setup.md) and
   [tool-sync.md](tool-sync.md).
6. **Check the deployment.**
   1. Open `https://YOUR-API/api/health`. It should show `"database":"ok"`.
   2. Open the website and complete a simulated call.
   3. Sign in as the manager and find your call under *Calls*.
   4. If you set up Vapi, make one short live call, then open *Voice tools* and check the
      *Used on a real call* column.

**Free-plan limits to know**

- Render's free web service sleeps after 15 minutes without traffic. The first request after
  that takes up to a minute, and the website shows "server is starting up" and retries.
- The Supabase ping keeps the API awake about 16 hours a day. That stays within Render's 750 free
  hours a month.
- Supabase pauses a free project after a week with no activity. The ping counts as activity.
