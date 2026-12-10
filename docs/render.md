# Render (API and website)

`render.yaml` describes both services, so Render creates them together as one Blueprint.

1. **Sign in.** Sign in to render.com with GitHub and allow it to read your ESTARA repository.
2. **Create the Blueprint.**
   1. Choose **New**, then **Blueprint**, and pick the repository.
   2. Render reads `render.yaml` and lists **estara-api** (free web service) and **estara-web**
      (static site).
3. **Fill in the values Render asks for.** You don't know the two Render addresses yet: put any
   placeholder in for now and fix them in steps 5 and 6.
   - `DATABASE_URL`: the Supabase session pooler URI ([supabase.md](supabase.md)).
   - `CORS_ORIGINS`: the website's address, for example `https://estara-web.onrender.com`.
   - `NEXT_PUBLIC_API_URL`: the API's address, for example `https://estara-api.onrender.com`.
   - The Vapi values can stay empty for now.
4. **Apply.**
   1. Choose **Apply**.
   2. The API build takes about 3 minutes. Its first start loads the dataset, which takes about
      30 to 60 seconds.
   3. Check `https://YOUR-API/api/health`.
5. **Fix the website's API address.**
   1. Copy the real addresses from each service's page.
   2. In **estara-web**, open **Environment** and set `NEXT_PUBLIC_API_URL` to the API address.
   3. Choose **Manual Deploy**, then **Clear build cache & deploy**. The address is built into the
      site, so it needs a rebuild.
6. **Fix the API's allowed origin.**
   1. In **estara-api**, open **Environment**.
   2. Set `CORS_ORIGINS` to the website address, with no trailing slash.
   3. Save. The service restarts.
7. **Find the administrator password.** In **estara-api**, open **Environment** and reveal
   `SEED_ADMIN_PASSWORD`. That's the password for owner@estara-demo.com.

Render fills in these values itself. Don't paste them anywhere:

- `SESSION_SECRET`, `INTERNAL_SECRET`, `VAPI_WEBHOOK_SECRET` and `SEED_ADMIN_PASSWORD` are
  random values Render generates.
- `PUBLIC_BASE_URL` is read from Render's own `RENDER_EXTERNAL_URL`.

**Updates.** Every push to `main` redeploys both services. Database migrations run on start.
