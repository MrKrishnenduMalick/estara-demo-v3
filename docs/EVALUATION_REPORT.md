# ESTARA evaluation report

Generated 2026-12-09 19:57 UTC by `scripts/run_evaluation.py` (the same code as `tests/test_evaluation.py`). Real gateway, real database (Kolkata + Howrah slice), no mocks inside ESTARA. **The language model is not part of this evaluation**: it measures the decisions and answers ESTARA hands to Vapi, not how Vapi's model phrases them.

## Headline

| Metric | Result | What it means |
|---|---|---|
| Factual accuracy of answers | 73/73 (100.0%) | Answers whose every claim is supported by evidence rebuilt from the database (independent of the engine's own evidence) |
| Validator accuracy | 29/29 (100.0%) | Labelled true/false claims the validator judged correctly |
| Decision accuracy | 131/131 (100.0%) | Expected decisions met (action, property, budget, must-haves, memory, visit, handoff, language) |
| Turns fully passed | 74/74 (100.0%) | Every check and the fact check on the turn |
| Tool execution success | 74/74 (100.0%) | Gateway tool calls in the conversations that returned a result |
| Tool failure handling | 11/11 (100.0%) | Injected failures handled safely |
| Questions asked more than twice | 0 | |

23 conversations, 74 turns.

**How to read this.** The cases were written by the same developer as the engine, while building it, so a perfect score here is a regression baseline, not an independent benchmark. The first full run found 16 failed decisions (114/130) and repeated questions; each was a real defect and was fixed (see IMPLEMENTATION_REPORT.md). Add cases from real calls to keep it honest.

## By category

| Category | Turns | Fully passed |
|---|---|---|
| budget | 7 | 7 |
| comparison | 2 | 2 |
| handoff | 3 | 3 |
| incorrect_previous_answer | 3 | 3 |
| language | 13 | 13 |
| long_conversation | 21 | 21 |
| mandatory | 5 | 5 |
| objection | 6 | 6 |
| returning_buyer | 5 | 5 |
| site_visit | 5 | 5 |
| unsupported_facts | 4 | 4 |

## Tool failure cases

| Case | Handled safely | Detail |
|---|---|---|
| unknown tool | yes | HTTP 200, Unknown tool delete_all_leads |
| argument of the wrong type | yes | ['bedrooms must be a whole number'] |
| required argument missing | yes | ['message is required'] |
| tool raises an exception | yes | safe error returned, no internal detail, next call works |
| wrong webhook secret | yes | HTTP 401 |
| malformed request body | yes | HTTP 400 |
| retried tool call (same id) | yes | 1 follow-up(s) created |
| model stuck in a tool loop | yes | statuses ['ok', 'ok', 'ok', 'ok', 'ok', 'error'] |
| Vapi rejects one tool during sync | yes | the other tools synced, the failure is reported and recorded, nothing claimed |
| Vapi key revoked | yes | Vapi GET /assistant: HTTP 401 Invalid Key |
| Vapi unreachable | yes | Could not reach Vapi (ReadTimeout) |

## Failures

None.

## Not measured here

- How Vapi's language model phrases `say`, whether it adds facts, and whether it calls `consult_buyer` on every turn. These need live calls (docs/VAPI_MANUAL_VERIFICATION.md). Each call's transcript is audited after the call for claims without evidence.
- Speech recognition of Hindi, Hinglish and Bengali, and Hindi/Bengali text-to-speech.
- Live Vapi API behaviour (the Vapi integration is tested against a stand-in API).
