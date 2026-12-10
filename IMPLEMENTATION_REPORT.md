# ESTARA implementation report

This report covers two releases of work on the existing repository. Release 2 is described first.

# Release 2: architecture improvements using Tara Adamas as the reference

ESTARA was not rebuilt. No table, record, dashboard page or working module was removed. The one
schema change is an additive migration (`0004`). Nothing was deployed, pushed, or sent to a live
Vapi account or to Supabase.

## A. Audit of Tara Adamas: what was adopted

| Adamas pattern (file) | What ESTARA has now | Where |
| --- | --- | --- |
| A single consult tool that returns what to say and the next question (`engine/counsellor.py`) | `consult_buyer`: one call per buyer turn. ESTARA decides and the model phrases. | `backend/app/engine/consultant.py`, tool in `app/vapi/tools_extra.py` |
| Rule-based intents with a priority order (`engine/intents.py`) | 33 intent rules (including the safety guard), several intents per turn, with the underlying concern of an objection | `app/engine/understand.py` |
| Per-call context and reference resolution (`engine/context.py`) | Shortlist, active property, "the second one", project names, "the other one", the previous call's shortlist | `app/engine/context.py`, stored in `calls.state` |
| Language detection, switching and a voice hint (`engine/language.py`) | English, Hindi, Hinglish, Bengali and romanised Bengali; script digits and place names; phrases in each | `app/engine/language.py` |
| Answer validation against evidence (`engine/validate.py`) | Real-estate claim checks (see C), validation before speaking and a post-call transcript audit | `app/engine/validate.py`, `app/vapi/gateway.py` |
| Identity-gated memory (`engine/memory.py`) | Continuity across calls only for verified callers (memory itself existed in release 1) | `consultant._continuity` |
| Ownership marker and conflict prefix (`integrations/tool_registry.py`) | `[ESTARA-managed tool vHASH]` and `estara_` copies of clashing names | `app/integrations/tool_registry.py`, `app/vapi/sync.py` |
| Adopting an existing assistant without rewriting it (`integrations/vapi_manager.py`) | Adopt mode (default: only `toolIds` change), Manage mode, opt-in events and prompt | `app/vapi/sync.py`, `app/integrations/vapi_manager.py` |
| Step-by-step connection test with a real backend self-test (`routers/vapi.py`) | Five steps, the last posting a rolled-back tool call to the public tools address | `VapiManager.test_connection` |
| Scenario evaluation (`scenarios/runner.py`, evals) | Dataset, runner, injected tool failures, metrics report | `backend/evals/`, `app/evals/runner.py`, `tests/test_evaluation.py` |
| Manual live checklist (`VAPI_MANUAL_VERIFICATION.md`) | ESTARA's own version with English, Hindi, Hinglish and Bengali test phrases | `docs/VAPI_MANUAL_VERIFICATION.md` |

**Not adopted.** These are university-specific and have no real-estate meaning:

- eligibility, pathways, finance, hostel, goals and journey;
- the mentor and counselling content;
- student wellbeing and psychology knowledge;
- the university catalogue;
- Adamas's RAG library.

ESTARA keeps its own knowledge base, which only uses verified documents.

## B. Conversation engine

See [docs/CONVERSATION_ENGINE.md](docs/CONVERSATION_ENGINE.md). The engine owns these decisions:

- budget limits, and whether "you said it was X" is a claimed price or a new budget;
- must-haves as hard filters, attached only to the requirement they qualify;
- confirming inferred requirements;
- honest no-match handling, with one suggested change at a time;
- rejected properties, repetition, corrections, visits, handoff and objections.

The Vapi prompt (`estara-prompt-v7-consultant`) tells the model to call `consult_buyer` on each
turn and speak its result.

## C. Validation layer

Validated claim types:

- prices and money in every common form;
- plain numbers and dates;
- availability;
- ready-to-move vs under construction, and possession;
- strict budget;
- "meets your requirement";
- cheaper, costlier and bigger comparisons;
- offers and discounts;
- urgency, scarcity and guarantees;
- site-visit confirmation.

Unsupported sentences are removed before they are returned. When nothing safe is left, the reply
falls back to "no confirmed answer" in the caller's language.

**Limitation.** Vapi's model can still say something else, because speech cannot be intercepted.
The end-of-call audit runs the same checks over the transcript and shows unsupported statements
on the call page (**Fact check**), with a notification. ESTARA does not claim zero hallucinations.

## D. Database (migration `0004_conversation_state`, additive)

`calls.state` (JSONB, default `{}`), `calls.language`, `leads.language`. Upgrade and downgrade
were tested, and `alembic check` is clean.

