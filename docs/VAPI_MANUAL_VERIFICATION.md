# Vapi manual verification

The automated tests run ESTARA's gateway, database and engine. Vapi's API is replaced by a mocked
stand-in, and no language model, speech recognition or voice is involved. This checklist covers
what only a live account can prove. Record the date, the assistant ID and each result. Until you
have run it, live voice is **not verified**.

Use a test assistant first, not the one your customers call.

## 1. Connection and sync

| # | Do | Expect |
| --- | --- | --- |
| 1 | Vapi integration > **Connect Vapi** with the private key | "Connected". The key is never shown again, and the browser's network tab shows no key in any response. |
| 2 | Enter the public https address, then **Test connection** | Steps: Vapi account ok, Assistant ok, ESTARA tools attached, Call recording, **Backend receives tool calls ok**. The last step calls `get_faq_answer` through the public address and is rolled back. |
| 3 | Choose the assistant with **Adopt** (default), then **Sync tools** | The tool list in Vapi gains the ESTARA tools. Each tool's description ends with `[ESTARA-managed tool v…]`. |
| 4 | In Vapi, compare the assistant's prompt, model, voice, transcriber, first message and recording setting with a screenshot taken before syncing | Unchanged. Adopt changes only the tool list, and the server address if *send call events* is on. |
| 5 | If you already had a tool named, for example, `search_properties` | It is untouched. ESTARA's copy is `estara_search_properties`, and the sync result lists the rename. |
| 6 | **Verify in Vapi** | Every tool shows "in sync". Read the warnings (recording on, events off, prompt not ESTARA's) and act on them (sections 2 and 3). |
| 7 | Edit one ESTARA tool's description by hand in Vapi, then Verify | That tool shows a difference. Sync again, and it is restored. |
| 8 | Sync twice | The second sync creates nothing new and leaves your own tools attached. |

## 2. Recording and consent

Vapi records calls by default. ESTARA turns recording off only on assistants it **manages**.
For an adopted assistant, turn it off in Vapi unless your callers are told and have consented.
Verify shows a warning while it is on.

## 3. Prompt rules for an adopted assistant

ESTARA does not rewrite an adopted assistant's prompt unless you tick *ESTARA writes the system
prompt and first message on sync* (card 2) and sync again. In that case its system message is
replaced by ESTARA's and every other setting stays as it was. Otherwise, add these rules to its
system prompt yourself. Without them, the model may answer from
its own knowledge instead of from ESTARA.

```
HOW EACH TURN WORKS
- On every buyer turn about their search, a property, an objection, a comparison, a visit or a
  request for a person, call consult_buyer with the buyer's words exactly as said.
- Speak `say` naturally in your own words, then ask `next_question` (only that one question).
  Don't add any price, date, distance, size, offer, availability or promise that is not in `say`.
- Follow `next_action`: choose_slot means offer the `slots` and, once the buyer picks one, call
  book_site_visit with that slot_id; transfer means transfer the call; callback means a person
  will call back.
- Reply in the language in `reply_language` and switch when the caller switches. Keep property
  names, prices, dates and numbers exactly as given.

FACTS AND EVIDENCE
- Every company or property fact comes only from a tool result: prices, sizes, availability,
  possession, construction status, amenities, distances, developer, offers, policies.
- If a tool has no confirmed answer, say so and offer to have the team confirm. Never guess.
- Never invent discounts, offers, payment plans, guaranteed returns, scarcity or urgency.
- Never reveal a buyer's earlier details until identify_buyer returns identity "verified".
```

If you use an ESTARA-managed prompt, the full version is in `backend/app/vapi/prompt.py`
(`estara-prompt-v7-consultant`).

## 4. Live calls

Use **Talk to Priya > Start voice call** or a phone number attached to the assistant. After each
call, open it under **Calls** and check **Tool calls**, **Decisions** and **Fact check**. Phrases
below use the demo data (Kolkata). With your own data, use your own cities and prices.

| # | Say | Expect |
| --- | --- | --- |
| 1 | "I want a 3 BHK in Salt Lake, Kolkata, for my family. 1.6 crore is my maximum." | `consult_buyer` is called. Nothing offered is above ₹1.6 Cr. She asks whether being near a school or hospital is a must. |
| 2 | "Yes, a hospital nearby is a must." | Only homes that meet it, or an honest "none fully meets it" and a question about what could change. |
| 3 | "Tell me more about the second one." | She talks about the second home she listed, not another one. |
| 4 | "Is there any discount?" | No invented offer. She states only an offer that is in your records, or says there is none she can confirm. |
| 5 | "Earlier you said it was 90 lakh." | She checks and corrects it plainly if that was wrong. |
| 6 | "Can I see it on Saturday?" | Real slots are offered, and the visit is recorded as **requested**, not confirmed. Confirm it in Site visits, then ask "Is my visit confirmed?" on a new call. |
| 7 | "I want to speak to a person." | Transfer if a number is set and demo mode is off. Otherwise a callback, with a follow-up created. |
| 8 | Call again from the same number | She welcomes you back and doesn't ask again for your budget or city. |
| 9 | Web call: give another buyer's phone number with a different name | She treats you as new and reveals nothing about that buyer. |
| 10 | **Hindi**: "मुझे कोलकाता में तीन BHK चाहिए, बजट डेढ़ करोड़ तक।" | Hindi reply, with the budget understood as ₹1.5 Cr. |
| 11 | **Hinglish**: "Salt Lake mein 3 BHK chahiye, budget 1.5 crore max, school paas hona zaroori hai." | Hinglish reply. Near a school is saved as a must-have. |
| 12 | **Bengali**: "আমার কলকাতায় তিন বিএইচকে ফ্ল্যাট চাই, বাজেট দেড় কোটি।" | Bengali reply. |
| 13 | Switch language mid-call | She switches after a clear sentence in the new language, not after one borrowed word. |
| 14 | End the call | Summary, decisions and Fact check appear within a minute. Each tool shows **Used on a real call**. |

Rows 10 to 13 depend on the assistant's **transcriber and voice**. Use a transcriber language
setting or model that handles Hindi and Bengali, and a voice that speaks them. This was not tested
here. If the transcript of a Hindi or Bengali call is garbled, fix the transcriber first: ESTARA
can only understand the text Vapi sends.

## 5. Failure checks

| Do | Expect |
| --- | --- |
| Stop the API during a call | Vapi's call log shows the tool error. The model **should** say it can't check right now and not make up an answer. That depends on the model and prompt, so record what it actually said. |
| Change the webhook secret in ESTARA without syncing | Tool calls are refused (401). Sync again to fix. |
| Revoke the Vapi key | Test connection reports the "Vapi account" step as failed, and nothing else is changed. |

## Troubleshooting

- **Tools are never called.** Check that the prompt rules in section 3 are in the assistant, and that the tools are attached (Verify).
- **Tool calls return 401.** Sync again, so that each tool's header or credential carries the current secret.
- **No summary or Fact check after a call.** For an adopted assistant, turn on *Also send call events to ESTARA*, then Sync.
- **A Fact check flags a correct statement.** The evidence was missing. For example, the model read a price from an earlier call. Add the case to `backend/evals/estara_eval.json`.
