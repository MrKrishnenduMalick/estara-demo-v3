# ESTARA Sales Intelligence Upgrade

## Architecture retained

Vapi remains the only LLM/conversation layer. Priya selects Function tools; the existing
FastAPI gateway runs their backend handlers and business logic. No secondary LLM, external
AI agent, or additional AI API key is introduced.

## Sales scenario library

`backend/app/sales/intelligence.py` defines 110 situation archetypes expanded across five
buyer contexts, producing **550 scenario IDs**. Categories include price/value, trust,
location, property features, availability/possession, family/lifestyle, investment, financing,
comparison/decision, readiness/follow-up, and conversation recovery.

The `sales_intelligence` Vapi tool returns a matched scenario, strategy, principles and
conversation state. It does not return property facts. Priya must use existing property tools
for verified information.

## Interrupt and resume state contract

Vapi conversation context carries:

- `active_tree`
- `active_node`
- `paused_stack` (tree/node/context frames)
- `context`

When the buyer changes topic, the tool returns a paused frame and switches to the new tree.
When an interruption is complete, call the same tool with `tree_complete=true` to pop and
resume the previous tree. State events are recorded in the CRM event history. The assistant
must preserve the returned state in the conversation context; backend event history is audit
evidence, not a replacement for the state arguments.

## Added Vapi tools

- `sales_intelligence`: scenario matching, strategy and resumable tree-state contract.
- `property_location_intelligence`: coordinate/source/verification plus existing connectivity
  and landmarks.
- `property_deep_analysis`: explainable buyer-fit score, strengths, limitations and missing data.

## Synthetic GPS policy

Dataset generator now creates city-anchor-offset coordinates for fictional listings. The
coordinates are approximate demo pins, not geocoded property addresses; `location_source`
is `synthetic_city_anchor_offset` and `location_verified=false`. Priya must say the demo
pin is synthetic when relevant and must not invent routes or travel times.

## Database rollout

Apply `supabase/migrations/20261130_property_synthetic_gps.sql` in Supabase SQL Editor before
deploying the backend. Property imports accept latitude, longitude, location_source and
location_verified. Regenerate the demo dataset with `python dataset/generate.py` and validate
with `python dataset/validate.py` before reimporting it, so GPS values populate the database.

## Vapi sync

After deploying the backend, sync the assistant's tool definitions and prompt using the existing
Vapi sync workflow described in `docs/tool-sync.md`. The sync creates/updates tools from the
backend definitions and attaches them to Priya; do not hand-edit managed definitions in Vapi.

## Limitations / verification

Synthetic GPS is intentionally not street-level accurate. Nearby facilities remain synthetic
dataset descriptions. Live geocoding, Places lookup, routing/travel-time estimates, and
verified review sources are not added in this change. Run backend tests, dataset validation,
frontend checks and Vapi `sync | verify | test` after rollout.
