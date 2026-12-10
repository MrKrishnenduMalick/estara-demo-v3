-- ESTARA scheduled jobs on Supabase (free): keep the Render API awake during the day and
-- reset the public demo every 6 hours. Run once in Supabase > SQL Editor after replacing
-- the two placeholders: YOUR-API-ADDRESS and YOUR-INTERNAL-SECRET (Render > estara-api >
-- Environment > INTERNAL_SECRET). Never paste the secret into chat or Git.

create extension if not exists pg_cron;
create extension if not exists pg_net;

-- Remove earlier versions of these jobs so the script can be run again safely.
select cron.unschedule(jobname) from cron.job where jobname in ('estara-ping', 'estara-demo-reset');

-- Every 10 minutes, 03:00-18:59 UTC (08:30-00:29 India time). Render's free plan allows
-- 750 instance hours a month; this keeps the API awake about 16 hours a day (~500 hours).
select cron.schedule(
  'estara-ping',
  '*/10 3-18 * * *',
  $$ select net.http_post(
       url := 'https://YOUR-API-ADDRESS/api/internal/ping',
       headers := '{"Authorization": "Bearer YOUR-INTERNAL-SECRET", "Content-Type": "application/json"}'::jsonb,
       body := '{}'::jsonb,
       timeout_milliseconds := 60000) $$
);

-- Every 6 hours: delete visitor-made demo leads, calls and visits and restore the demo data.
select cron.schedule(
  'estara-demo-reset',
  '15 */6 * * *',
  $$ select net.http_post(
       url := 'https://YOUR-API-ADDRESS/api/internal/demo-reset',
       headers := '{"Authorization": "Bearer YOUR-INTERNAL-SECRET", "Content-Type": "application/json"}'::jsonb,
       body := '{}'::jsonb,
       timeout_milliseconds := 120000) $$
);

-- Check: select jobname, schedule, active from cron.job;
-- History: select * from cron.job_run_details order by start_time desc limit 10;
