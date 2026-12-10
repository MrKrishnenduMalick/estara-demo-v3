# ESTARA

ESTARA is an AI sales assistant for property developers and brokers. Its agent, **Priya**, answers
buyer enquiries by voice (Vapi) or chat. She works through the buyer's needs, recommends properties
from your own approved listings, handles objections honestly and books a site visit request. Your
team then confirms the visit in the dashboard and gets a clear summary of each call.

This repository is a complete demo, safe to share publicly. Everything in it is fictional: 1,182
properties in 33 cities across 8 countries, the developers and projects, and all the people. It
runs on free plans only: GitHub, Render, Supabase and Vapi's free credit.

| Part | Where | What it is |
| --- | --- | --- |
| `backend/` | Render web service (Python 3.12, FastAPI) | API, rules, CRM, the Vapi tool gateway, the simulated call |
| `frontend/` | Render static site (Next.js static export) | Public website, the "Talk to Priya" page, staff dashboard |
| `dataset/` | in the repo | Generator, validator and the 1,182-property dataset (JSON and CSV) |
| `vapi/` | for review | Exported tool definitions (`tools.json`) and Priya's instructions (`assistant_prompt.md`); regenerate with `python scripts/export_vapi.py` |
| `supabase/cron.sql` | Supabase SQL editor | Keep-awake ping and demo reset every 6 hours |
| `render.yaml` | Render Blueprint | Creates both Render services in one go |
| `e2e/smoke.mjs` | your machine or CI | Browser test of the whole demo, at desktop and phone width |

## Honesty rules built into the code

- Priya has no facts of her own. Every price, date, size and availability she says comes from a
  tool that reads the database. Tool answers are ready-to-speak text (lakh, crore, AED, £), so the
  language model never makes up a number.
- A budget marked maximum, fixed or preferred is never exceeded. A flexible budget may stretch, by
  10% by default, and Priya says so when it does. When she widens the area, bedroom count or type
  to find a match, she says that too.
- Lead scores and stage changes follow fixed, explainable rules. The AI can move a lead forward,
  but never into the staff-only stages (completed visit, negotiation, converted, lost).
- The AI can only request a site visit. A signed-in staff member confirms it.
- In demo mode, a request to speak to a human books a callback instead of dialling anyone.
- Company answers come only from documents a staff member has verified, with a citation. If
  nothing covers a question, Priya says she has no confirmed answer and the team gets a task.
  Call transcripts and earlier AI answers are never treated as evidence.
- A buyer's must-haves (a hospital within 3 km, possession by a date, a strict budget) are hard
  filters: a property that fails one, or can't be shown to meet it, is never offered as a match.
- Buyers are remembered across calls (caller ID, or phone number plus name on the web), with a
  history of every change to their requirements. Earlier details are used only once identity is
  verified.
- The business decisions are made by a deterministic engine, not the language model: budget,
  must-haves, which property "the second one" is, what is true about it, and the next step.
  Replies are checked against the records before they are spoken. Each call's transcript is
  fact-checked afterwards, and unsupported statements are flagged for the team. This reduces
  wrong answers; it does not guarantee there are none.
- Priya understands and replies in English, Hindi, Hinglish and Bengali.

## Start here

- **Setup guide (local, Supabase, Vapi, tests, deploy): [SETUP_GUIDE.md](SETUP_GUIDE.md)**
- **What changed in this release: [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md)**
- Connect Vapi from the dashboard: [docs/vapi-setup.md](docs/vapi-setup.md)
- Knowledge, evidence and buyer memory: [docs/knowledge-and-memory.md](docs/knowledge-and-memory.md)
- Conversation engine and answer validation: [docs/CONVERSATION_ENGINE.md](docs/CONVERSATION_ENGINE.md)
- Live checklist for your Vapi assistant: [docs/VAPI_MANUAL_VERIFICATION.md](docs/VAPI_MANUAL_VERIFICATION.md)
- Evaluation results: [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md)

- Run it on your computer: [docs/local-development.md](docs/local-development.md)
- Put it online for free: [docs/deployment.md](docs/deployment.md), which links to the Supabase,
  Render and Vapi guides
- Show the demo to someone: [docs/demo.md](docs/demo.md)
- How it fits together: [docs/architecture.md](docs/architecture.md)

All guides are in [docs/](docs/):

- [installation](docs/installation.md)
- [local development](docs/local-development.md)
- [deployment](docs/deployment.md)
- [Supabase](docs/supabase.md)
- [Render](docs/render.md)
- [Vapi setup](docs/vapi-setup.md)
- [tool sync](docs/tool-sync.md)
- [dataset](docs/dataset.md)
- [import](docs/import.md)
- [demo](docs/demo.md)
- [architecture](docs/architecture.md)
- [troubleshooting](docs/troubleshooting.md)
- [sales intelligence upgrade](docs/sales-intelligence-upgrade.md)
- [production upgrade](docs/production-upgrade.md)
- [test results](docs/test-results.md)

## Demo sign-ins

| Role | Email | Password |
| --- | --- | --- |
| Sales manager | manager@estara-demo.com | `DEMO_PASSWORD`, default `EstaraDemo2026!` (shown on the sign-in page in demo mode) |
| Sales agent | agent@estara-demo.com | the same |
| Administrator | owner@estara-demo.com | `SEED_ADMIN_PASSWORD`, which is private and never published |

## Status

Tested here on 9 December 2026 (details in [docs/test-results.md](docs/test-results.md)):

- Backend: 145 tests pass against PostgreSQL 16. They include mocked Vapi integration tests, the
  15 required conversation scenarios and the evaluation dataset. Lint passes, and the migrations
  check clean.
- Evaluation: factual 73/73, decisions 131/131, validator 29/29, tool failures handled 11/11. This
  is a regression baseline written alongside the engine, not an independent benchmark.
- Dataset: the validator passes.
- Website and dashboard: type check, lint and build pass.
- Browser tests: `e2e/smoke.mjs` 16 of 16 and `e2e/features.mjs` 10 of 10, against a local
  database.

Not live-tested:

- **Live Vapi and voice.** This includes whether the model follows `consult_buyer`, and Hindi and
  Bengali speech recognition. Use [docs/VAPI_MANUAL_VERIFICATION.md](docs/VAPI_MANUAL_VERIFICATION.md).
- **The deployed Render and Supabase services.** These need your accounts and keys.
  [docs/deployment.md](docs/deployment.md) has the exact steps.
