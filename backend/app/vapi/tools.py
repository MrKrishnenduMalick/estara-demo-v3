"""Priya's tools: one definition (name, description, JSON schema) and one handler each.

The same handlers serve Vapi's Function tools (through the gateway) and the simulated call.
Every handler sees only the current caller's lead, returns facts from the database in
ready-to-say words, and never invents a price, date, offer or appointment."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.crm import service as crm
from app.models import (
    BuyerPreferences,
    Call,
    Lead,
    LeadEvent,
    LeadProperty,
    Property,
    Setting,
    SiteVisit,
    TeamMember,
)
from app.money import USD_RATES, to_usd
from app.notify import notify
from app.parsing import parse_amount, parse_int
from app.properties import engine
from app.settings import get_settings
from app.visits import service as visits

CONFIRM = "Say the team will confirm this; do not guess."


@dataclass
class ToolContext:
    db: AsyncSession
    call: Call
    actor: str = "ai"

    async def lead(self) -> Lead:
        from app.memory import service as memory

        if self.call.lead_id:
            lead = await memory.resolve(self.db, await self.db.get(Lead, self.call.lead_id))
            if lead:
                self.call.lead_id = lead.id
                return lead
        lead = None
        if self.call.caller_number:
            # Caller ID: the same number as an earlier buyer is the same buyer.
            lead = await memory.find_by_phone(self.db, self.call.caller_number)
            if lead is not None and self.call.channel == "phone":
                lead.identity_method = "caller_id"
                lead.identity_verified_at = datetime.now(UTC)
        if lead is None:
            source = {"phone": "phone_call", "simulated": "simulated_call"}.get(
                self.call.channel, "web_call"
            )
            lead = Lead(
                preferences=BuyerPreferences(),
                source=source,
                phone=self.call.caller_number,
                status="new",
                data_source=self.call.data_source,
            )
            self.db.add(lead)
            await self.db.flush()
            await crm.event(
                self.db,
                lead,
                "call",
                f"First contact by {source.replace('_', ' ')}",
                actor="system",
            )
        crm.prefs(lead)
        self.call.lead_id = lead.id
        crm.touch(lead)
        await crm.advance(self.db, lead, "contacted", actor=self.actor)
        await self.db.flush()
        return lead


Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]
HANDLERS: dict[str, Handler] = {}
DEFINITIONS: list[dict[str, Any]] = []


# What the caller hears while a tool runs. Without this Vapi plays its own filler ("Hold on a
# sec", "This'll just take a sec") on every call, which interrupts Priya mid-sentence. Quick
# background saves stay silent; real lookups get one short line that says what she is doing.
START_MESSAGES = {
    "get_buyer_profile": "",
    "update_buyer_profile": "",
    "record_insight": "",
    "qualify_buyer": "",
    "create_follow_up": "",
    "get_faq_answer": "",
    "transfer_to_human": "",
    "search_properties": "Let me look through our listings.",
    "recommend_properties": "Let me find the best matches for you.",
    "compare_properties": "Let me put those side by side.",
    "get_property_details": "Let me pull up the details.",
    "get_visit_slots": "Let me check the visit times.",
    "book_site_visit": "Booking that for you now.",
    "change_site_visit": "Let me update that visit.",
    "request_callback": "I'll note that for the team.",
}
FAILED_MESSAGE = "Sorry, I couldn't get that just now. The team will confirm it for you."


def tool_messages(name: str) -> list[dict[str, str]]:
    return [
        {"type": "request-start", "content": START_MESSAGES.get(name, "")},
        {"type": "request-failed", "content": FAILED_MESSAGE},
    ]


def tool(
    name: str, description: str, properties: dict[str, Any], required: list[str] | None = None
) -> Callable[[Handler], Handler]:
    def wrap(fn: Handler) -> Handler:
        HANDLERS[name] = fn
        DEFINITIONS.append(
            {
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required or [],
                },
            }
        )
        return fn

    return wrap


S = {"type": "string"}
I = {"type": "integer"}  # noqa: E741
N = {"type": "number"}
B = {"type": "boolean"}
SL = {"type": "array", "items": {"type": "string"}}
NEEDS_KEYS = ("cities", "localities", "property_types", "bedrooms_min", "budget_amount")

SEARCH_PROPS = {
    "city": S | {"description": "City, e.g. Kolkata, Dubai, London"},
    "locality": S | {"description": "Neighbourhood or area, e.g. New Town, Dubai Marina"},
    "country": S,
    "property_type": S | {"enum": sorted(vocab.PROPERTY_TYPES)},
    "listing_type": S | {"enum": ["sale", "rent"]},
    "bedrooms": I,
    "budget": S | {"description": "As the caller said it, e.g. '80 lakh', '2 million dirhams'"},
    "budget_type": S | {"enum": sorted(vocab.BUDGET_TYPES)},
    "area_min": N,
    "amenities": SL,
    "purpose": S | {"enum": sorted(vocab.PURPOSES)},
    "ready_to_move": B,
}


PID = {
    "type": "string",
    "description": "The property_id from a search or recommendation result, e.g. EST-IN-KOL-0012",
}


async def _property(
    db: AsyncSession, ref: Any, lead_id: uuid.UUID | None = None
) -> Property | None:
    """Find a property from whatever the model passes: an id, a code, or a spoken name such as
    "Skylark Gardens unit A906 in New Town". Names are matched against the properties already
    discussed with this caller first, so a loosely worded name still finds the right home."""
    if not ref:
        return None
    ref = str(ref).strip()
    try:
        return await db.get(Property, uuid.UUID(ref))
    except ValueError:
        pass
    code = re.search(r"EST-[A-Z]{2}-[A-Z]{3}-\d{4}", ref.upper())
    if code:
        p = await db.scalar(select(Property).where(Property.property_code == code[0]))
        if p:
            return p
    # The voice hears names as "Skylark Gardens unit A 508"; the data says "A-0508".
    ref = re.sub(
        r"\bunit ([A-Za-z]) ?-?(\d+)", lambda m: f"{m[1].upper()}-{m[2].zfill(4)}", ref, flags=re.I
    )
    p = await db.scalar(select(Property).where(Property.name.ilike(f"%{ref}%")).limit(1))
    if p:
        return p
    words = set(re.findall(r"[a-z0-9-]{2,}", ref.lower()))
    candidates: list[Property] = []
    if lead_id:
        candidates = list(
            await db.scalars(
                select(Property)
                .join(LeadProperty, LeadProperty.property_id == Property.id)
                .where(LeadProperty.lead_id == lead_id)
            )
        )
    unit = re.search(r"\b[A-Z]-\d{4}\b", ref)
    if unit:
        candidates += list(
            await db.scalars(select(Property).where(Property.name.ilike(f"%{unit[0]}%")).limit(20))
        )

    def overlap(x: Property) -> int:
        return len(words & set(re.findall(r"[a-z0-9-]{2,}", x.name.lower())))

    best = max(candidates, key=overlap, default=None)
    return best if best is not None and overlap(best) >= 2 else None


def _merge_search_args(lead: Lead, a: dict[str, Any]) -> list[str]:
    """Save what the caller said into their profile; returns the fields updated."""
    p = crm.prefs(lead)
    changed = []
    if a.get("city"):
        p.cities = sorted({*p.cities, str(a["city"]).strip().title()})
        changed.append("city")
    if a.get("locality"):
        p.localities = sorted({*p.localities, str(a["locality"]).strip()})
        changed.append("locality")
    if a.get("country"):
        p.countries = [str(a["country"]).strip()]
    if a.get("property_type") in vocab.PROPERTY_TYPES:
        p.property_types = sorted({*p.property_types, a["property_type"]})
        changed.append("type")
    if a.get("listing_type") in vocab.LISTING_TYPES:
        p.listing_type = a["listing_type"]
    beds = parse_int(a.get("bedrooms"))
    if beds is not None:
        p.bedrooms_min = p.bedrooms_max = beds
        changed.append("bedrooms")
    if a.get("budget"):
        amount, cur = parse_amount(a["budget"], p.budget_currency or _guess_currency(p))
        if amount:
            p.budget_amount, p.budget_currency = amount, cur or "USD"
            changed.append("budget")
    if a.get("budget_type") in vocab.BUDGET_TYPES:
        p.budget_type = a["budget_type"]
    stretch = parse_int(a.get("stretch_percent"))
    if stretch is not None and 0 < stretch <= 50:
        p.stretch_pct = stretch  # the buyer's stated ceiling above the budget
        changed.append("stretch")
    if a.get("area_min"):
        p.area_min = crm.as_decimal(a["area_min"])
    if a.get("amenities"):
        p.amenities = sorted({*p.amenities, *[str(x) for x in a["amenities"]]})
    if a.get("purpose") in vocab.PURPOSES:
        p.purpose = a["purpose"]
    return changed


def _guess_currency(p: Any) -> str | None:
    cities = " ".join(p.cities + p.countries).lower()
    for words, cur in (
        ("dubai abu dhabi emirates", "AED"),
        ("london manchester birmingham uk", "GBP"),
        ("toronto vancouver canada", "CAD"),
        ("singapore", "SGD"),
        ("sydney australia", "AUD"),
        ("lisbon portugal", "EUR"),
        ("new york houston los angeles chicago usa", "USD"),
    ):
        if any(w in cities for w in words.split()):
            return cur
    return "INR" if cities else None


@tool(
    "search_properties",
    "Search available properties in the database. Use whenever the caller gives or changes "
    "what they want (location, type, bedrooms, budget). Returns up to 5 matches with "
    "ready-to-say facts. Never describe a property that is not in the results.",
    SEARCH_PROPS,
)
async def search_properties(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    before = _snapshot(lead)
    _merge_search_args(lead, a)
    await _remember_changes(ctx, lead, before)
    b = await crm.buyer_for(ctx.db, lead)
    cap = b.cap()
    c = engine.Criteria(
        cities=b.cities,
        localities=b.localities,
        countries=b.countries,
        property_types=b.property_types,
        listing_type=b.listing_type or "sale",
        bedrooms_min=b.bedrooms_min,
        bedrooms_max=b.bedrooms_max,
        price_max=cap,
        currency=b.currency,
        area_min=b.area_min,
        amenities=b.amenities[:3],
        availability=list(engine.LIVE),
        purpose=b.purpose,
        construction_status="ready" if a.get("ready_to_move") else None,
        exclude_ids=await crm.rejected_ids(ctx.db, lead),
    )
    rows, total, excluded = await _compliant_search(ctx, c, b)
    if not rows and b.localities and "location" not in b.mandatory:
        c.localities = []
        rows, total, excluded = await _compliant_search(ctx, c, b)
    await crm.rescore(ctx.db, lead)
    if not rows and excluded:
        return {
            "status": "none",
            "matches": 0,
            "message": "Properties match the search, but none meets every must-have.",
            "excluded": excluded,
            "suggest": "Say so honestly and ask whether that requirement can change.",
        }
    if not rows:
        return {
            "status": "none",
            "matches": 0,
            "message": "No available property matches all of that"
            + (" within the budget" if cap else "")
            + ".",
            "suggest": "Offer to widen the area, change the size, or "
            + ("adjust the budget." if cap else "set a budget."),
            "budget_rule": "Never suggest anything above a maximum or fixed budget.",
        }
    return {
        "status": "ok",
        "matches": total,
        "showing": len(rows),
        "properties": [
            engine.spoken(p) | {"meets_must_haves": True} if _has_musts(b) else engine.spoken(p)
            for p in rows
        ],
        **({"excluded_for_must_haves": excluded} if excluded else {}),
        "hint": "Mention at most two or three, then ask what matters most to them.",
    }


def _has_musts(b: engine.Buyer) -> bool:
    return bool(
        b.mandatory
        or any(x[2] == "mandatory" for x in b.proximity)
        or b.possession_priority == "mandatory"
        or b.ready_to_move == "mandatory"
    )


async def _compliant_search(
    ctx: ToolContext, c: engine.Criteria, b: engine.Buyer
) -> tuple[list[Property], int, list[dict[str, Any]]]:
    """Search, then drop anything failing a must-have (checked against the stored data)."""
    if not _has_musts(b):
        rows, total = await engine.search(ctx.db, c, page_size=5)
        return rows, total, []
    if "bedrooms" in b.mandatory and b.bedrooms_min is not None:
        c.bedrooms_min, c.bedrooms_max = b.bedrooms_min, b.bedrooms_max or b.bedrooms_min
    rows, _ = await engine.search(ctx.db, c, page_size=100)
    keep, excluded = [], []
    for p in rows:
        check = engine.compliance(p, b)
        if check["compliant"]:
            keep.append(p)
        elif len(excluded) < 3:
            excluded.append(
                {
                    "name": engine.say_name(p.name),
                    "failed": [
                        f"{x['requirement']}: {x['evidence']}"
                        for x in check["checks"]
                        if x["result"] != "pass"
                    ],
                }
            )
    return keep[:5], len(keep), excluded


@tool(
    "recommend_properties",
    "Recommend up to 3 properties for this caller, each labelled (best within budget, best "
    "value, best for family, best investment, best location) with why it fits, its limitation "
    "and how it differs from the others. Use after you know location and budget or type.",
    SEARCH_PROPS | {"exclude_property_ids": SL},
)
async def recommend_properties(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    before = _snapshot(lead)
    _merge_search_args(lead, a)
    await _remember_changes(ctx, lead, before)
    exclude = await crm.rejected_ids(ctx.db, lead)
    for ref in a.get("exclude_property_ids") or []:
        p = await _property(ctx.db, ref, ctx.call.lead_id)
        if p:
            exclude.append(p.id)
    out = await engine.recommend(ctx.db, await crm.buyer_for(ctx.db, lead), exclude=exclude)
    for r in out["results"]:
        await crm.link_property(
            ctx.db,
            lead,
            uuid.UUID(r["id"]),
            "recommended",
            f"{r['label']}: {'; '.join(r['why_it_fits'])}",
        )
        r.pop("id")
        r.pop("score")
    if out["results"]:
        await crm.advance(ctx.db, lead, "property_recommended", actor=ctx.actor)
        await crm.event(
            ctx.db,
            lead,
            "recommendation",
            ", ".join(r["name"] for r in out["results"]),
            actor=ctx.actor,
        )
    await crm.rescore(ctx.db, lead)
    status = "ok" if out["results"] else "none"
    return {
        "status": status,
        **out,
        "hint": "If 'relaxed' is not empty, first say there was no exact match and what was "
        "widened. If 'excluded' lists homes that failed a must-have, never offer them as "
        "matches. Explain why the first one fits and its limitation honestly; for a result "
        "with ceiling_unconfirmed, ask the buyer's real ceiling before discussing it. Then "
        "ask if they would like to see it in person.",
    }


@tool(
    "compare_properties",
    "Compare 2 or 3 properties on price, space, price per area, location, transit, amenities, "
    "readiness and budget fit. Returns which one wins on each point.",
    {"property_ids": SL | {"description": "Property ids (e.g. EST-IN-KOL-0012) or names"}},
    ["property_ids"],
)
async def compare_properties(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    props = []
    for ref in (a.get("property_ids") or [])[:3]:
        p = await _property(ctx.db, ref, ctx.call.lead_id)
        if p and p.id not in {x.id for x in props}:
            props.append(p)
    if len(props) < 2:
        return {
            "status": "needs",
            "message": "Two or three known properties are needed. "
            "Use the property ids from earlier results.",
        }
    pr = crm.prefs(lead)
    result = engine.compare(
        props, pr.budget_amount, pr.budget_currency, await engine.locality_medians(ctx.db)
    )
    for p in props:
        await crm.link_property(ctx.db, lead, p.id, "compared")
    for r in result["properties"]:
        r.pop("id")
    return {
        "status": "ok",
        **result,
        "hint": "Say it conversationally: which one suits which priority.",
    }


@tool(
    "get_property_details",
    "Full facts for one property: price, size, status and possession, availability, "
    "amenities, connectivity, advantages and limitations. Use before answering detailed "
    "questions about a property.",
    {"property_id": S | {"description": "Property id or name from earlier results"}},
    ["property_id"],
)
async def get_property_details(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    p = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if p is None:
        return {
            "status": "unavailable",
            "message": "That property is not in our data.",
            "instruction": CONFIRM,
        }
    await crm.link_property(ctx.db, lead, p.id, "viewed")
    yld = (p.investment or {}).get("estimated_gross_rental_yield_pct")
    out = engine.spoken(p) | {
        "status": "ok",
        "developer": p.developer.name if p.developer else None,
        "furnishing": (p.furnishing or "").replace("_", "-") or None,
        "floor": f"floor {p.floor} of {p.total_floors}"
        if p.floor is not None and p.total_floors
        else None,
        "parking": p.parking,
        "amenities": p.amenities[:10],
        "connectivity": p.connectivity,
        "nearby": p.landmarks[:4],
        "advantages": p.advantages[:4],
        "limitations": p.disadvantages[:3],
        "talking_points": p.talking_points[:3],
        "rental_yield_estimate": f"{yld}% gross, an estimate from the listing data, not a guarantee"
        if yld
        else None,
        "not_in_data": "payment plans, discounts and offers: the team confirms these",
    }
    if p.availability in ("sold_out", "on_hold"):
        out["instruction"] = "This one is not available now. Say so, then offer similar ones."
    return {k: v for k, v in out.items() if v not in (None, [], "")}


@tool(
    "get_buyer_profile",
    "What we already know about this caller: their needs, budget, recommended properties and "
    "visits. Use at the start of the call and before asking questions, so you never ask "
    "twice.",
    {},
)
async def get_buyer_profile(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    linked = list(
        await ctx.db.scalars(
            select(LeadProperty)
            .where(LeadProperty.lead_id == lead.id, LeadProperty.relation == "recommended")
            .limit(5)
        )
    )
    upcoming = list(
        await ctx.db.scalars(
            select(SiteVisit).where(
                SiteVisit.lead_id == lead.id,
                SiteVisit.status.in_(["requested", "confirmed", "rescheduled"]),
            )
        )
    )
    from app.memory import service as memory

    missing = [
        k
        for k in ("locations", "budget", "property_types", "timeline", "name")
        if k not in crm.profile_text(lead)
    ]
    reqs = await memory.active(ctx.db, lead.id)
    rejected = list(
        await ctx.db.scalars(
            select(LeadProperty).where(
                LeadProperty.lead_id == lead.id, LeadProperty.relation == "rejected"
            )
        )
    )
    open_questions = list(
        await ctx.db.scalars(
            select(LeadEvent.detail)
            .where(LeadEvent.lead_id == lead.id, LeadEvent.kind == "unanswered")
            .order_by(LeadEvent.created_at.desc())
            .limit(3)
        )
    )
    earlier = await memory.recall(ctx.db, lead)
    return {
        "status": "ok",
        "returning_buyer": earlier["previous_calls"] > 0,
        **({"earlier_contact": earlier} if earlier["previous_calls"] else {}),
        "identity": "verified" if lead.identity_verified_at else "this call only",
        "profile": crm.profile_text(lead),
        "requirements": memory.spoken(reqs),
        "rejected": [f"{lp.property.name}: {lp.reason or 'no reason given'}" for lp in rejected],
        "open_questions_from_before": open_questions,
        "recommended": [lp.property.name for lp in linked],
        "visits": [
            f"{v.property.name if v.property else 'a property'}: "
            f"{visits.label(v.scheduled_at, v.property.city if v.property else None)}"
            f" ({v.status})"
            for v in upcoming
        ],
        "still_unknown": missing,
        "note": "Earlier answers are context, not evidence: look facts up again before "
        "repeating them.",
    }


@tool(
    "update_buyer_profile",
    "Save what the caller tells you about themselves and their needs, as soon as they say "
    "it: name, phone, budget and how flexible it is, timeline, purpose, financing, "
    "decision makers, family size, preferences.",
    {
        "name": S,
        "phone": S,
        "email": S,
        "city": S,
        "locality": S,
        "country": S,
        "property_type": S | {"enum": sorted(vocab.PROPERTY_TYPES)},
        "listing_type": S | {"enum": ["sale", "rent"]},
        "bedrooms": I,
        "budget": S | {"description": "As said, e.g. '1.2 crore', 'AED 2 million'"},
        "budget_type": S
        | {
            "enum": sorted(vocab.BUDGET_TYPES),
            "description": "maximum = never above; flexible = can stretch",
        },
        "stretch_percent": I,
        "purpose": S | {"enum": sorted(vocab.PURPOSES)},
        "timeline": S | {"description": "When they want to buy, e.g. 'in 3 months'"},
        "financing": S | {"enum": sorted(vocab.FINANCING)},
        "decision_makers": S,
        "decision_makers_involved": B,
        "family_size": I,
        "amenities": SL,
        "site_visit_interest": B,
    },
)
async def update_buyer_profile(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    from app.memory import service as memory

    lead = await ctx.lead()
    p = crm.prefs(lead)
    before = _snapshot(lead)
    saved = _merge_search_args(lead, a)
    if a.get("name"):
        lead.full_name = str(a["name"]).strip()[:120]
        saved.append("name")
    identity_note = None
    if a.get("phone"):
        lead, outcome = await memory.assign_phone(
            ctx.db, lead, a["phone"], lead.full_name, call=ctx.call
        )
        p = crm.prefs(lead)
        if outcome in ("saved", "recognised", "not_verified"):
            saved.append("phone")
        if outcome == "recognised":
            identity_note = "Returning buyer recognised by phone and name: call get_buyer_profile "
            identity_note += "and use what is known; don't ask again."
        elif outcome == "not_verified":
            # Someone else's record has this number: nothing is merged or revealed.
            identity_note = "This number is on an earlier enquiry under another name. Treat "
            identity_note += "them as a new buyer and don't mention any earlier details."
    if a.get("email") and "@" in str(a["email"]):
        lead.email = str(a["email"]).strip()[:254]
        saved.append("email")
    if a.get("stretch_percent") is not None:
        p.stretch_pct = max(0, min(50, parse_int(a["stretch_percent"]) or 0))
        p.budget_type = p.budget_type or "flexible"
    if a.get("timeline"):
        p.timeline_text = str(a["timeline"])[:120]
        p.timeline_months = months_from(str(a["timeline"]))
        saved.append("timeline")
    for f in ("financing", "decision_makers"):
        if a.get(f):
            setattr(p, f, str(a[f])[:200])
            saved.append(f)
    for f in ("decision_makers_involved", "site_visit_interest"):
        if a.get(f) is not None:
            setattr(p, f, bool(a[f]))
    if a.get("family_size"):
        p.family_size = parse_int(a["family_size"])
    if a.get("budget_type") in vocab.BUDGET_TYPES:
        saved.append("budget type")
    if p.budget_amount and (p.cities or p.localities) and (p.property_types or p.bedrooms_min):
        await crm.advance(ctx.db, lead, "qualified", actor=ctx.actor)
    changes = await _remember_changes(ctx, lead, before)
    score = await crm.rescore(ctx.db, lead)
    out: dict[str, Any] = {
        "status": "ok",
        "saved": sorted(set(saved)),
        "temperature": score["temperature"],
        "profile": crm.profile_text(lead),
    }
    if changes:
        out["changed_from_before"] = changes
    if identity_note:
        out["identity_check"] = identity_note
    return out


# Profile fields whose changes are kept as requirement history (key in buyer memory).
_TRACKED = {
    "locations": "location",
    "budget": "budget",
    "bedrooms": "bedrooms",
    "property_types": "property_type",
    "purpose": "purpose",
    "timeline": "timeline",
}


def _snapshot(lead: Lead) -> dict[str, Any]:
    t = crm.profile_text(lead)
    return {k: t.get(k) for k in _TRACKED}


async def _remember_changes(ctx: ToolContext, lead: Lead, before: dict[str, Any]) -> list[str]:
    """Record what the buyer said as requirement history; an earlier value is superseded,
    never silently overwritten. Returns the changes ("budget: 80 lakh -> 1 crore")."""
    from app.memory import service as memory

    after = _snapshot(lead)
    p = crm.prefs(lead)
    changes = []
    for field_, key in _TRACKED.items():
        if after[field_] in (None, "") or after[field_] == before[field_]:
            continue
        priority = None
        if key == "budget":
            priority = {
                "maximum": "mandatory",
                "fixed": "mandatory",
                "flexible": "flexible",
                "preferred": "strong",
                "undecided": "exploratory",
            }.get(p.budget_type or "")
        _row, old, what = await memory.save(
            ctx.db,
            lead,
            key,
            after[field_],
            priority=priority,
            call_id=ctx.call.id,
            actor=ctx.actor,
        )
        if what == "changed" and old is not None:
            changes.append(f"{field_}: {old.value} -> {after[field_]}")
            await crm.event(
                ctx.db,
                lead,
                "requirement_change",
                f"{field_}: {old.value} → {after[field_]}",
                actor=ctx.actor,
                call_id=ctx.call.id,
            )
    return changes


def months_from(text: str) -> int | None:
    t = text.lower()
    if any(w in t for w in ("immediately", "asap", "right away", "this month", "now")):
        return 1
    if "next month" in t:
        return 2
    n = parse_int(t)
    if "year" in t:
        return 12 * (n or 1)
    if "week" in t:
        return 1
    if n and ("month" in t):
        return n
    if any(w in t for w in ("explor", "not sure", "no hurry", "just looking")):
        return 24
    return None


@tool(
    "record_insight",
    "Record an objection, a buying signal, interest in a property, or a property the buyer "
    "rejected (kind rejected, with the property_id and the reason: it won't be suggested "
    "again), the moment you hear it. "
    "Objection categories: price, location, size, amenities, family, not_ready, exploring, "
    "trust, information, payment_plan, comparison, visit, investment_returns. Signal "
    "categories: visit_interest, availability, payment, possession, decision, urgency, "
    "specific_unit.",
    {
        "kind": S | {"enum": sorted(vocab.INSIGHT_KINDS)},
        "category": S,
        "detail": S,
        "property_id": PID,
    },
    ["kind", "detail"],
)
async def record_insight(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    kind = a.get("kind")
    if kind not in vocab.INSIGHT_KINDS:
        return {
            "status": "error",
            "message": "kind must be objection, buying_signal, interest or rejected",
        }
    category = str(a.get("category") or "other").lower()
    allowed = vocab.OBJECTION_CATEGORIES if kind == "objection" else vocab.SIGNAL_CATEGORIES
    if category not in allowed:
        category = "other"
    prop = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if kind == "rejected":
        if prop is None:
            return {
                "status": "needs",
                "message": "Say which property they turned down "
                "(the property_id from earlier results).",
            }
        await crm.link_property(ctx.db, lead, prop.id, "rejected", str(a.get("detail") or "")[:500])
        category = "other"
    await crm.event(
        ctx.db,
        lead,
        kind,
        str(a.get("detail") or "")[:500],
        actor=ctx.actor,
        category=category,
        property_id=prop.id if prop else None,
        call_id=ctx.call.id,
    )
    if prop and kind == "interest":
        await crm.link_property(ctx.db, lead, prop.id, "favourite")
    if kind == "buying_signal" and category == "visit_interest":
        crm.prefs(lead).site_visit_interest = True
        await crm.advance(ctx.db, lead, "site_visit_interested", actor=ctx.actor)
    score = await crm.rescore(ctx.db, lead)
    out: dict[str, Any] = {
        "status": "ok",
        "recorded": f"{kind}: {category}",
        "temperature": score["temperature"],
    }
    if kind == "objection":
        out["approach"] = OBJECTION_PLAYBOOK.get(category, OBJECTION_PLAYBOOK["other"])
    return out


OBJECTION_PLAYBOOK = {
    "price": "Acknowledge it. Ask which budget feels right, then use recommend_properties with "
    "that budget as maximum. Mention value only with facts from the tools.",
    "location": "Ask what matters about location (commute, schools, family). Offer properties "
    "in other areas with search_properties.",
    "size": "Ask the minimum size they need; search again with area_min or more bedrooms.",
    "amenities": "Ask which amenities matter most; search with them.",
    "family": "Respect it. Offer details or a shortlist they can share, and a visit with family.",
    "not_ready": "No pressure. Offer a callback or a follow-up at a time they choose.",
    "exploring": "Keep it light: share one or two good options and offer a follow-up.",
    "trust": "Share only facts from the tools (developer, status, possession). Suggest seeing "
    "the site in person; never make guarantees.",
    "information": "Use get_property_details or get_faq_answer; if missing, the team confirms.",
    "payment_plan": "Payment plans are not in the data: create a follow-up so the team sends "
    "the options.",
    "comparison": "Use compare_properties and explain which one suits which priority.",
    "visit": "Offer a callback or details instead; a visit can come later.",
    "investment_returns": "Never promise returns. Rental yield figures are estimates from the "
    "data, not guarantees. Offer a call with the team.",
    "other": "Acknowledge, clarify, answer with facts, offer an alternative and a next step.",
}


@tool(
    "qualify_buyer",
    "Score this caller HOT, WARM or COLD with the reasons, using fixed rules. Also tells you "
    "the most useful thing still unknown, to ask next.",
    {},
)
async def qualify_buyer(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    score = await crm.rescore(ctx.db, lead)
    weakest = sorted(score["factors"], key=lambda f: f["points"] - f["max"])[0]
    return {
        "status": "ok",
        "temperature": score["temperature"],
        "score": score["score"],
        "reasons": [f"{f['factor']}: {f['reason']}" for f in score["factors"]],
        "ask_next_about": weakest["factor"].lower(),
    }


@tool(
    "get_visit_slots",
    "Available site-visit times for a property (next two weeks). Offer two or three times "
    "and use the slot_id of the one the caller picks.",
    {"property_id": PID, "preferred_day": S | {"description": "e.g. Saturday, weekend, morning"}},
    ["property_id"],
)
async def get_visit_slots(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    await ctx.lead()
    p = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if p is None or p.project_id is None:
        return {
            "status": "unavailable",
            "message": "I couldn't identify that property.",
            "instruction": "Call again with the property_id from the recommendation "
            "(e.g. EST-IN-KOL-0012). If it still fails, offer a callback to arrange the visit.",
        }
    if p.availability in ("sold_out", "on_hold"):
        return {
            "status": "unavailable",
            "message": "This property is not available now.",
            "instruction": "Offer similar properties instead.",
        }
    proj = p.project
    slots = await visits.open_slots(ctx.db, proj, day_hint=a.get("preferred_day"))
    return {
        "status": "ok",
        "property": p.name,
        "slots": [{"slot_id": str(s.id), "time": visits.label(s.starts_at, p.city)} for s in slots],
        "note": "Times are local to the property. Visits are confirmed by the team.",
    }


@tool(
    "book_site_visit",
    "Book a site visit request for the slot the caller chose. Needs their name and a phone "
    "number. The team confirms it; say it is requested, not confirmed.",
    {"property_id": PID, "slot_id": S, "name": S, "phone": S, "notes": S},
    ["property_id", "slot_id"],
)
async def book_site_visit(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    from app.memory import service as memory

    lead = await ctx.lead()
    if a.get("name"):
        lead.full_name = str(a["name"]).strip()[:120]
    if a.get("phone"):
        lead, _ = await memory.assign_phone(ctx.db, lead, a["phone"], lead.full_name, call=ctx.call)
    missing = [x for x, v in (("name", lead.full_name), ("phone", lead.phone)) if not v]
    if missing:
        return {
            "status": "needs",
            "missing": missing,
            "message": f"Ask for their {' and '.join(missing)} first, then book again.",
        }
    p = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if p is None:
        return {"status": "unavailable", "message": "Unknown property."}
    try:
        slot_id = uuid.UUID(str(a.get("slot_id")))
        visit = await visits.book(
            ctx.db,
            lead,
            p,
            slot_id,
            actor=ctx.actor,
            notes=a.get("notes"),
            data_source=ctx.call.data_source,
        )
    except (ValueError, visits.VisitError) as exc:
        msg = str(exc) if isinstance(exc, visits.VisitError) else "That slot id is not valid"
        return {
            "status": "unavailable",
            "message": msg,
            "instruction": "Call get_visit_slots again and offer other times.",
        }
    await crm.rescore(ctx.db, lead)
    agent = await ctx.db.get(TeamMember, visit.assigned_to) if visit.assigned_to else None
    await notify(
        ctx.db,
        "visit_requested",
        f"Visit requested: {p.name}",
        f"{lead.full_name or 'A buyer'} asked to visit on "
        f"{visits.label(visit.scheduled_at, p.city)}. Confirm it in the dashboard.",
        lead=lead,
    )
    return {
        "status": "ok",
        "visit": "requested",
        "property": p.name,
        "time": visits.label(visit.scheduled_at, p.city),
        "agent": agent.full_name if agent else "a member of the sales team",
        "say": "The visit is requested; the team will confirm it shortly.",
    }


@tool(
    "change_site_visit",
    "Reschedule, cancel or read back this caller's own site visit.",
    {"action": S | {"enum": ["details", "reschedule", "cancel"]}, "property_id": PID, "slot_id": S},
    ["action"],
)
async def change_site_visit(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    q = (
        select(SiteVisit)
        .where(
            SiteVisit.lead_id == lead.id,
            SiteVisit.status.in_(["requested", "confirmed", "rescheduled"]),
        )
        .order_by(SiteVisit.scheduled_at)
    )
    prop = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if prop:
        q = q.where(SiteVisit.property_id == prop.id)
    visit = await ctx.db.scalar(q.limit(1))
    if visit is None:
        return {"status": "none", "message": "This caller has no upcoming visit."}
    p = visit.property
    city = p.city if p else None
    if a.get("action") == "details":
        return {
            "status": "ok",
            "property": p.name if p else None,
            "property_id": p.property_code if p else None,
            "time": visits.label(visit.scheduled_at, city),
            "state": visit.status,
        }
    if a.get("action") == "cancel":
        await visits.set_status(ctx.db, visit, "cancelled", actor=ctx.actor)
        await notify(
            ctx.db,
            "visit_cancelled",
            f"Visit cancelled: {p.name if p else 'property'}",
            f"{lead.full_name or 'The buyer'} cancelled on the call.",
            lead=lead,
        )
        return {"status": "ok", "cancelled": True, "property": p.name if p else None}
    if not a.get("slot_id"):
        return {"status": "needs", "message": "Get new times with get_visit_slots first."}
    try:
        await visits.reschedule(ctx.db, visit, p, uuid.UUID(str(a["slot_id"])), actor=ctx.actor)
    except (ValueError, visits.VisitError):
        return {
            "status": "unavailable",
            "message": "That time is not available.",
            "instruction": "The visit is unchanged. Offer other times from get_visit_slots.",
        }
    await notify(
        ctx.db,
        "visit_rescheduled",
        f"Visit moved: {p.name}",
        f"New requested time {visits.label(visit.scheduled_at, city)}; confirm it.",
        lead=lead,
    )
    return {
        "status": "ok",
        "property": p.name,
        "time": visits.label(visit.scheduled_at, city),
        "say": "The new time is requested; the team will confirm.",
    }


@tool(
    "request_callback",
    "Arrange for a salesperson to call the caller back at a time they prefer. Needs a phone "
    "number (ask for it on web calls).",
    {"preferred_time": S, "phone": S, "name": S, "reason": S},
    ["preferred_time"],
)
async def request_callback(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    from app.memory import service as memory

    lead = await ctx.lead()
    if a.get("name"):
        lead.full_name = str(a["name"]).strip()[:120]
    if a.get("phone"):
        lead, _ = await memory.assign_phone(ctx.db, lead, a["phone"], lead.full_name, call=ctx.call)
    if not lead.phone:
        return {
            "status": "needs",
            "missing": ["phone"],
            "message": "Ask which number the team should call.",
        }
    await crm.assign(ctx.db, lead)
    await crm.add_follow_up(
        ctx.db,
        lead,
        "callback",
        preferred_time=str(a.get("preferred_time") or "")[:120],
        note=a.get("reason"),
        due_at=datetime.now(UTC) + timedelta(hours=4),
        created_by=ctx.actor,
    )
    await crm.advance(ctx.db, lead, "follow_up", actor=ctx.actor)
    lead.next_action = f"Call back: {a.get('preferred_time')}"
    return {
        "status": "ok",
        "callback": "requested",
        "when": a.get("preferred_time"),
        "say": "A member of the team will call back; never promise an exact minute.",
    }


@tool(
    "create_follow_up",
    "Create a follow-up task when the caller wants details or a shortlist sent, or to be "
    "contacted later. Nothing is sent automatically: the team sends it.",
    {
        "kind": S | {"enum": ["follow_up", "send_details", "send_shortlist"]},
        "note": S,
        "property_ids": SL,
        "when": S,
    },
    ["kind"],
)
async def create_follow_up(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    kind = (
        a.get("kind")
        if a.get("kind") in ("follow_up", "send_details", "send_shortlist")
        else "follow_up"
    )
    names = []
    for ref in a.get("property_ids") or []:
        p = await _property(ctx.db, ref, ctx.call.lead_id)
        if p:
            names.append(p.name)
            await crm.link_property(ctx.db, lead, p.id, "favourite")
    await crm.assign(ctx.db, lead)
    note = "; ".join(x for x in [a.get("note"), ", ".join(names)] if x) or None
    await crm.add_follow_up(
        ctx.db,
        lead,
        kind,
        note=note,
        preferred_time=a.get("when"),
        due_at=datetime.now(UTC) + timedelta(days=1),
        created_by=ctx.actor,
    )
    await crm.advance(ctx.db, lead, "follow_up", actor=ctx.actor)
    contact = "phone" if lead.phone else ("email" if lead.email else None)
    return {
        "status": "ok",
        "task": kind,
        "properties": names,
        "say": "The team will send it"
        + (f" by {contact}." if contact else "; ask how they would like to receive it."),
        "not_sent_yet": True,
    }


HANDOFF_REASONS = [
    "asked_for_person",
    "negotiation",
    "legal",
    "complaint",
    "sensitive",
    "unverified_information",
    "staff_only",
    "technical",
    "other",
]


@tool(
    "transfer_to_human",
    "Hand the buyer to a person when it is genuinely needed: they ask for a person, a complex "
    "negotiation, legal or contractual questions, a serious complaint, a sensitive situation, "
    "information that must be verified before they decide, or a staff-only request. Records "
    "the reason and the call context for the team. Says whether a live transfer is possible; "
    "otherwise books a callback.",
    {"reason": S, "category": S | {"enum": HANDOFF_REASONS}, "property_id": PID},
    ["reason"],
)
async def transfer_to_human(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    from app.memory import service as memory
    from app.models import TransferEvent

    lead = await ctx.lead()
    s = get_settings()
    reason = str(a.get("reason") or "")[:500]
    prop = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if prop is None:  # the property most recently discussed on this lead
        recent = await ctx.db.scalar(
            select(LeadProperty)
            .where(LeadProperty.lead_id == lead.id)
            .order_by(LeadProperty.created_at.desc())
            .limit(1)
        )
        prop = recent.property if recent else None
    objections = list(
        await ctx.db.scalars(
            select(LeadEvent.detail)
            .where(LeadEvent.lead_id == lead.id, LeadEvent.kind == "objection")
            .order_by(LeadEvent.created_at.desc())
            .limit(3)
        )
    )
    unresolved = list(
        await ctx.db.scalars(
            select(LeadEvent.detail)
            .where(LeadEvent.lead_id == lead.id, LeadEvent.kind == "unanswered")
            .order_by(LeadEvent.created_at.desc())
            .limit(3)
        )
    )
    context = {
        "buyer": lead.full_name or "name not given",
        "identity": lead.identity_method or "this call only",
        "profile": crm.profile_text(lead),
        "requirements": memory.spoken(await memory.active(ctx.db, lead.id)),
        "property": prop.name if prop else None,
        "property_code": prop.property_code if prop else None,
        "objections": objections,
        "unresolved_questions": unresolved,
        "reason": reason,
        "category": a.get("category") or "other",
    }
    summary = (
        f"{context['buyer']} — {reason}."
        + (f" Discussing {prop.name}." if prop else "")
        + (f" Concerns: {'; '.join(objections[:2])}." if objections else "")
    )[:600]
    await crm.event(
        ctx.db,
        lead,
        "handoff",
        f"Asked for a person: {reason}",
        actor=ctx.actor,
        call_id=ctx.call.id,
    )
    await crm.assign(ctx.db, lead)
    live = bool(s.human_transfer_number) and not s.demo_mode and ctx.call.channel == "phone"
    event = TransferEvent(
        call_id=ctx.call.id,
        lead_id=lead.id,
        reason=reason,
        category=a.get("category") or "other",
        status="requested" if live else "callback",
        destination="sales team (live transfer)" if live else "callback",
        context=context,
    )
    ctx.db.add(event)
    if live:
        await notify(
            ctx.db, "handoff", f"Live transfer requested: {context['buyer']}", summary, lead=lead
        )
        await ctx.db.flush()
        return {
            "status": "ok",
            "transfer_allowed": True,
            "handoff_summary": summary,
            "instruction": "Tell them you are connecting them to the sales team, then use "
            "transferCall. Don't say they are connected until it happens. If the transfer "
            "fails, apologise and say a team member will call back.",
        }
    task = await crm.add_follow_up(
        ctx.db,
        lead,
        "callback",
        note=f"Wants a person: {reason}",
        due_at=datetime.now(UTC) + timedelta(hours=2),
        created_by=ctx.actor,
    )
    await ctx.db.flush()
    event.follow_up_id = task.id
    await notify(ctx.db, "handoff", f"Callback needed: {context['buyer']}", summary, lead=lead)
    return {
        "status": "ok",
        "transfer_allowed": False,
        "callback": "requested",
        "instruction": "Explain a member of the sales team will call them back soon (no exact "
        "time promised)." + (" Ask for the best number." if not lead.phone else ""),
    }


@tool(
    "get_faq_answer",
    "Approved answers to common questions (booking process, documents, home loans, visit "
    "rules, the company). Not for prices, offers or availability.",
    {"question": S},
    ["question"],
)
async def get_faq_answer(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    q = str(a.get("question") or "").lower()
    row = await ctx.db.get(Setting, "faqs")
    faqs = row.value if row and isinstance(row.value, list) else []
    words = {w for w in re.findall(r"[a-z]{3,}", q)} - {
        "the",
        "and",
        "what",
        "how",
        "can",
        "you",
        "does",
        "are",
        "for",
        "with",
    }
    best, best_hits = None, 0
    for f in faqs:
        hits = len(
            words
            & set(
                re.findall(r"[a-z]{3,}", (f["q"] + " " + " ".join(f.get("keywords", []))).lower())
            )
        )
        if hits > best_hits:
            best, best_hits = f, hits
    if best is None:
        return {"status": "unavailable", "instruction": CONFIRM}
    return {"status": "ok", "answer": best["a"]}


# Vapi's own tools (no handler here): hang up, and a live transfer when a number is configured.
NATIVE_END_CALL = {"type": "endCall"}


def currencies() -> list[str]:
    return sorted(USD_RATES)


# ----------------------- sales intelligence (backend-controlled decision scenarios)
from app.sales import intelligence as sales_intelligence  # noqa: E402


@tool(
    "sales_intelligence",
    "Resolve a buyer's objection or sales situation against ESTARA's interconnected scenario "
    "library (550 contextual scenarios). Use for objections, hesitation, negotiation, buyer "
    "questions, interruptions, changing requirements and next-step strategy. Pass the current "
    "tree state so an interrupted path can be paused and resumed. This returns strategy, not "
    "property facts; retrieve facts through the appropriate property tool.",
    {
        "utterance": S,
        "category": S
        | {
            "enum": [
                "price_value",
                "trust_verification",
                "location_connectivity",
                "property_features",
                "availability_possession",
                "family_lifestyle",
                "investment",
                "financing_process",
                "comparison_decision",
                "readiness_followup",
                "conversation_recovery",
            ]
        },
        "buyer_context": S
        | {
            "enum": [
                "first_time_buyer",
                "family_home",
                "young_professional",
                "investor",
                "relocating_buyer",
            ]
        },
        "active_tree": S,
        "active_node": S,
        "paused_stack": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"tree": S, "node": S, "context": {"type": "object"}},
                "required": ["tree", "node"],
            },
        },
        "context": {"type": "object"},
        "tree_complete": B,
    },
    ["utterance"],
)
async def sales_intelligence_tool(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    utterance = str(a.get("utterance") or "")[:1000]
    if a.get("tree_complete"):
        state = sales_intelligence.resume_state(a.get("paused_stack"))
        result = {
            "status": "resumed" if state["resumed"] else "complete",
            "state": state,
            "instruction": "Resume the previous tree at its saved node if one exists.",
        }
    else:
        match = sales_intelligence.resolve(utterance, a.get("category"), a.get("buyer_context"))
        if match.get("status") == "ok":
            state = sales_intelligence.transition_state(
                a.get("active_tree"),
                a.get("active_node"),
                a.get("paused_stack"),
                match["category"],
                match["archetype"],
                a.get("context") or {},
            )
            result = match | {
                "state": state,
                "instruction": "Apply the strategy, use factual backend tools as needed, then resume the paused tree when this interruption is resolved. Never fabricate facts.",  # noqa: E501
            }
        else:
            result = match | {
                "instruction": "Ask one natural clarifying question; do not force a sales response."
            }
    await crm.event(
        ctx.db,
        lead,
        "sales_intelligence",
        json.dumps(result, ensure_ascii=False)[:1800],
        actor=ctx.actor,
        category="decision_tree",
    )
    return result


@tool(
    "property_location_intelligence",
    "Retrieve a property's location profile: coordinates and their verification/source status, "
    "locality, stored connectivity and landmarks. Demo GPS pins are synthetic approximate city "
    "anchors, not real addresses or verified navigation. Use for location questions; never "
    "invent road distances or travel times.",
    {"property_id": PID},
    ["property_id"],
)
async def property_location_intelligence(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    p = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if p is None:
        return {"status": "unavailable", "message": "Property not found in inventory."}
    await crm.link_property(ctx.db, lead, p.id, "location_checked")
    coords = None
    if p.latitude is not None and p.longitude is not None:
        coords = {"latitude": float(p.latitude), "longitude": float(p.longitude)}
    demo = p.data_source == "demo"
    return {
        "status": "ok",
        "property": p.name,
        "address": p.address,
        "locality": p.locality,
        "city": p.city,
        "coordinates": coords,
        "coordinate_source": p.location_source or "not recorded",
        "coordinates_verified": bool(p.location_verified),
        "demo_warning": "This demo's GPS pin is synthetic and approximate; it is not a real property location."  # noqa: E501
        if demo
        else None,
        "connectivity": p.connectivity or [],
        "nearby_landmarks": p.landmarks or [],
        "travel_time_available": False,
        "instruction": "Explain the stored locality/connectivity facts. Do not convert distances to travel times or call synthetic coordinates precise.",  # noqa: E501
    }


@tool(
    "property_deep_analysis",
    "Analyse one inventory property against the current buyer profile. Returns evidence-based "
    "fit, strengths, limitations, missing facts and a recommendation. Never certify a property "
    "or promise investment performance.",
    {"property_id": PID},
    ["property_id"],
)
async def property_deep_analysis(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    p = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    if p is None:
        return {"status": "unavailable", "message": "Property not found in inventory."}
    buyer = crm.prefs(lead)
    score_parts: list[dict[str, Any]] = []
    max_score = 0
    score = 0
    if buyer.budget_amount and buyer.budget_currency:
        max_score += 30
        price = p.price_amount
        budget = buyer.budget_amount
        if p.currency != buyer.budget_currency:
            price = to_usd(p.price_amount, p.currency)
            budget = to_usd(buyer.budget_amount, buyer.budget_currency)
        if budget is not None:
            ok = (
                price <= budget
                if buyer.budget_type in ("fixed", "maximum")
                else price <= budget * (1 + (buyer.stretch_pct or 10) / 100)
            )
            pts = 30 if ok else 0
            score += pts
            score_parts.append(
                {
                    "factor": "budget",
                    "score": pts,
                    "max": 30,
                    "reason": "within stated limit" if ok else "above stated budget",
                }
            )
        else:
            score_parts.append(
                {
                    "factor": "budget",
                    "score": None,
                    "max": 30,
                    "reason": "currency comparison unavailable",
                }
            )
    if buyer.bedrooms_min is not None:
        max_score += 25
        match = p.bedrooms is not None and p.bedrooms >= buyer.bedrooms_min
        pts = 25 if match else 0
        score += pts
        score_parts.append(
            {
                "factor": "bedrooms",
                "score": pts,
                "max": 25,
                "reason": "meets bedroom requirement"
                if match
                else "does not meet recorded bedroom requirement",
            }
        )
    if buyer.cities or buyer.localities:
        max_score += 25
        loc = (p.city or "").lower() in [x.lower() for x in buyer.cities] or (
            p.locality or ""
        ).lower() in [x.lower() for x in buyer.localities]
        pts = 25 if loc else 0
        score += pts
        score_parts.append(
            {
                "factor": "location",
                "score": pts,
                "max": 25,
                "reason": "matches saved location preference"
                if loc
                else "outside exact saved location preference",
            }
        )
    if buyer.amenities:
        max_score += 20
        available = {x.lower() for x in (p.amenities or [])}
        matched = [x for x in buyer.amenities if x.lower() in available]
        pts = round(20 * len(matched) / max(1, len(buyer.amenities)))
        score += pts
        score_parts.append(
            {
                "factor": "amenities",
                "score": pts,
                "max": 20,
                "reason": f"{len(matched)} of {len(buyer.amenities)} saved amenity preferences matched",  # noqa: E501
            }
        )
    total = round(score / max_score * 100) if max_score else None
    missing = []
    if not p.address:
        missing.append("full address")
    if p.latitude is None or p.longitude is None:
        missing.append("GPS coordinates")
    if not p.carpet_area:
        missing.append("carpet area")
    if not p.built_up_area:
        missing.append("built-up area")
    if not p.possession_date and p.construction_status != "ready":
        missing.append("verified possession date")
    if not p.location_verified:
        missing.append("independently verified location")
    strengths = list(p.advantages or [])[:4]
    limitations = list(p.disadvantages or [])[:4]
    return {
        "status": "ok",
        "property": p.name,
        "buyer_fit_score": total,
        "score_note": "An explainable demo fit score based only on available buyer preferences; not a property quality rating.",  # noqa: E501
        "score_factors": score_parts,
        "strengths": strengths,
        "limitations": limitations,
        "amenities": (p.amenities or [])[:8],
        "connectivity": (p.connectivity or [])[:6],
        "availability": p.availability,
        "construction_status": p.construction_status,
        "price": {
            "amount": float(p.price_amount),
            "currency": p.currency,
            "period": p.price_period,
        },
        "missing_or_unverified": missing,
        "buyer_fit_summary": "Strongest when it matches the buyer's recorded priorities; discuss score trade-offs openly."  # noqa: E501
        if total is not None
        else "More buyer requirements are needed for a personalised fit assessment.",
        "recommendation": "Present with the documented strengths and limitations; verify missing facts with staff before the buyer relies on them.",  # noqa: E501
    }


# More tools (identity, requirements, verified knowledge, visit interest). Imported last so
# they register after the ones above; the registry reads them all from DEFINITIONS.
from app.vapi import tools_extra  # noqa: E402, F401
