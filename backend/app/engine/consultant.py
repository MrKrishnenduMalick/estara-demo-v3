# ruff: noqa: E501  (regex patterns and multilingual phrase tables read better unwrapped)
"""The ESTARA consultant: one deterministic decision per buyer message.

    understand (language, facts, intents) -> remember (buyer memory, explicit vs inferred)
    -> resolve references ("the second one") -> decide ONE next action -> run the existing
    tools -> compose a short answer from verified records only -> validate it -> return it with
    the one next question.

Vapi's model keeps the conversation natural: it phrases the returned `say` in its own words
and in the caller's language, but every business decision (what to recommend, whether a
must-have is met, whether a visit is confirmed, when to hand off, what to ask next) is made
here, from the database. Pattern adapted from the Adamas counsellor; no university logic.

Exposed to Vapi as the `consult_buyer` tool and used by the evaluation suite."""

from __future__ import annotations

import dataclasses
import re
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app import vocab
from app.crm import service as crm
from app.engine import context as C
from app.engine import language as L
from app.engine import understand as U
from app.engine import validate as V
from app.memory import service as memory
from app.models import Call, Lead, LeadProperty, Property, SiteVisit
from app.money import short_price
from app.properties import engine

SLOTS = ("location", "budget", "bedrooms", "purpose")
OBJECTIONS = {
    "objection_price",
    "objection_value",
    "objection_location",
    "objection_possession",
    "objection_trust",
    "family_decision",
    "comparing_elsewhere",
}
FACT_INTENTS = {
    "details",
    "price",
    "availability",
    "possession",
    "construction",
    "amenities",
    "nearby",
    "investment",
    "offers",
}


class Turn:
    """Everything decided for one message."""

    def __init__(self, ctx: Any, message: str) -> None:
        self.ctx = ctx
        self.message = message
        self.say: list[str] = []
        self.question: str | None = None
        self.action = "answer"
        self.trail: list[str] = []
        self.ev = V.Evidence()
        self.extra: dict[str, Any] = {}
        self.properties: list[str] = []

    def fact(self, p: Property, compliance: dict[str, Any] | None = None) -> None:
        self.ev.add_property(p, compliance)
        if p.property_code not in self.properties:
            self.properties.append(p.property_code)


async def _handler(name: str) -> Any:
    from app.vapi.tools import HANDLERS

    return HANDLERS[name]


async def _run(t: Turn, name: str, args: dict[str, Any]) -> dict[str, Any]:
    out = await (await _handler(name))(t.ctx, args)
    t.trail.append(f"{name}:{out.get('status', 'ok')}")
    for key in ("instruction", "message", "say", "answer"):
        if isinstance(out.get(key), str):
            t.ev.texts.append(out[key])
    return out


async def _prop(db: Any, code: str | None) -> Property | None:
    if not code:
        return None
    return await db.scalar(select(Property).where(Property.property_code == code))


def _missing(lead: Lead) -> list[str]:
    p = crm.prefs(lead)
    have = {
        "location": bool(p.cities or p.localities),
        "budget": bool(p.budget_amount),
        "bedrooms": p.bedrooms_min is not None
        or bool(set(p.property_types) & {"plot", "office", "retail", "warehouse"}),
        "purpose": bool(p.purpose),
    }
    return [s for s in SLOTS if not have[s]]


def _next_question(t: Turn, state: dict[str, Any], lead: Lead, lang: str) -> str | None:
    """One useful question, never one already answered, never the same one a third time."""
    for slot in _missing(lead):
        if C.asked(state, slot) < 2:
            C.mark_asked(state, slot)
            t.extra["asking"] = slot
            return L.tr(f"ask_{slot}", lang)
    return None


async def _confirm_inferred(t: Turn, state: dict[str, Any], lead: Lead, lang: str) -> str | None:
    for r in await memory.active(t.ctx.db, lead.id):
        if (
            r.source == "inferred"
            and r.key in vocab.PROXIMITY_KEYS
            and r.key not in state["confirmed"]
        ):
            state["confirmed"].append(r.key)
            place = vocab.PROXIMITY_KEYS[r.key][0]
            reason = r.note or "of your family's needs"
            t.extra["confirming"] = r.key
            return L.tr("confirm_inferred", lang, reason=reason, place=place)
    return None


# ---------------------------------------------------------------- memory


