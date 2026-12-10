# Knowledge, evidence and buyer memory

## What counts as a fact

| Kind of information | Where it comes from | Used as evidence? |
| --- | --- | --- |
| Price, availability, offers, possession, construction status | `properties` table (property tools) | Yes, always the latest row |
| Other property facts (size, amenities, distances, developer) | `properties` table | Yes |
| Company, project, process, legal, payment-process, policy answers | **verified** knowledge documents | Yes, with a citation |
| Common process questions | FAQs on the Settings page (admin-approved) | Yes |
| What the buyer said (budget, needs, must-haves) | `buyer_requirements`, `buyer_preferences` | Context about the buyer only |
| Pending, rejected, outdated or archived documents | `knowledge_documents` | **No** |
| Call transcripts, call summaries, earlier AI answers | `calls`, `call_summaries`, `tool_calls` | **No**: context only |

A literal guarantee of zero hallucination is not possible with a language model. ESTARA is built
to fail closed: when no evidence covers a question, the tool says `not_found`, the assistant says
it has no confirmed answer, and a follow-up task and a team notification are created.

## Knowledge documents

Dashboard: **Team and agent > Knowledge**.

1. **Upload** a PDF with text, `.txt`, `.md` or `.csv`, or paste text. Use headings: each passage
   is cited with its section (and page for PDFs). Optional metadata: one property (code), city,
   category, a "review by" date.
2. The document is **pending**. The voice agent never sees it.
3. Someone with `knowledge.verify` (administrator or manager) reads it and marks it **verified**,
   **outdated** or **rejected**, with a note. Every decision is kept in the verification history.
4. Uploading a **new version** sets it back to pending. **Archive** keeps it but stops its use.
5. **Needs review** lists pending documents, documents past their review date, and documents about
   a property whose data changed after the document was verified.
6. **Test a question** shows exactly what the agent would get (pending documents can be previewed
   there, clearly marked, but are never used on calls).

### Retrieval

`backend/app/knowledge/service.py`:

- Query rewriting: real-estate synonyms (possession/handover, RERA/registration, EMI/loan...);
  filler words ("how long does it take") are not required in the answer.
- Metadata filter: company-wide documents plus those about the property under discussion, its
  project and city.
- Scoring: BM25 keyword relevance (with prefix matching, so "cancel" finds "cancellation"),
  blended with character-trigram similarity, which tolerates speech-to-text spelling errors.
- Reranking and evidence validation: a passage is kept only if it covers at least half of the
  question's content words. At most two passages per document, up to three in total.
- Dynamic questions (price, availability, possession, offers, construction): the answer
  includes `authoritative_property_facts` from the database, and the assistant is told to use
  those, not the passages.

No neural embedding model is used: none is configured for this project, and adding one means
an external API or a heavy dependency. The `search()` function is the single place to add one.

## Buyer memory

- **Identity.** A phone call is matched to an earlier buyer by caller ID. On a web call, or with a
  different number, a buyer is recognised only when the number they give and their first name
  both match (`identify_buyer`, or a number and name given together). Until then nothing from the
  earlier record is revealed. If the number belongs to someone else's record, it is kept on this
  caller's own record for a callback, but nothing is merged or shared. A recognised caller's
  in-call record is merged into the existing one and kept (marked merged) for the audit trail.
- **Requirements** are stored one per statement with a priority (`mandatory`, `strong`,
  `flexible`, `exploratory`) and a source (`explicit` or `inferred`). A change supersedes the old
  row and records a `requirement_change` event; nothing is silently overwritten. Inferred items are
  marked so the assistant confirms them.
- **Rejected properties** are recorded with the reason and excluded from later suggestions.
- **Unanswered questions** from earlier calls are returned at the start of the next one.

## Matching with must-haves

`backend/app/properties/engine.py`, `compliance()`:

- Every result is checked against the buyer's mandatory requirements: available now, within a
  strict budget, location, bedrooms, type, distance to a hospital/school/metro/etc. (from the
  property's stored landmark and connectivity distances), possession date, ready to move.
- A requirement that fails **or cannot be verified from the data** makes the property
  non-compliant, whatever its score. Non-compliant properties are never offered; they are listed
  under `excluded` with the reason, so the assistant can explain honestly.
- The engine may widen locality, bedrooms or type to find a match, and reports that in `relaxed`,
  but never widens a must-have.
- A strict (maximum, fixed or preferred) budget is never exceeded. A flexible budget without a
  stated ceiling marks anything above the budget `ceiling_unconfirmed`, and the assistant asks for
  the real ceiling first.