## E. Dashboard

- **Call page**: caller language, **Fact check** (post-call audit) and **Decisions** (per-turn decisions).
- **Calls list**: the API returns language and flag count.
- **Vapi integration**:
  - an Adopt or Manage choice when selecting an assistant, with the *send call events* option;
  - the mode shown in status;
  - test-connection steps, verify warnings and renamed tools shown.

## F. Defects found and fixed in this release

The first full evaluation run scored 114 of 130 decisions. Each failure was a real defect:

- `stretch_percent` was never saved. This was pre-existing: a flexible budget always used 10%.
- "Flexible up to X" was parsed as a maximum.
- Ready-to-move searches were sent to the FAQ.
- "You said it was 90 lakh" produced no answer.
- Hindi and Bengali city names were not recognised. *Zaroori* was not recognised as "must".
- "Yes, but not a must" was saved as mandatory.
- "A bit high" was not recognised as a price objection.
- "See the first one" was not a visit request.
- "Other options" listed the same homes again.
- A question about a property was saved as a requirement.
- The same question could be asked repeatedly.
- The validator accepted 2026 for 2029. Plain numbers now need an exact match.
- The validator didn't recognise project and spoken property names.
- Adopt mode ignored the administrator's "ESTARA writes the system prompt" choice, while Verify
  still checked the prompt. It now writes only the system message when that is ticked.

## G. Results

| Check | Result |
| --- | --- |
| Backend tests | 145 passed |
| Evaluation ([docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md)) | factual 73/73, validator 29/29, decisions 131/131, tool success 74/74, failure handling 11/11, repeated questions 0 |
| Browser tests | `smoke.mjs` 16/16, `features.mjs` 10/10 |

These evaluation scores are a **regression baseline, not an independent benchmark**. The cases
were written alongside the engine. Add cases from real calls.

## H. Not verified

- **Live Vapi API.** Sync, adopt and verify were tested against a mocked Vapi. The payload shapes
  were checked against Vapi's API reference, which does not say whether a PATCHed `model` is
  merged or replaced. ESTARA always sends it complete. Assistants that attach tools through
  `model.toolRefs` were not tested.
- **Real voice calls.** Whether the model calls `consult_buyer` every turn and speaks only `say`,
  and how it phrases things, were not tested.
- **Hindi and Bengali speech recognition and voices.** These depend on the Vapi transcriber and
  voice settings.
- **Supabase and Render.** Everything ran on a local PostgreSQL 16.

To verify live behaviour, follow [docs/VAPI_MANUAL_VERIFICATION.md](docs/VAPI_MANUAL_VERIFICATION.md).

# Release 1

Work on the existing `estara2.o` repository (FastAPI + PostgreSQL/Supabase + Next.js + Vapi).
The architecture was kept; everything below was added to or fixed in it. ESTARA stays a
single-company system: one company, one inventory, one knowledge base, one assistant, one CRM,
several staff roles. No tenants were introduced.

## 1. What was already working (kept)

- FastAPI API with signed-token sign-in, argon2 passwords, per-route permissions, login rate
  limits, audit log, CORS and security headers.
- Property inventory (1,182 fictional demo records), search, recommendation with labels and
  relaxation steps, comparison, CSV/JSON import with preview and diff.
- CRM: leads, preferences, explainable lead score, forward-only AI stage changes, follow-ups,
  assignment by city and load, call summaries.
- Site-visit slots and booking; AI can only request, staff confirm.
- Vapi tool gateway (`/api/vapi/tools`) with shared-secret check, idempotency per tool-call ID,
  rolled-back "check" calls; end-of-call events; env-based sync/verify/test; 18 tools including the
  550-scenario sales-intelligence library and location/deep-analysis tools.
- Simulated call that runs the same tools without Vapi; public website and dashboard.

## 2. What was broken (fixed)

| Problem | Fix |
| --- | --- |
| The website did not build: `frontend/src/lib/types.ts` contained a literal `\n` in a type | Fixed; type check, lint and build pass |
| CI workflow had two steps joined by a literal `\n` | Split into two steps |
| `ruff check app tests` (run by CI) failed with 144 errors | Now passes (formatting, import order, per-line `noqa` on long prose lines in the scenario table) |
| `tests/test_vapi_sync.py` failed: it expected 15 tools, the code had 18 | Counts now come from the registry |
| Each sync created a **new** transferCall tool (duplicates in Vapi) | One transfer tool per number, reused and updated |
| Sync replaced the assistant's whole tool list, removing tools the admin attached in Vapi | ESTARA replaces only its own tools; others stay attached |
| Model ↔ migration drift on the GPS index (`alembic check` failed) | Index declared on the model |
| README/test-results claimed passing builds and lint that did not pass | Test results rewritten from real runs |