async def remember(t: Turn, lead: Lead, f: dict[str, Any]) -> tuple[Lead, list[str]]:
    """Store what the buyer said. Explicit statements are saved as such; family cues become
    inferred requirements to confirm. Nothing earlier is overwritten without a history row."""
    from app.vapi import tools as T

    ctx = t.ctx
    before = T._snapshot(lead)
    args = {
        k: f[k]
        for k in (
            "city",
            "locality",
            "property_type",
            "bedrooms",
            "listing_type",
            "budget",
            "budget_type",
            "stretch_percent",
            "purpose",
            "timeline",
            "financing",
            "decision_makers",
            "amenities",
        )
        if k in f
    }
    p = crm.prefs(lead)
    if args.get("budget_type") == "preferred" and p.budget_type in ("maximum", "fixed", "flexible"):
        # "my budget is 1 crore" restates the amount; it does not loosen an earlier "maximum".
        args.pop("budget_type")
    if args:
        T._merge_search_args(lead, args)
    if f.get("stretch_percent"):
        p.stretch_pct = int(f["stretch_percent"])
        if p.budget_type in (None, "preferred"):
            p.budget_type = "flexible"
    if f.get("timeline"):
        p.timeline_text = str(f["timeline"])[:80]
    if f.get("financing"):
        p.financing = f["financing"]
    if f.get("decision_makers"):
        p.decision_makers = str(f["decision_makers"])[:120]
    if f.get("name") and (not lead.full_name or f.get("correction")):
        lead.full_name = f["name"][:120]
    if f.get("phone"):
        lead, outcome = await memory.assign_phone(
            ctx.db, lead, f["phone"], lead.full_name, call=ctx.call
        )
        t.extra["identity"] = outcome
    changes = await T._remember_changes(ctx, lead, before)
    for r in f.get("requirements") or []:
        _row, _old, what = await memory.save(
            ctx.db,
            lead,
            r["key"],
            r["value"],
            priority=r["priority"],
            source=r["source"],
            note=r.get("note"),
            call_id=ctx.call.id,
            actor="ai",
        )
        if what in ("created", "changed", "upgraded"):
            t.trail.append(f"remember:{r['key']}={r['priority']}/{r['source']}")
    if changes:
        t.trail.append("changed:" + "; ".join(changes))
    await crm.rescore(ctx.db, lead)
    return lead, changes


# ---------------------------------------------------------------- actions


def _line(p: Property) -> str:
    s = engine.spoken(p)
    price = short_price(p.price_amount, p.currency, p.price_period)
    status = f", {s['status'][0].lower()}{s['status'][1:]}" if s.get("status") else ""
    return f"{engine.say_name(p.name)} in {s.get('where')}, {price}{status}"


def _sentence(text: Any) -> str:
    if isinstance(text, list | tuple):
        text = ", ".join(str(x) for x in text if x)
    text = str(text or "").strip()
    return text if not text or text[-1] in ".!?" else text + "."


async def recommend(
    t: Turn, state: dict[str, Any], lead: Lead, lang: str, more: bool = False
) -> None:
    db = t.ctx.db
    shown_before = [x["code"] for x in state.get("shortlist", [])]
    buyer = await crm.buyer_for(db, lead)
    cap = buyer.cap()
    if cap is not None and (
        buyer.budget_type in ("maximum", "fixed", "preferred") or "budget" in buyer.mandatory
    ):
        t.ev.cap, t.ev.cap_currency = cap, buyer.currency
    out = await _run(
        t,
        "recommend_properties",
        {"exclude_property_ids": shown_before} if more and shown_before else {},
    )
    results = out.get("results") or []
    if more and not results and shown_before:
        t.action = "no_more"
        t.say.append("Those are all the available homes that fit what you've told me so far.")
        relax = await relax_options(db, buyer, [*await crm.rejected_ids(db, lead)])
        t.extra["relax_options"] = relax
        t.question = (
            f"Would you be open to changing {relax[0]['change']}?"
            if relax
            else "Is there anything you could be flexible on: area, size or budget?"
        )
        return
    if not results:
        t.action = "no_match"
        relax = await relax_options(db, buyer, await crm.rejected_ids(db, lead))
        t.extra["relax_options"] = relax
        if relax:
            first = relax[0]
            t.say.append(L.tr("no_match", lang, relax=first["change"]))
            t.say.append(
                f"If {first['change']} changed, {first['matches']} available homes would fit."
            )
        else:
            t.say.append(L.tr("no_match", lang, relax="the location, budget or size"))
        if out.get("excluded"):
            e = out["excluded"][0]
            t.say.append(f"For example, {e['name']} came close but fails: {e['failed'][0]}.")
        return
    shown = [r for r in results if not r.get("ceiling_unconfirmed")]
    above = [r for r in results if r.get("ceiling_unconfirmed")]
    if not shown and above:
        t.action = "ask_ceiling"
        t.question = L.tr("ask_ceiling", lang)
        return
    props = []
    for r in shown[:3]:
        p = await _prop(db, r["property_id"])
        if p:
            t.fact(p, r.get("mandatory_compliance"))
            props.append((p, r))
    same = not more and [x["code"] for x in state.get("shortlist", [])][: len(props)] == [
        p.property_code for p, _ in props
    ]
    C.present(state, [p for p, _ in props])
    t.action = "recommend"
    if same and state.get("turns", 0) > 1:
        # Nothing changed: don't read the same list again.
        t.say.append(
            "Noted. That doesn't change the best matches: "
            + " and ".join(engine.say_name(p.name) for p, _ in props[:2])
            + "."
        )
        t.question = L.tr("offer_visit", lang)
        return
    if out.get("relaxed"):
        t.say.append(
            "There was no exact match, so I widened the " + " and ".join(out["relaxed"]) + "."
        )
    for i, (p, r) in enumerate(props[:2]):
        why = r.get("why_it_fits")
        why = ", ".join(why) if isinstance(why, list | tuple) else (why or "")
        t.say.append(
            f"{'First' if i == 0 else 'Second'}, {_line(p)}."
            + (f" It fits because it is {why}." if why else "")
        )
        if r.get("limitation"):
            t.say.append("One thing to know: " + _sentence(r["limitation"]))
    if above:
        t.say.append("There are also options slightly above your budget.")
        t.question = L.tr("ask_ceiling", lang)
    t.question = t.question or L.tr("offer_visit", lang)


