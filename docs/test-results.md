# Test results

Run on 9 December 2026 in the build environment: Python 3.13, PostgreSQL 16 (local), Node 22,
Chromium through Playwright 1.63. These are the real outputs of that run.

## Kinds of test, kept separate

| Kind | What it proves | Status |
| --- | --- | --- |
| Unit tests | Parsers, chunker, registry validation, retry logic | Run, passed |
| Backend integration tests (real PostgreSQL, real HTTP app) | Every tool through the real gateway and database | Run, passed |
| Mocked Vapi integration tests (`httpx.MockTransport` stand-in for api.vapi.ai) | ESTARA's side of the Vapi API contract: connect, list/select/create assistant, sync, attach, verify, update read-back, retries | Run, passed. **Not** proof that a live Vapi account accepts it |
| Scripted conversation tests (tool level, no language model) | The 15 required scenarios: what the assistant is given to say | Run, passed. Phrasing and tool choice by the model are **not** tested |
| Engine unit tests and the evaluation dataset (real gateway and database, no language model) | Language detection and switching, understanding, references, validator; 23 conversations / 74 turns, 29 validator cases, 11 injected tool failures | Run, passed. The cases were written alongside the engine: a regression baseline, not an independent benchmark |
| Browser tests (built dashboard + running API + seeded database) | Pages, sign-in, roles, simulated call, knowledge workflow, Vapi page (adopt option), buyer memory, call fact check | Run, passed |
| Live Vapi API tests | Real key, real assistant, real sync | **Not run**: no Vapi account available here; the sandbox cannot reach api.vapi.ai |
| Live voice calls | Speech, model behaviour, transfers on a real phone line | **Not run**: needs your Vapi account, a public https API and a phone number |

## Summary

| Check | Result |
| --- | --- |
| Backend tests (`pytest`) | **145 passed**, 0 failed |
| Backend lint (`ruff check app tests`) | passed (it failed on the original repository: 144 errors) |
| Migrations | `alembic upgrade head`, `downgrade 0002_property_gps`, `upgrade head`, `downgrade 0003` / `upgrade head` (0004 down to 0003 and back), `alembic check`: all clean |
| Dataset validator | PASS: 1,182 records, 0 invalid, 0 duplicates |
| Website type check, lint, build | passed, 27 pages (the original repository did not build: `src/lib/types.ts` contained a literal `\n`) |
| Browser test `e2e/smoke.mjs` (desktop 1360 px and iPhone 13) | **16 passed**, 0 failed |
| Browser test `e2e/features.mjs` (desktop) | **10 passed**, 0 failed |
| Start script (`backend/start.sh`: migrate, seed, serve) on an empty database | started; `/api/health` reported migration `0004` |

## Backend tests by file

| File | Tests | Covers |
| --- | --- | --- |
| test_auth_and_permissions | 5 | sign-in, every staff route needs a token, role limits, CORS |
| test_crm_visits_sim | 12 | CRM, visits, simulated call, demo reset |
| test_data_and_money | 4 | currencies, lakh/crore |
| test_imports | 5 | import preview, diff, commit |
| test_sales_intelligence | 4 | scenario library |
| test_search_and_recommend | 10 | search, budgets, recommendations, comparison |
| test_vapi_gateway | 8 | secret, idempotency, rollback of check calls, full sale, isolation, summary |
| test_vapi_sync | 5 | env-based sync/verify/test against a stand-in Vapi |
| **test_integration_manager** | 11 | dashboard connect (refused key never saved, key encrypted), select/create assistant, sync from registry, foreign tools kept, recording off, transfer tool not duplicated, update read-back reports what Vapi did not apply, gateway accepts the generated secret, permissions, history, 429 retries, registry validation, adopt keeps everything but the tool list, prompt opt-in in adopt mode, manage mode, name clash creates an `estara_` copy, step-by-step connection test with a rolled-back backend self-test |
| **test_knowledge** | 7 | pending docs never used, verify then cited passage, fail-closed with follow-up, synonyms and spelling, new version needs re-verification, re-index, dynamic facts from the property table, PDF upload, roles, archive |
| **test_memory_and_matching** | 11 | mandatory hospital filter, honest "no compliant property", strict and flexible budgets, requirement history, inferred marking, returning caller, web identity with name check, number of another buyer never merged, rejected property excluded |
| **test_visits_handoff** | 5 | offered → accepted → requested → scheduled, no confirmation without a time, failed booking never confirms, handoff context, live transfer lifecycle (forwarding → transferred; failed → callback), viewer is read-only |
| **test_conversations** | 15 | the 15 required conversation scenarios, at tool level |
| **test_engine** | 8 | language detection and switching, script digits and place names, understanding, references, transcript audit, result shape, validator name forms |
| **test_evaluation** | 2 (+29 validator cases) | the evaluation dataset with thresholds (factual 100%, validator 100%, decisions ≥ 95%, tools 100%, failure handling 100%, no repeated questions) and 11 injected tool failures; writes [EVALUATION_REPORT.md](EVALUATION_REPORT.md) with `scripts/run_evaluation.py` |

## How to run them

```bash
cd backend
createdb estara_new_test            # or set TEST_DATABASE_URL
python -m pytest -q
ruff check app tests
python ../scripts/run_evaluation.py   # regenerates docs/EVALUATION_REPORT.md

# browser tests: API on :8000 (bash start.sh), built site served on :3000
npx serve frontend/out -l 3000      # or python -m http.server 3000 -d frontend/out
WEB=http://localhost:3000 node e2e/smoke.mjs
WEB=http://localhost:3000 ADMIN_PASSWORD=<SEED_ADMIN_PASSWORD> VAPI_SECRET=<VAPI_WEBHOOK_SECRET> node e2e/features.mjs
```

`e2e/features.mjs` expects a freshly seeded database (it uploads and verifies a document named
"Booking guide").

## Not tested here

- A real Vapi account: connecting a real key, syncing to a real assistant, Vapi accepting every
  field ESTARA sends (in particular `artifactPlan`, `serverMessages` with `transfer-update`, tool
  `server.headers`, and `transferPlan` modes). If Vapi refuses an optional field, the sync applies
  the rest and reports which part was refused.
- Whether Vapi's model calls `consult_buyer` on every turn and speaks only `say`. The post-call
  fact check shows where it did not, but cannot prevent it.
- Hindi and Bengali speech recognition and voices (Vapi transcriber and voice settings).
- Assistants that attach tools through `model.toolRefs` rather than `toolIds`.
- Live voice calls, including whether the model follows the prompt (adaptive answer length, asking
  one question at a time, calling `identify_buyer` before using memory), and live transfers.
- Deployed Render and Supabase services.