## 3. What was added

### Vapi integration (Adamas-style)

| Responsibility | File |
| --- | --- |
| Vapi REST client: list/get/create/update assistants; list/get/create/update/delete tools; retries on 429 and 5xx with Retry-After; Vapi's error message in every failure | `backend/app/integrations/vapi_api.py` |
| Integration manager: connect (key validated with Vapi before saving, encrypted at rest), test connection, forget key, server settings, list/select/create assistant, inspect and update assistant with read-back (applied vs not applied), sync, verify, test (all or one tool), status, history | `backend/app/integrations/vapi_manager.py` |
| Central tool registry: definitions from the handlers' own declarations, argument validation and coercion, dispatch | `backend/app/integrations/tool_registry.py` |
| Tool-call router: `POST /api/vapi/tools` (now through the registry, per-call rate limit) and `POST /api/vapi/events` (status-update incl. forwarding, transfer-update, end-of-call-report) | `backend/app/vapi/gateway.py` (existing path kept) |
| Dashboard API: `/api/admin/integrations/vapi/*` (status, connect, disconnect, test-connection, settings, assistants, assistant select/create/get/patch, tools, sync, verify, test, per-tool test, history, logs) | `backend/app/routers/integrations.py` |
| Registration | `backend/app/main.py` |
| Sync engine (refactored to take a config from the dashboard or the environment) | `backend/app/vapi/sync.py` |

Webhook authentication works with a Vapi Bearer credential (`credentialId`) or, without one, an
ESTARA-generated secret sent in each tool's `server.headers.Authorization`. The old env-variable
setup and the old `/api/tools/*` endpoints still work and now go through the same manager.

The sync now also sets `artifactPlan.recordingEnabled=false` unless `RECORDING_ENABLED=true`
(Vapi records by default), subscribes to `transfer-update`, and keeps unrelated assistant settings
(model, voice, other artifact-plan fields). If Vapi refuses an optional field, the rest is applied
and the refusal is reported.

### Knowledge and evidence

- Documents (PDF with text, txt, md, csv, pasted text), sectioned chunks with page numbers,
  versions, verification workflow (pending → verified / rejected / outdated, history kept),
  archive/restore, exact re-index, review queue (past review date, property changed since
  verification).
- Retrieval: synonym query rewriting, metadata filtering (property, project, city, type), BM25
  with prefix matching + character-trigram similarity, reranking by coverage, evidence validation
  (≥ 50% of the question's content words), cited passages, fail-closed `not_found` with an
  automatic follow-up task and team notification.
- Dynamic facts (price, availability, possession, offers, construction) always from the property
  table, returned as `authoritative_property_facts`.
- Transcripts, summaries and earlier AI answers are never searched as evidence.
- Files: `backend/app/knowledge/service.py`, `backend/app/routers/knowledge.py`, new tool
  `search_verified_knowledge`.

### Buyer memory and matching

- Requirements with priority (mandatory / strong / flexible / exploratory) and source (explicit /
  inferred); changes supersede and are logged; rejected properties remembered and excluded;
  unanswered questions carried to the next call.
- Identity: caller ID on phone calls; on web calls a match needs the number **and** the name;
  someone else's number is never merged or revealed; recognised records are merged and the old
  one kept with a pointer. Trust ranking prevents a claimed number from outranking its owner.
- Matching: every result checked against must-haves (availability, strict budget, location,
  bedrooms, type, distance to hospital/school/metro… from stored distances, possession date,
  ready to move). Unverifiable = non-compliant. Non-compliant homes are listed as `excluded`,
  never offered. Must-haves are never relaxed. Flexible budgets without a stated ceiling flag
  above-budget results `ceiling_unconfirmed`.
- Files: `backend/app/memory/service.py`, `backend/app/properties/engine.py` (`compliance()`),
  `backend/app/crm/service.py` (`buyer_for`), new tools `identify_buyer`,
  `save_buyer_requirement`.

### Visits, handoff, notifications

- Visit statuses offered → accepted → requested → scheduled (stored as `confirmed`, shown as
  Scheduled) → completed / cancelled / rescheduled / no-show. A visit without a time cannot be
  scheduled or completed. New tool `record_site_visit_interest`. Failed bookings never confirm.
- Handoff: `transfer_to_human` records a transfer event with the buyer, requirements, property,
  objections, unanswered questions and reason; a live transfer only when allowed (not demo, phone
  call, number set); otherwise a callback. Vapi's `forwarding` status marks it *forwarding* (not
  connected); the end-of-call report marks it *transferred*, or *failed* with an automatic
  callback.