async def relax_options(db: Any, buyer: engine.Buyer, exclude: list[Any]) -> list[dict[str, Any]]:
    """Which single change would produce matches. Only asked about, never applied."""
    tries: list[tuple[str, bool, engine.Buyer]] = []
    if buyer.localities:
        tries.append(
            (
                "the exact locality",
                "location" in buyer.mandatory,
                dataclasses.replace(buyer, localities=[], mandatory=buyer.mandatory - {"location"}),
            )
        )
    if buyer.bedrooms_min is not None:
        tries.append(
            (
                "the number of bedrooms",
                "bedrooms" in buyer.mandatory,
                dataclasses.replace(
                    buyer,
                    bedrooms_min=max(0, buyer.bedrooms_min - 1),
                    bedrooms_max=(buyer.bedrooms_max or buyer.bedrooms_min) + 1,
                    mandatory=buyer.mandatory - {"bedrooms"},
                ),
            )
        )
    for key, km, priority in buyer.proximity:
        label = f"being within {km:g} km of a {vocab.PROXIMITY_KEYS.get(key, (key,))[0]}"
        tries.append(
            (
                label,
                priority == "mandatory",
                dataclasses.replace(buyer, proximity=[x for x in buyer.proximity if x[0] != key]),
            )
        )
        if km < 10:
            tries.append(
                (
                    f"the distance to a {vocab.PROXIMITY_KEYS.get(key, (key,))[0]} (to {km * 2:g} km)",
                    priority == "mandatory",
                    dataclasses.replace(
                        buyer,
                        proximity=[
                            (k, km * 2 if k == key else d, pr) for k, d, pr in buyer.proximity
                        ],
                    ),
                )
            )
    if buyer.possession_by:
        tries.append(
            (
                "the possession date",
                buyer.possession_priority == "mandatory",
                dataclasses.replace(buyer, possession_by=None, possession_priority=None),
            )
        )
    if buyer.ready_to_move:
        tries.append(
            (
                "needing it ready to move",
                buyer.ready_to_move == "mandatory",
                dataclasses.replace(buyer, ready_to_move=None),
            )
        )
    if buyer.budget:
        tries.append(
            (
                "the budget (by 10%)",
                buyer.budget_type in ("maximum", "fixed"),
                dataclasses.replace(
                    buyer,
                    budget=buyer.budget * Decimal("1.1"),
                    budget_type="maximum",
                    stretch_pct=None,
                ),
            )
        )
    out = []
    for label, is_must, b in tries:
        res = await engine.recommend(db, b, exclude=exclude)
        n = len(res.get("results") or [])
        if n:
            out.append({"change": label, "is_must_have": is_must, "matches": n})
    # Flexible preferences first: the buyer is asked about those before any must-have.
    return sorted(out, key=lambda x: (x["is_must_have"], -x["matches"]))[:3]


