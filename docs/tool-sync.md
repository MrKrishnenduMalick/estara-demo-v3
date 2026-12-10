# Tool sync

Every tool Vapi may call is declared once, next to its handler, with the `@tool` decorator in
`backend/app/vapi/tools.py` and `backend/app/vapi/tools_extra.py`. The central registry
(`backend/app/integrations/tool_registry.py`) reads those declarations and is the single source
for:

- the function definitions the sync sends to Vapi,
- argument validation in the gateway (unknown fields dropped, "3" becomes 3, "yes" becomes
  true; a missing required field or a value outside an enum is returned to the model as
  `invalid_arguments` and never reaches the handler),
- the dashboard's tool list and per-tool tests.

`vapi/tools.json` is an export for reading only (`python scripts/export_vapi.py`).

The 23 tools: consult_buyer (the conversation engine, called on every buyer turn; see
[CONVERSATION_ENGINE.md](CONVERSATION_ENGINE.md)), search_properties, recommend_properties, compare_properties, get_property_details,
get_buyer_profile, update_buyer_profile, identify_buyer, save_buyer_requirement, record_insight,
qualify_buyer, sales_intelligence, search_verified_knowledge, get_faq_answer,
property_location_intelligence, property_deep_analysis, record_site_visit_interest,
get_visit_slots, book_site_visit, change_site_visit, request_callback, create_follow_up,
transfer_to_human. The sync also attaches Vapi's endCall tool, and one transferCall tool when a
transfer number is set outside demo mode.

Not exposed to Vapi, on purpose: confirming or completing visits, moving a lead into
negotiation, converted or lost, deleting anything, imports, knowledge verification and any Vapi
configuration. Those are staff actions in the dashboard.

## From the dashboard (easiest)

Sign in as **owner@estara-demo.com**: syncing needs the administrator. Then open
**Vapi integration** (connection, assistant, sync, verify, tests and history; see
[vapi-setup.md](vapi-setup.md)). The older **Voice tools** page offers the same three buttons.

1. **Test the gateway.** This calls every tool through ESTARA's own endpoint, with the secret,
   and records pass or fail. It works even before Vapi is set up.
2. **Sync to Vapi.**
   - It creates the tools that are missing and updates the ones that changed.
   - It deletes old ESTARA tools that point at this server and are no longer used.
   - It attaches all of them, sets the prompt, greeting, call events and limits on the assistant,
     and records each tool's Vapi ID.
3. **Verify in Vapi.** This reads the tools back from Vapi and reports any difference ("drift"),
   for example after someone edits a tool by hand.

After a real call, the **Used on a real call** column shows when each tool last answered Vapi.
That is the only proof that live voice works end to end.

## From a terminal

On your computer, with the Render values in `backend\.env`:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.vapi.sync sync     # create or update, then attach
python -m app.vapi.sync verify   # compare Vapi with ESTARA
python -m app.vapi.sync test     # call every tool through the gateway
python -m app.vapi.sync all      # all three
```

## When to sync again

Sync again after any of these:

- changing a tool or the prompt in code
- changing `PUBLIC_BASE_URL`
- changing the credential
- pointing at a different assistant

Running it again is safe, because an unchanged tool is left alone.

## Ownership

A tool is ESTARA's only if its description carries `[ESTARA-managed tool vHASH]` and its server
URL is this API. Sync changes and deletes only those. A name already used by one of your tools
gets an `estara_` copy instead, and the gateway maps it back to the right handler.
