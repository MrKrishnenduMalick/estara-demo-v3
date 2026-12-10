# Vapi setup (live voice)

Live voice is optional: without it, the website offers the simulated call, which uses the same
tools and data. Vapi handles speech recognition, the language model, the voice and calling the
tools; ESTARA's API answers every tool call from its own database and rules.

```
Dashboard -> ESTARA API (integration manager) -> Vapi API -> Vapi assistant
Vapi assistant -> POST /api/vapi/tools -> tool registry -> handler -> database -> result -> Vapi
```

Vapi's dashboard changes from time to time. If a menu name below differs, look for the same idea
nearby.

## Recommended: connect from the ESTARA dashboard

You need an administrator account (`owner@estara-demo.com` in the demo) and the API running at a
public **https** address that Vapi can reach (Render gives you one; locally use a tunnel such as
`cloudflared tunnel --url http://localhost:8000`).

1. **Copy the private key.** In dashboard.vapi.ai open **API Keys** and copy the **private** key.
2. **Open AI agent > Vapi integration** in ESTARA.
3. **1. Connect Vapi.** Paste the private key and press **Connect**. ESTARA asks Vapi for your
   assistants with it. If Vapi refuses the key, nothing is saved and Vapi's message is shown. If it
   works, the key is stored encrypted in the database (`SECRETS_ENCRYPTION_KEY`) and ESTARA
   generates a webhook secret for Vapi to send back. The key is never shown again.
4. **2. Server and webhook.** Enter the public https address of the API (on Render this is filled
   from `RENDER_EXTERNAL_URL` automatically). Optional:
   - **Vapi credential id**: if you prefer Vapi's Bearer credential (Integrations > Custom
     credential > Bearer token, holding the webhook secret), paste its id. Without it ESTARA puts
     the secret in each tool's `Authorization` header, which Vapi sends back on every call.
   - **Transfer number** (E.164) and **transfer mode** for live handoff. Live transfer is always
     off in demo mode; the agent books a callback instead.
   - **Vapi public key** for the website's *Talk to Priya* button. Restrict its allowed origins to
     your website address in Vapi.
5. **3. Choose the assistant.** Pick an existing assistant from the list, or create one (ESTARA
   creates it with its prompt and recording off). For an existing assistant, choose how ESTARA
   uses it:
   - **Adopt** (default): only the tool list changes. The prompt, model, voice, transcriber,
     first message, recording and every other setting stay as they are. Optionally tick *Also
     send call events to ESTARA* (needed for summaries, the post-call fact check and transfer
     outcomes). The prompt is left alone unless you tick *ESTARA writes the system prompt* on
     card 2. If you don't, add the rules in
     [VAPI_MANUAL_VERIFICATION.md](VAPI_MANUAL_VERIFICATION.md#3-prompt-rules-for-an-adopted-assistant).
   - **Manage**: ESTARA also writes the prompt, first message, call events and recording (off),
     as for an assistant it creates.
6. **4. Tools.** Press **Sync tools**. ESTARA builds every tool from its backend registry, creates
   or updates it in Vapi, attaches it to the assistant, removes ESTARA tools that no longer exist,
   and leaves any other tools you attached in Vapi alone.
   - Each ESTARA tool's description ends with an ownership marker, `[ESTARA-managed tool vHASH]`.
     ESTARA changes or deletes only tools that carry the marker and point at this server.
   - If one of your own tools already has the same name, ESTARA creates its copy as
     `estara_<name>` and routes calls back to the right handler.

   Then press **Verify in Vapi**. It reads Vapi back and compares every tool and the webhook
   address. It also checks the prompt version and recording setting where ESTARA manages them,
   and otherwise shows **warnings** (recording on, call events off, prompt not ESTARA's).
7. **Test connection** runs step by step: Vapi account, assistant, ESTARA tools attached,
   recording, and **Backend receives tool calls**. The last step sends a tool call to your
   public tools address, as Vapi would, and rolls it back. **Test all tools** (or **Inspect > Run this tool** for one) sends real tool-call
   requests to ESTARA's gateway and rolls them back. This checks ESTARA, not Vapi. Then open
   *Talk to Priya* > **Start voice call** for a real call. A tool shows **Used on a real call**
   once Vapi has called it during a live conversation.

Every step is listed under **Synchronisation history** with its result or Vapi's error message.

### Assistant settings you can change here

Name, model provider and model, temperature, voice provider and voice, speech recognition
language, the first message and **extra instructions** appended to ESTARA's prompt. After saving,
ESTARA reads the assistant back from Vapi and lists each value as *applied* or *not applied*:
a setting Vapi ignored or rejected is never reported as changed.

Managed elsewhere: the core system prompt (versioned in `backend/app/vapi/prompt.py`), the tools
and webhook (Sync tools), call recording (`RECORDING_ENABLED`), call length (`MAX_CALL_SECONDS`),
and phone numbers, billing and voice cloning (Vapi dashboard). Untick *ESTARA writes the system
prompt* on the Server and webhook card if you manage the prompt in Vapi yourself.

## Alternative: environment variables

Older deployments and the command line still work. Set `VAPI_API_KEY`, `VAPI_ASSISTANT_ID`,
`VAPI_WEBHOOK_SECRET`, optionally `VAPI_CREDENTIAL_ID` and `VAPI_PUBLIC_KEY`, then run
`python -m app.vapi.sync all` in `backend/`. Values saved in the dashboard take precedence over
these.

## What a sync sets on the assistant

Adopted assistant: only `model.toolIds` (the whole `model` object is sent back as Vapi returned
it), plus the events address if you ticked *send call events*, plus the system message if you
ticked *ESTARA writes the system prompt*. Vapi's API reference also lists `model.toolRefs`. If
your assistant attaches tools that way, check after the first sync that nothing is attached
twice.

Managed or ESTARA-created assistant:

- the system prompt (`estara-prompt-v7-consultant`) and first message, unless you turned that off
- the ESTARA function tools and Vapi's end-call tool; one transferCall tool when live transfer is on
- the events address `/api/vapi/events` with `end-of-call-report`, `status-update`, `transfer-update`
- `artifactPlan.recordingEnabled` (false unless `RECORDING_ENABLED=true`; Vapi's own default is on)
- the maximum call length and the end-of-call analysis

If Vapi refuses an optional part (analysis plan, artifact plan, server messages), the rest is
applied and the result says which part was refused.

## Languages

The engine understands and replies in English, Hindi, Hinglish and Bengali. Vapi must
transcribe them: set the assistant's transcriber language or model, and a voice that speaks
them. This is not done for you, even on a managed assistant. See
[VAPI_MANUAL_VERIFICATION.md](VAPI_MANUAL_VERIFICATION.md) for test phrases.

## Limits on the demo

5 minutes per call, 40 live calls a day, 4 per visitor an hour (`MAX_CALL_SECONDS`,
`VOICE_CALLS_PER_DAY`, `VOICE_CALLS_PER_IP_HOUR`). Tool calls are capped per call per minute
(`VAPI_TOOL_CALLS_PER_MINUTE`). `LIVE_VOICE_ENABLED=false` switches live voice off.