async def property_answer(
    t: Turn, state: dict[str, Any], lead: Lead, p: Property, intents: list[str]
) -> None:
    db = t.ctx.db
    buyer = await crm.buyer_for(db, lead)
    comp = engine.compliance(p, buyer)
    t.fact(p, comp)
    C.focus(state, p.property_code, p.name)
    await _run(t, "get_property_details", {"property_id": p.property_code})
    s = engine.spoken(p)
    name = engine.say_name(p.name)
    t.action = "property_facts"
    said = False
    if "price" in intents or "details" in intents:
        t.say.append(
            f"{name} is {short_price(p.price_amount, p.currency, p.price_period)}"
            + (f", {s['size']}" if s.get("size") else "")
            + "."
        )
        said = True
    if "availability" in intents or p.availability not in ("available", "limited", "launching"):
        t.say.append(f"Availability: {vocab.AVAILABILITY.get(p.availability, p.availability)}.")
        said = True
    if {"possession", "construction"} & set(intents) or "details" in intents:
        if p.construction_status == "ready":
            t.say.append(f"{name} is ready to move in.")
        else:
            t.say.append(
                f"{name} is {vocab.CONSTRUCTION.get(p.construction_status, p.construction_status).lower()}"
                + (
                    f", with possession expected {p.possession_date:%B %Y}"
                    if p.possession_date
                    else "; the possession date is not in our records yet"
                )
                + "."
            )
        said = True
    if "amenities" in intents or "details" in intents:
        if p.amenities:
            t.say.append("Amenities include " + ", ".join(p.amenities[:5]) + ".")
        said = True
    if "nearby" in intents:
        near = (p.landmarks or [])[:3] + (p.connectivity or [])[:2]
        t.say.append(
            ("Nearby, from our listing data: " + "; ".join(near) + ".")
            if near
            else "Our records don't list nearby places for this one yet."
        )
        said = True
    if "investment" in intents:
        yld = (p.investment or {}).get("estimated_gross_rental_yield_pct")
        if yld:
            t.say.append(
                f"The listing estimates a gross rental yield of about {yld}%, an estimate rather than a promise."
            )
        if p.disadvantages:
            t.say.append(f"A risk to weigh: {p.disadvantages[0]}")
        said = True
    if "offers" in intents:
        kb = await _run(
            t,
            "search_verified_knowledge",
            {"question": f"offers or discounts on {p.name}", "property_id": p.property_code},
        )
        if kb.get("status") == "verified":
            t.ev.texts.extend(x["text"] for x in kb.get("passages", []))
            t.say.append(kb["passages"][0]["text"][:300])
        else:
            t.say.append(
                "I don't have a confirmed offer for this property; the team will confirm any current offers."
            )
        said = True
    if not said:
        t.say.append(f"{_line(p)}.")
    failed = [c for c in comp["checks"] if c["result"] != "pass"]
    if failed:
        t.say.append(
            f"Please note it does not meet one of your must-haves: {failed[0]['requirement']} ({failed[0]['evidence']})."
        )
    elif comp["checks"] and "details" in intents:
        t.say.append("It meets all of your must-haves.")