- Notifications table + optional `NOTIFY_WEBHOOK_URL` for visit requests, changes, handoffs and
  unanswered questions (no phone numbers sent).

### Prompt

`estara-prompt-v6-memory-evidence`: adaptive answer length (direct for simple questions, full for
recommendations, comparisons, objections and investment questions; no fixed word limit), greet and
introduce once, one question at a time, never mention internal tools, memory and identity rules,
evidence rules, must-haves, budget ceilings, honest handoff wording. Administrators can append
extra instructions from the dashboard; they never replace the core rules.

### Dashboard

- New **Vapi integration** page: status, connect/test/forget key, server and webhook settings,
  assistant list/select/create, assistant settings with applied/not-applied read-back, the tool
  registry with schemas and per-tool tests, sync/verify/test, synchronisation history and recent
  tool calls.
- New **Knowledge** page: upload, list with counts, review queue, document panel (verify / mark
  outdated / reject with notes, new version, re-index, archive), test search showing citations.
- Lead page: **Buyer memory** (requirements by priority, inferred marks, earlier values, identity)
  and **Handoffs to the team** with context.
- Overview: eight KPIs from real data (leads, new enquiries, qualified, active buyers, upcoming
  and completed visits, conversion, call length) and a *Needs attention* list.
- Visits: new statuses and labels, visits without a time listed separately.
- Navigation entries for the new pages, gated by permission.

### Security

- Vapi key encrypted at rest (Fernet, `SECRETS_ENCRYPTION_KEY`), validated before saving, never
  returned (only its last 4 characters); generated webhook secret also encrypted.
- Row Level Security enabled on every public table (no policies: Supabase REST roles get nothing).
- New **viewer** role (read-only); new permissions `knowledge.read/manage/verify`; all checked
  server-side; integration endpoints need `tools.manage`.
- Tool arguments validated against the registry schema; per-call tool rate limit.
- Recording off by default; optional transcript retention purge; phone numbers truncated in
  transfer records and not sent to webhooks or shown in tool logs.
- Audit log entries for every integration and knowledge action.

## 4. Database changes (migration `0003`, additive)

New tables: `buyer_requirements`, `knowledge_documents`, `knowledge_chunks`,
`knowledge_verifications`, `transfer_events`, `notifications`, `integration_configs`,
`integration_runs`. New columns on `leads`: `identity_method`, `identity_verified_at`,
`merged_into_id`. `site_visits.scheduled_at` nullable with a check that booked statuses have a
time. Check constraints on the new closed sets. RLS on all tables. Upgrade, downgrade and
re-upgrade were run; `alembic check` reports no drift.

## 5. Tests performed and results

All run here; details in [docs/test-results.md](docs/test-results.md).

- Backend: **99 passed** (53 existing, 46 new), real PostgreSQL 16.
- Lint: `ruff check app tests` passes. Website: type check, lint and build pass (27 pages).
- Browser: `e2e/smoke.mjs` 16/16 (desktop and phone), new `e2e/features.mjs` 8/8.
- Start script on an empty database: migrated to `0003`, seeded, served.

Mocked Vapi tests prove ESTARA's side of the API contract only. **No live Vapi API call and no
live voice call was made**: there was no Vapi account available, and this environment cannot
reach api.vapi.ai. Conversation tests run the 15 required scenarios at the tool level; they do not
test the language model's phrasing or tool choice.

## 6. Known limitations

- Live Vapi behaviour is untested here: field acceptance (`artifactPlan`, `server.headers`,
  `transfer-update`, `transferPlan` modes on your telephony) must be confirmed with **Verify in
  Vapi** and a real call after you connect.
- Vapi does not report whether a phone transfer actually connected; ESTARA marks *transferred*
  only when the call ends as forwarded, otherwise *failed* plus a callback.
- Knowledge retrieval is lexical (BM25 + trigram), not neural embeddings; paraphrases that share
  no words with the document can be missed (the result is then `not_found`, not a guess). Scanned
  PDFs need text extraction first.
- Proximity rules work only where the property data has a distance for that kind of place; in the
  demo data many properties have none, so they correctly fail a mandatory proximity rule.
- Identity matching on web calls uses phone + first name; it prevents casual disclosure but is not
  strong authentication. Do not keep sensitive personal data in buyer memory.
- Adaptive answer length and natural conversation depend on the model following the prompt.
- The simulated call's rule-based understanding does not use the new memory tools (identity,
  requirements, knowledge); the live Vapi path does.
- Notification webhook delivery is best effort with no retry queue.
