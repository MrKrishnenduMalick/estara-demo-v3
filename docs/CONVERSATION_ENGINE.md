# Conversation engine

ESTARA splits each conversation turn into two jobs:

- **The language model (Vapi's) handles the conversation.** It listens, phrases and keeps the tone natural.
- **ESTARA's backend makes the business decisions.** It decides what the buyer means, which property they mean, what is true about it, whether it fits, and what happens next.

The model asks ESTARA once per buyer turn through one tool, `consult_buyer`. It then speaks what ESTARA returns. The engine is plain Python: no language model, no randomness. The same words and records always give the same decision, which is what makes it testable.

```
buyer speech -> Vapi transcriber -> Vapi model -> consult_buyer(message, property_id?)
   -> language -> understand -> context -> decide (tools, rules, memory) -> validate -> result
   <- { say, next_question, next_action, reply_language, properties, grounding, ... }
Vapi model speaks `say` + `next_question` in `reply_language`
end of call -> transcript audit against the evidence the call actually received
```

The engine lives in `backend/app/engine/`.

| File | Job |
| --- | --- |
| `language.py` | Detects English, Hindi (Devanagari), Hinglish, Bengali and romanised Bengali. Switches the reply language only on enough evidence. Converts Devanagari and Bengali digits and number words to a common form ("teen bhk", "दो करोड़", "কলকাতা"). Holds the fixed phrases in all five forms. |
| `understand.py` | Extracts facts: budget and budget type, stretch, bedrooms, locations, requirements, must-markers, corrections, rejections and references. Classifies one or more intents, in priority order, with the underlying concern of an objection. |
| `context.py` | Per-call state (`calls.state`): shortlist, active property, questions asked, decisions. Resolves "the second one", "that project", "Skylark Gardens", "the other one" and "it". If a reference is ambiguous, it asks. |
| `validate.py` | Checks every sentence of `say` against the evidence gathered on this turn (see below). |
| `consultant.py` | The decision flow and the `consult_buyer` result. |

## What `consult_buyer` returns

| Field | Meaning |
| --- | --- |
| `say` | What to tell the buyer, already validated. It may be empty. |
| `next_question` | The one question to ask next, if any. The same question is never asked a third time. |
| `next_action` | What the engine decided. Values: `recommend`, `property_facts`, `answer_faq` or `answer_knowledge`, `compare`, `handle_objection`, `choose_slot`, `visit_status`, `cancel_visit` or `reschedule_visit`, `transfer` or `callback`, `clarify`, `ask_ceiling`, `no_match`, `no_more`, `respect_pace`, `close`, `refuse`, `unknown`. |
| `intents`, `concerns` | What the buyer asked, in priority order, and the concern behind an objection. |
| `language`, `reply_language` | The language detected and the language to reply in. |
| `properties`, `slots`, `relax_options`, `asking`, `confirming`, `identity` | The structured data behind `say`. |
| `resolved` | Which property "it", "the second one" or a name was taken to mean, and how. |
| `decision_trail` | The steps behind the decision. Each turn's decision is also stored on the call, and the call page shows it. |
| `validation` | Present only when sentences were removed: how many, and why. |
| `grounding` | A reminder to the model to say only what is in `say` and `next_question`. |

## Decisions the engine owns

- **Budgets.** A maximum, fixed or preferred budget is never exceeded. A flexible budget stretches only by the stated percentage (10% if none was given), and ESTARA says when it does. "You said it was 90 lakh" is a claim about a price, not a new budget. The engine checks that claim against the record.
- **Must-haves.** A must-have is a hard filter. A must-marker ("must", "only", "zaroori", "lagbei") applies only to the requirement it qualifies. An inferred requirement ("it's for my family" suggests near a school or hospital) is confirmed before it is used:
  - "yes, it's a must" makes it mandatory.
  - "yes, but not a must" makes it strong.
  - "no" makes it flexible.
- **No match.** ESTARA says so honestly. It works out what one change to a flexible preference would find, flexible preferences first, and asks the buyer about that change. It never quietly relaxes a must-have.
- **Repetition.** "Other options" excludes the properties already shown, and the same list is not recommended twice. Rejected properties are recorded and never offered again.
- **Corrections.** "Earlier you said…" makes ESTARA look the fact up again and say plainly whether the earlier answer was wrong.
- **Site visits.** ESTARA only offers real slots and books a *request*. It never says a visit is confirmed unless staff have confirmed it.
- **Handoff.** A request for a person, a complaint or a legal question leads to a transfer, or to a callback in demo mode or when transfer is off.
- **Objections.** These use the sales-intelligence library. A price objection offers cheaper homes that still meet every must-have and the bedroom count.

## Memory and identity

Buyer memory persists across calls (requirements with priority mandatory, strong, flexible or exploratory, and source explicit or inferred; change history; rejected properties; language). The previous call's shortlist and language are carried over **only** for a lead whose identity was verified: caller ID, or phone number plus a matching name on a web call. An unverified caller is treated as new, and nothing about another buyer is revealed.

## The answer validator

`validate()` breaks `say` into claims and checks each one against the evidence the engine actually gathered on this turn. That evidence is the property records it read, verified knowledge, FAQ answers, the buyer's own stated figures, slot labels and the visit status.

| Claim | Checked against |
| --- | --- |
| Money (₹, lakh, crore, L, Cr, M, k; about 0.6% tolerance for rounding) | Prices and figures in the evidence |
| Plain numbers (exact match) and dates | Evidence numbers and dates |
| "Available" or "sold" | The property's status |
| Ready to move or under construction, and possession | The property record |
| Fits the budget | The strict budget ceiling |
| "Meets your requirement" | Mandatory compliance for that property |
| Cheaper, costlier or bigger | Both properties' records |
| Offers and discounts | Verified evidence only. Negated sentences ("there is no offer") pass. |
| Urgency, scarcity and guaranteed returns | Always removed |
| "Visit confirmed" | The visit's real status |

A sentence that fails is removed. If nothing safe is left, ESTARA uses the fixed "I don't have a confirmed answer" phrase in the caller's language. ESTARA does not claim this removes every hallucination:

- Vapi's model can still say something that is not in `say`, because spoken output cannot be intercepted.
- The prompt therefore forbids adding facts, and the **post-call audit** runs the same validator over the transcript's assistant lines. It uses the evidence that call actually received: the tool results, the linked and shortlisted properties and the visit status.
- Unsupported statements appear on the call page under **Fact check** and raise an `unsupported_claim` notification.
- Both checks are rule-based. They catch the claim types in the table above, not every possible wrong sentence.

## Languages

- **Supported forms.** English, Hindi, Hinglish, Bengali and romanised Bengali. Detection works on the transcribed text.
- **Not covered by the tests.** Whether Vapi's transcriber produces good Hindi or Bengali text, and whether the voice speaks them well, depends on the assistant's transcriber and voice settings. Neither was tested here (see [VAPI_MANUAL_VERIFICATION.md](VAPI_MANUAL_VERIFICATION.md)).

## Tests

- `tests/test_engine.py`: unit tests for the engine.
- `tests/test_evaluation.py`: the evaluation dataset `backend/evals/estara_eval.json`. It has 23 conversations, 74 turns and 29 validator cases, and injects 11 tool failures. Run `python scripts/run_evaluation.py` to regenerate [EVALUATION_REPORT.md](EVALUATION_REPORT.md).
- Add a case whenever a real call goes wrong.