async def objection(
    t: Turn, state: dict[str, Any], lead: Lead, p: Property | None, intent: str, lang: str
) -> None:
    db = t.ctx.db
    si = await _run(t, "sales_intelligence", {"utterance": t.message})
    category = {
        "objection_price": "price",
        "objection_value": "price",
        "objection_location": "location",
        "objection_possession": "possession",
        "objection_trust": "trust",
        "family_decision": "decision_maker",
        "comparing_elsewhere": "competition",
    }.get(intent, "other")
    await _run(
        t,
        "record_insight",
        {
            "kind": "objection",
            "category": category,
            "detail": t.message[:300],
            **({"property_id": p.property_code} if p else {}),
        },
    )
    t.action = "handle_objection"
    t.extra["strategy"] = si.get("strategy")
    if intent in ("objection_price", "objection_value"):
        if p:
            t.fact(p)
            t.say.append(
                f"I understand. For {engine.say_name(p.name)}, the price is "
                f"{short_price(p.price_amount, p.currency, p.price_period)}"
                + (f" for {int(p.area):,} square feet" if p.area else "")
                + "."
            )
            if p.amenities:
                t.say.append("That includes " + ", ".join(p.amenities[:3]) + ".")
            buyer = await crm.buyer_for(db, lead)
            # Same size and every must-have kept; only the price ceiling is lower.
            keep = {"bedrooms"} if buyer.bedrooms_min is not None else set()
            cheaper = await engine.recommend(
                db,
                dataclasses.replace(
                    buyer,
                    budget=p.price_amount * Decimal("0.95"),
                    currency=p.currency,
                    budget_type="maximum",
                    stretch_pct=None,
                    mandatory=buyer.mandatory | keep,
                ),
                exclude=[p.id, *await crm.rejected_ids(db, lead)],
            )
            alt = (cheaper.get("results") or [None])[0]
            if alt:
                q = await _prop(db, alt["property_id"])
                if q:
                    t.fact(q, alt.get("mandatory_compliance"))
                    C.focus(state, q.property_code, q.name)
                    C.focus(state, p.property_code, p.name)
                    t.say.append(
                        f"If the price is the concern, {_line(q)} is a lower-priced option"
                        + (" with the same number of bedrooms." if keep else ".")
                    )
        t.question = "Is it the total price that's the concern, or whether it's worth it compared with other options?"
    elif intent == "objection_location":
        if p:
            t.fact(p)
            near = (p.connectivity or [])[:2]
            if near:
                t.say.append("For context, from our listing data: " + "; ".join(near) + ".")
        t.question = "Which areas would work better for you?"
    elif intent == "objection_possession":
        if p:
            t.fact(p)
            t.say.append(
                f"{engine.say_name(p.name)} is {vocab.CONSTRUCTION.get(p.construction_status, '').lower()}"
                + (f", possession expected {p.possession_date:%B %Y}" if p.possession_date else "")
                + "."
            )
        t.question = "Would you prefer ready-to-move homes instead?"
    elif intent == "objection_trust":
        kb = await _run(
            t,
            "search_verified_knowledge",
            {"question": f"builder track record RERA {p.name if p else ''}".strip()},
        )
        if kb.get("status") == "verified":
            t.ev.texts.extend(x["text"] for x in kb.get("passages", []))
            t.say.append(kb["passages"][0]["text"][:300])
        else:
            t.say.append(L.tr("fallback", lang))
        t.question = None
    elif intent == "family_decision":
        t.say.append(
            "Of course, it's a family decision. I can send the details, or arrange a visit you can all come to."
        )
        t.question = "Which would help more?"
    elif intent == "comparing_elsewhere":
        t.say.append(
            "That's sensible. I can tell you exactly what this one offers so you can compare fairly."
        )
        t.question = "What matters most to you in that comparison?"


async def visit(t: Turn, state: dict[str, Any], lead: Lead, p: Property | None, lang: str) -> None:
    if p is None:
        names = [C.short_name(x["name"]) for x in state.get("shortlist", [])[:3]]
        t.action = "clarify"
        t.question = (
            L.tr("clarify_which", lang, options=", ".join(names))
            if names
            else "Which property would you like to visit?"
        )
        return
    t.fact(p)
    C.focus(state, p.property_code, p.name)
    await _run(
        t, "record_site_visit_interest", {"response": "accepted", "property_id": p.property_code}
    )
    slots = await _run(t, "get_visit_slots", {"property_id": p.property_code})
    t.ev.visit_status = "accepted"
    if slots.get("status") != "ok" or not slots.get("slots"):
        t.action = "callback"
        t.say.append(
            "I couldn't find open visit times right now, so the team will call you to arrange one."
        )
        return
    t.action = "choose_slot"
    t.extra["slots"] = slots["slots"][:4]
    t.ev.texts.extend(x["time"] for x in slots["slots"])
    t.say.append(
        f"For {engine.say_name(p.name)}, the next open times are: "
        + "; ".join(s["time"] for s in slots["slots"][:3])
        + "."
    )
    t.say.append("The team confirms every visit after you choose a time.")
    missing = [x for x, ok in (("name", lead.full_name), ("phone number", lead.phone)) if not ok]
    t.question = "Which time suits you?" + (
        f" And may I have your {' and '.join(missing)}?" if missing else ""
    )


