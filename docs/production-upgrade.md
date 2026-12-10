# From demo to a real client

The free demo is built for fictional data. Before a real client's buyers or listings go in, do
the following. Each step costs money or needs the client's own accounts, so none has been done
here.

1. **Use the client's own paid accounts.** Free tiers may use data to improve the provider's
   service and have no guarantees. Typical cost (please check current pricing):
   - Render: Starter web service, about $7 a month, so it never sleeps.
   - Supabase: Pro, about $25 a month, with daily backups and no pausing.
   - Vapi: pay as you go, per minute.
2. **Switch off demo mode.**
   - Set `DEMO_MODE=false`. This hides the demo sign-ins, turns off demo reset and allows real
     transfers.
   - Set `HUMAN_TRANSFER_NUMBER` to the sales desk's number (E.164).
   - Remove the `estara-demo-reset` job from Supabase.
3. **Load the client's data.**
   - Change `COMPANY_NAME` and `AGENT_NAME` to the client's.
   - Import their listings as **client data**.
   - Replace the FAQs in Settings with answers the client has approved.
   - Run a demo reset once, before go-live, to remove the demo leads. Client data is kept.
4. **People and access.**
   - Create real staff accounts.
   - Change the owner password.
   - Deactivate the demo accounts in *Team*.
5. **Phone line.** Buy a phone number in Vapi (or bring one through Twilio) and attach the
   assistant. Indian numbers have extra rules: see step 7.
6. **Security.**
   - Rotate every secret, and the Vapi keys.
   - Restrict the public key's origins.
   - Put the site on the client's own domain over HTTPS.
   - Set an alert on Render's logs.
7. **Legal review.** This needs a lawyer, and nothing here claims compliance. Cover:
   - call recording consent and notices
   - data protection: India's DPDP Act 2023, plus GDPR or UK GDPR for buyers in Europe or the UK
   - telemarketing and DND rules (TRAI) if any outbound calling is added
   - advertising rules for property claims, such as RERA registration numbers on listings
8. **Backups and retention.**
   - Use Supabase daily backups (Pro), plus a weekly `pg_dump` kept in the client's own storage.
   - Decide how long transcripts and recordings are kept.

**Later, only if the client needs it:**

- WhatsApp follow-ups (Meta Cloud API)
- property photos in place of the drawings
- Hindi and Hinglish voice
- calendar sync for visits