async def compare(t: Turn, state: dict[str, Any], target: str | None) -> None:
    pool = [x["code"] for x in state.get("shortlist", [])]
    codes = list(dict.fromkeys([c for c in [target, state.get("active"), *pool] if c]))[:2]
    if len(codes) < 2:
        t.action = "clarify"
        t.question = "Which two properties would you like me to compare?"
        return
    out = await _run(t, "compare_properties", {"property_ids": codes})
    a, b = [await _prop(t.ctx.db, c) for c in codes]
    if not (a and b) or out.get("status") != "ok":
        t.say.append("I couldn't compare those two right now.")
        return
    t.fact(a)
    t.fact(b)
    t.action = "compare"
    na, nb = engine.say_name(a.name), engine.say_name(b.name)
    t.say.append(
        f"{na} is {short_price(a.price_amount, a.currency)} and {nb} is {short_price(b.price_amount, b.currency)}."
    )
    if a.currency == b.currency and a.price_amount != b.price_amount:
        lo, hi = (a, b) if a.price_amount < b.price_amount else (b, a)
        t.say.append(f"{engine.say_name(lo.name)} is cheaper than {engine.say_name(hi.name)}.")
    if a.area and b.area and a.area != b.area:
        big, small = (a, b) if a.area > b.area else (b, a)
        t.say.append(
            f"{engine.say_name(big.name)} is bigger than {engine.say_name(small.name)} "
            f"({int(big.area):,} against {int(small.area):,} square feet)."
        )
    for p in (a, b):
        if p.construction_status != "ready" and p.possession_date:
            t.say.append(
                f"{engine.say_name(p.name)}: possession expected {p.possession_date:%B %Y}."
            )
        elif p.construction_status == "ready":
            t.say.append(f"{engine.say_name(p.name)} is ready to move in.")
    t.question = "Which matters more to you: price, space or moving in sooner?"


# ---------------------------------------------------------------- the turn


async def consult(ctx: Any, a: dict[str, Any]) -> dict[str, Any]:
    message = str(a.get("message") or "").strip()[:1000]
    db = ctx.db
    call: Call = ctx.call
    state = {**C.fresh(), **(call.state or {})}
    state["turns"] = int(state.get("turns", 0)) + 1
    lang = L.update(state, message)
    canon = L.canonical(message)
    f = await U.facts(db, canon)
    cls = U.classify(canon, f)
    intents, primary = cls["intents"], cls["primary"]
    t = Turn(ctx, message)
    t.ev.allowed_numbers = {str(x) for x in (f.get("bedrooms"),) if x is not None}
    lead = await ctx.lead()
    if state["turns"] == 1:
        await _continuity(ctx, state, lead)
    lead, changes = await remember(t, lead, f)
    lead.language = lang
    call.language = lang
    pending = state.pop("pending_confirm", None)
    if (
        pending
        and (f.get("yes") or f.get("no"))
        and not any(r["key"] == pending for r in f.get("requirements") or [])
    ):
        rows = [r for r in await memory.active(db, lead.id) if r.key == pending]
        value = rows[0].value if rows else "nearby"
        soft = bool(re.search(U.NOT_MUST, canon.lower()))
        priority = (
            "strong" if f.get("yes") and soft else ("mandatory" if f.get("yes") else "flexible")
        )
        await memory.save(
            db,
            lead,
            pending,
            value,
            priority=priority,
            source="explicit",
            call_id=ctx.call.id,
            actor="ai",
        )
        t.trail.append(f"confirmed:{pending}={priority}")
        if primary in ("other", "greeting", "thanks"):
            primary = "discover"
    if f.get("requirements") and primary in ("other", "greeting"):
        primary = "discover"
    if f.get("claimed_amount"):
        intents = ["price", *[i for i in intents if i != "price"]]
        if primary in ("other", "discover", "details"):
            primary = "price"
    searchy = any(
        k in f
        for k in (
            "city",
            "locality",
            "bedrooms",
            "budget",
            "property_type",
            "requirements",
            "purpose",
        )
    )
    # The buyer's own stated values may be repeated back to them.
    t.ev.texts.extend(str(v) for v in crm.profile_text(lead).values())
    if a.get("property_id"):
        f.setdefault("ref", {"kind": "code", "code": str(a["property_id"]).upper()})
    res = C.resolve(state, canon, f, intents)
    target = await _prop(db, res.code)
    if primary in FACT_INTENTS and target is None and searchy:
        primary = "discover"  # "ready to move in Howrah, 4 BHK" is a search, not a question
    if f.get("rejection") and target:
        t.fact(target)
        await _run(
            t,
            "record_insight",
            {"kind": "rejected", "property_id": target.property_code, "detail": f["rejection"]},
        )
        C.drop(state, target.property_code)
        t.say.append(f"Noted, I won't suggest {engine.say_name(target.name)} again.")
        target = None
        if primary.startswith("objection"):
            primary = "discover"
    if changes:
        t.say.append(
            "I've updated that: "
            + "; ".join(c.split(":", 1)[0] + " now " + c.split("->")[-1].strip() for c in changes)
            + "."
        )

    # ---- decide: the first matching rule wins (order = business priority)
    if primary == "guard":
        t.action = "refuse"
        t.say.append(
            "I can only help with your own property search. I can't share other buyers' details or internal information."
        )
    elif primary in ("human", "complaint", "legal"):
        out = await _run(
            t,
            "transfer_to_human",
            {
                "reason": t.message[:300],
                "category": {
                    "human": "asked_for_person",
                    "complaint": "complaint",
                    "legal": "legal",
                }[primary],
                **({"property_id": target.property_code} if target else {}),
            },
        )
        t.action = "transfer" if out.get("transfer_allowed") else "callback"
        t.say.append(L.tr("handoff", lang))
        t.say.append(
            "I'm connecting you now."
            if out.get("transfer_allowed")
            else "A member of our sales team will call you back."
        )
        if not lead.phone:
            t.question = "What's the best number to reach you on?"
    elif primary == "visit_status":
        out = await _run(t, "change_site_visit", {"action": "details"})
        t.action = "visit_status"
        if out.get("status") == "ok" and out.get("time"):
            vp = await _prop(db, out.get("property_id"))
            if vp:
                t.fact(vp)
            name = engine.say_name(out.get("property") or "the property")
            t.ev.texts.append(str(out["time"]))
            t.ev.visit_status = out.get("state")
            t.say.append(
                f"Your visit to {name} on {out['time']} is "
                + (
                    "confirmed."
                    if out.get("state") == "confirmed"
                    else "requested; the team will confirm it shortly."
                )
            )
        else:
            t.say.append("I can't find a booked visit for you yet.")
            t.question = L.tr("offer_visit", lang)
    elif primary == "cancel_visit":
        out = await _run(t, "change_site_visit", {"action": "cancel"})
        t.action = "cancel_visit"
        t.say.append(
            "Your visit is cancelled."
            if out.get("cancelled")
            else "I couldn't find a booked visit to cancel."
        )
    elif primary == "reschedule_visit":
        out = await _run(t, "change_site_visit", {"action": "details"})
        t.action = "reschedule_visit"
        if out.get("status") == "ok" and out.get("property_id"):
            p = await _prop(db, out.get("property_id"))
            await visit(t, state, lead, p, lang)
            t.action = "reschedule_visit"
        else:
            t.say.append("I couldn't find a booked visit to move.")
    elif primary == "callback":
        out = await _run(
            t,
            "request_callback",
            {"preferred_time": "as requested", **({"phone": lead.phone} if lead.phone else {})},
        )
        t.action = "callback"
        t.say.append(
            "A member of the team will call you back."
            if out.get("status") == "ok"
            else "I'll need a phone number for the callback."
        )
    elif primary in OBJECTIONS:
        await objection(t, state, lead, target, primary, lang)
    elif primary == "compare":
        await compare(t, state, res.code)
    elif primary == "visit":
        if res.clarify is not None and not target:
            t.action = "clarify"
            t.question = (
                L.tr(
                    "clarify_which",
                    lang,
                    options=", ".join(C.short_name(n) for n in res.clarify[:3]),
                )
                if res.clarify
                else "Which property would you like to visit?"
            )
        else:
            await visit(t, state, lead, target, lang)
    elif primary in FACT_INTENTS and (target or res.clarify is not None):
        if target:
            await property_answer(t, state, lead, target, intents)
            t.question = t.question or L.tr("offer_visit", lang)
        else:
            t.action = "clarify"
            t.question = (
                L.tr(
                    "clarify_which",
                    lang,
                    options=", ".join(C.short_name(n) for n in (res.clarify or [])[:3]),
                )
                if res.clarify
                else "Which property do you mean?"
            )
    elif primary in ("payment_process", "offers", "other") or (
        primary in FACT_INTENTS and not target
    ):
        faq = (
            await _run(t, "get_faq_answer", {"question": message})
            if primary == "payment_process" or _is_question(canon)
            else {}
        )
        if faq.get("status") == "ok" and faq.get("answer"):
            t.action = "answer_faq"
            t.say.append(faq["answer"])
        else:
            kb = await _run(t, "search_verified_knowledge", {"question": canon.split("¦")[0]})
            if kb.get("status") == "verified":
                t.action = "answer_knowledge"
                t.ev.texts.extend(x["text"] for x in kb["passages"])
                t.say.append(kb["passages"][0]["text"][:400])
            elif primary == "other" and not changes and not f:
                t.action = "unknown"
                t.say.append(L.tr("fallback", lang))
            else:
                t.action = "unknown"
                t.say.append(L.tr("fallback", lang))
    elif primary == "not_ready":
        t.action = "respect_pace"
        t.say.append("No rush at all. I can send you the details to look at in your own time.")
        t.question = "Would that help?"
    elif primary in ("goodbye", "thanks"):
        t.action = "close"
        t.say.append(
            "Thank you for calling."
            + (" The team will confirm your visit." if await _open_visit(db, lead) else "")
        )
    else:  # discover, identity, greeting, investment without a property
        if primary == "greeting" and (
            crm.profile_text(lead).get("budget") or state.get("previous")
        ):
            t.say.append(
                "Welcome back" + (f", {lead.full_name.split()[0]}" if lead.full_name else "") + "."
            )
        q = await _confirm_inferred(t, state, lead, lang)
        if q:
            t.action, t.question = "confirm_requirement", q
            state["pending_confirm"] = t.extra.get("confirming")
        else:
            q = _next_question(t, state, lead, lang)
            if q and (len(_missing(lead)) > 2 or "location" in _missing(lead)):
                t.action, t.question = "ask", q
            else:
                await recommend(t, state, lead, lang, more=bool(f.get("more")))
                if q and t.action == "recommend":
                    t.question = q  # still useful to learn, after showing options
    if t.question:
        # Never ask the same question a third time in one call.
        qs = state.setdefault("questions", {})
        key = t.question.strip().lower()[:120]
        if qs.get(key, 0) >= 2:
            t.question = None
        else:
            qs[key] = qs.get(key, 0) + 1
    if t.ev.cap is None:
        b = await crm.buyer_for(db, lead)
        if b.budget_type in ("maximum", "fixed") and b.cap() is not None:
            t.ev.cap, t.ev.cap_currency = b.cap(), b.currency
    t.ev.visit_status = t.ev.visit_status or await _open_visit(db, lead)
    draft = " ".join(t.say)
    say, problems = V.guard(draft, t.ev, lang) if draft else ("", [])
    C.log(state, primary, t.action, "; ".join(problems[:2]))
    call.state = state  # reassign so the JSON change is saved
    out: dict[str, Any] = {
        "status": "ok",
        "next_action": t.action,
        "say": say,
        **({"next_question": t.question} if t.question else {}),
        "intents": intents[:4],
        **({"concerns": cls["underlying"]} if cls["underlying"] else {}),
        "language": lang,
        "reply_language": L.voice_hint(lang)["reply_language"],
        "properties": t.properties,
        "decision_trail": t.trail[:12],
        "grounding": "Say only what is in `say` and `next_question`, in your own words. Don't add "
        "prices, dates, distances, offers or promises that are not there.",
        **{
            k: v
            for k, v in t.extra.items()
            if k in ("slots", "relax_options", "asking", "confirming", "identity")
        },
    }
    if problems:
        out["validation"] = {"removed": len(problems), "problems": problems[:4]}
    if res.source:
        out["resolved"] = {"property_id": res.code, "by": res.source}
    return out


def _is_question(text: str) -> bool:
    head = text.split("¦")[0].lower()
    return "?" in head or bool(
        re.match(
            r"\s*(what|which|how|when|where|why|who|is|are|do|does|can|could|will|would|should|tell me|kya|kaise|kitna|koto|ki|কি|কত|क्या|कैसे)\b",
            head,
        )
    )


async def _open_visit(db: Any, lead: Lead) -> str | None:
    v = await db.scalar(
        select(SiteVisit.status)
        .where(
            SiteVisit.lead_id == lead.id,
            SiteVisit.status.in_(["requested", "confirmed", "rescheduled"]),
        )
        .order_by(SiteVisit.created_at.desc())
        .limit(1)
    )
    return v


async def _continuity(ctx: Any, state: dict[str, Any], lead: Lead) -> None:
    """Carry the buyer's previous call into this one: only for a recognised buyer."""
    if not lead.identity_verified_at:
        return
    prev = await ctx.db.scalar(
        select(Call)
        .where(Call.lead_id == lead.id, Call.id != ctx.call.id)
        .order_by(Call.started_at.desc())
        .limit(1)
    )
    if prev and (prev.state or {}).get("shortlist"):
        state["previous"] = {
            "shortlist": prev.state["shortlist"],
            "active": prev.state.get("active"),
        }
        if not state.get("shortlist"):
            state["shortlist"] = list(prev.state["shortlist"])
            state["active"] = prev.state.get("active")
    if prev and prev.language and state.get("language", "en") == "en":
        state["language"] = prev.language
    rows = await ctx.db.scalars(
        select(LeadProperty).where(
            LeadProperty.lead_id == lead.id, LeadProperty.relation == "rejected"
        )
    )
    rejected = {lp.property_id for lp in rows}
    if rejected:
        codes = set(
            await ctx.db.scalars(select(Property.property_code).where(Property.id.in_(rejected)))
        )
        state["shortlist"] = [x for x in state.get("shortlist", []) if x["code"] not in codes]
