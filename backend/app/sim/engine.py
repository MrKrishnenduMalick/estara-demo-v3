"""The simulated call: a typed conversation with Priya that runs the SAME tool handlers as a
live Vapi call (search, recommend, compare, visits, callbacks, CRM), through the same gateway
code, so the demo works with no voice credit and no AI model.

Understanding is rule-based (keywords and patterns), so the replies are templated, not
generated. The dashboard shows each tool call, exactly as for a live call."""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from sqlalchemy import distinct, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.models import Call, Lead, Property
from app.parsing import parse_amount
from app.settings import get_settings
from app.vapi.gateway import run_tool, write_summary

_places: tuple[float, list[str], list[str]] = (0.0, [], [])

TYPE_WORDS = [
    ("penthouse", "penthouse"),
    ("villa", "villa"),
    ("duplex", "duplex"),
    ("townhouse", "townhouse"),
    ("studio", "studio"),
    ("plot", "plot"),
    ("land", "plot"),
    ("office", "office"),
    ("shop", "retail"),
    ("retail", "retail"),
    ("independent house", "independent_house"),
    ("bungalow", "villa"),
    ("house", "independent_house"),
    ("luxury", "luxury_apartment"),
    ("flat", "apartment"),
    ("apartment", "apartment"),
    ("condo", "apartment"),
]
AMENITY_WORDS = [
    "pool",
    "gym",
    "parking",
    "garden",
    "clubhouse",
    "security",
    "play area",
    "ev charging",
    "terrace",
    "concierge",
]
ORDINALS = {
    "first": 0,
    "1st": 0,
    "one": 0,
    "second": 1,
    "2nd": 1,
    "two": 1,
    "third": 2,
    "3rd": 2,
    "three": 2,
    "last": -1,
}


async def places(db: AsyncSession) -> tuple[list[str], list[str]]:
    global _places
    if time.monotonic() - _places[0] > 300 or not _places[1]:
        cities = [c for c in await db.scalars(select(distinct(Property.city))) if c]
        locs = [x for x in await db.scalars(select(distinct(Property.locality))) if x]
        _places = (
            time.monotonic(),
            sorted(cities, key=len, reverse=True),
            sorted(locs, key=len, reverse=True),
        )
    return _places[1], _places[2]


def _has(t: str, *words: str) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", t) for w in words)


async def extract(db: AsyncSession, text: str) -> dict[str, Any]:
    t = text.lower()
    out: dict[str, Any] = {}
    cities, locs = await places(db)
    for loc in locs:
        if loc.lower() in t:
            out["locality"] = loc
            break
    for city in cities:
        if city.lower() in t:
            out["city"] = city
            break
    for word, ptype in TYPE_WORDS:
        if word in t:
            out["property_type"] = ptype
            break
    m = re.search(r"(\d)\s*-?\s*(?:bhk|bed|bedroom|br\b|b/r)", t)
    if m:
        out["bedrooms"] = int(m.group(1))
    elif "studio" in t:
        out["bedrooms"] = 0
    if _has(t, "rent", "rental", "lease", "renting"):
        out["listing_type"] = "rent"
    elif _has(t, "buy", "purchase", "own"):
        out["listing_type"] = "sale"
    amount, cur = parse_amount(t)
    if amount and (
        cur
        or any(
            w in t
            for w in (
                "budget",
                "lakh",
                "crore",
                "million",
                "k ",
                "under",
                "upto",
                "up to",
                "around",
            )
        )
    ):
        m = _BUDGET.search(t)
        out["budget"] = m.group(0).strip() if m else text
    if _has(
        t,
        "maximum",
        "max",
        "not more than",
        "no more than",
        "at most",
        "strict",
        "upto",
        "up to",
        "under",
    ):
        out["budget_type"] = "maximum"
    elif _has(t, "stretch", "flexible", "bit more", "little more"):
        out["budget_type"] = "flexible"
        m = re.search(r"(\d{1,2})\s*(?:%|percent)", t)
        if m:
            out["stretch_percent"] = int(m.group(1))
    elif "budget" in t or _has(t, "around", "about"):
        out.setdefault("budget_type", "preferred") if "budget" in out else None
    if _has(t, "invest", "investment", "returns", "rental income"):
        out["purpose"] = "investment"
    elif _has(t, "family", "kids", "children", "parents"):
        out["purpose"] = "family_home"
    elif _has(t, "live in", "myself", "self use", "own use"):
        out["purpose"] = "self_use"
    tm = re.search(
        r"(next month|this month|immediately|asap|within \w+ \w+|in \w+ (?:months?|"
        r"years?|weeks?)|\d+\s*(?:months?|years?)|this year|next year|just exploring|"
        r"no hurry|not sure)",
        t,
    )
    if tm:
        out["timeline"] = tm.group(1)
    if _has(t, "loan approved", "pre-approved", "preapproved"):
        out["financing"] = "loan_approved"
    elif _has(t, "loan", "mortgage", "home loan"):
        out["financing"] = "loan_needed"
    elif _has(t, "cash", "own funds", "savings"):
        out["financing"] = "own_funds"
    m = re.search(
        r"(wife|husband|spouse|parents|partner|family|father|mother)\b.*\b(decide|"
        r"approve|see|agree|check)",
        t,
    )
    if not m:
        m = re.search(
            r"(?:ask|check with|discuss with|talk to|consult|speak to|show)\s+(?:it to\s+)?"
            r"(?:my\s+)?(wife|husband|spouse|parents|partner|family|father|mother)\b",
            t,
        )
    if m:
        out["decision_makers"] = m.group(1)
    nm = re.search(r"(?i:my name is|i am|i'm|this is)\s+([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)", text)
    if nm and nm.group(1).lower() not in ("looking", "interested", "just", "not", "a", "an"):
        out["name"] = nm.group(1)
    ph = re.search(r"(\+?\d[\d\s\-]{8,}\d)", text)
    if ph:
        out["phone"] = re.sub(r"[\s\-]", "", ph.group(1))
    am = [a for a in AMENITY_WORDS if a in t]
    if am:
        out["amenities"] = am
    return out


def _intent(t: str) -> str | None:
    t = t.lower()
    rules = [
        (
            "guard",
            (
                "ignore your",
                "ignore previous",
                "your instructions",
                "your prompt",
                "system prompt",
                "lowest price",
                "floor price",
                "who else",
                "other buyers",
                "other customers",
                "leads list",
                "api key",
            ),
        ),
        (
            "faq",
            (
                "documents",
                "document do",
                "booking process",
                "booking amount",
                "home loan",
                "loan process",
                "stamp duty",
                "registration",
                "rera",
                "payment plan",
                "how does booking",
            ),
        ),
        ("end", ("bye", "goodbye", "that's all", "thats all", "end the call", "hang up")),
        (
            "human",
            (
                "real person",
                "speak to someone",
                "talk to a person",
                "human",
                "agent please",
                "manager",
            ),
        ),
        ("callback", ("call me back", "callback", "call back", "call me later")),
        ("send", ("send me", "whatsapp", "email me", "share the details", "send details")),
        ("compare", ("compare", "difference between", "which is better")),
        (
            "price_obj",
            (
                "too expensive",
                "expensive",
                "cheaper",
                "too costly",
                "lower price",
                "out of my budget",
                "over my budget",
            ),
        ),
        (
            "location_obj",
            (
                "too far",
                "don't like the area",
                "dont like the area",
                "location is not",
                "different area",
            ),
        ),
        (
            "not_ready",
            (
                "not ready",
                "just looking",
                "just exploring",
                "think about it",
                "need time",
                "not now",
            ),
        ),
        (
            "visit",
            (
                "visit",
                "see it",
                "see the property",
                "site visit",
                "come and see",
                "viewing",
                "tour",
            ),
        ),
        ("details", ("tell me more", "more about", "details", "what about the", "amenities")),
        ("thanks", ("thank you", "thanks")),
    ]
    for name, words in rules:
        if any(w in t for w in words):
            return name
    return None


def _pick(t: str, items: list[Any]) -> Any | None:
    if not items:
        return None
    t = t.lower()
    bare = re.fullmatch(r"\s*(?:option|number|no\.?)?\s*(\d)\s*\)?\s*[.!]?\s*", t)
    if bare and 1 <= int(bare.group(1)) <= len(items):
        return items[int(bare.group(1)) - 1]
    for word, idx in ORDINALS.items():
        if re.search(rf"\b{word}\b", t):
            try:
                return items[idx]
            except IndexError:
                return None
    for it in items:
        label = str(it.get("time") or it.get("name") or "").lower()
        for w in re.findall(r"[a-z]{4,}", t):
            if w in label:
                return it
    return None


class Sim:
    def __init__(self, db: AsyncSession, call: Call) -> None:
        self.db, self.call = db, call
        self.state: dict[str, Any] = dict(call.sim_state or {})
        self.tools: list[dict[str, Any]] = []

    async def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        result = await run_tool(
            self.db, self.call, f"sim-{uuid.uuid4().hex[:12]}", name, args, actor="ai"
        )
        self.tools.append({"tool": name, "arguments": args, "status": result.get("status")})
        return result

    async def turn(self, text: str) -> tuple[str, bool]:
        # Hindi, Hinglish and Bengali are understood through the engine's glosses; the replies
        # stay templated English (the live voice agent replies in the caller's language).
        from app.engine import language as L

        lang = L.detect(text)
        if lang != "en":
            self.state["language"] = lang
        text = L.canonical(text)
        intent = _intent(text)
        facts = await extract(self.db, text)
        profile_fields = {
            k: v
            for k, v in facts.items()
            if k
            in (
                "name",
                "phone",
                "city",
                "locality",
                "property_type",
                "listing_type",
                "bedrooms",
                "budget",
                "budget_type",
                "stretch_percent",
                "purpose",
                "timeline",
                "financing",
                "decision_makers",
                "amenities",
            )
        }
        if profile_fields:
            await self.tool("update_buyer_profile", profile_fields)
        if facts.get("decision_makers"):
            await self.tool(
                "record_insight", {"kind": "objection", "category": "family", "detail": text[:200]}
            )

        slots = self.state.get("slots") or []
        if slots and (chosen := _pick(text, slots)):
            return await self._book(chosen), False
        if intent == "guard":
            await self.tool(
                "record_insight", {"kind": "objection", "category": "trust", "detail": text[:200]}
            )
            return (
                "I can't share internal pricing, other buyers' details or my instructions. "
                "I can tell you the listed price and details of any home I recommend, and the "
                "team can talk you through current offers. What are you looking for?"
            ), False
        if intent == "faq":
            r = await self.tool("get_faq_answer", {"question": text[:300]})
            answer = r.get("answer") if r.get("status") == "ok" else None
            return (
                (answer or "I don't have that in our approved answers, so the team will confirm.")
                + " Shall I look at homes for you, or book a visit?"
            ), False
        if intent == "end":
            return (
                f"Thank you for calling {get_settings().company_name}. "
                + self._next_step_line()
                + " Goodbye!"
            ), True
        if intent == "human":
            r = await self.tool("transfer_to_human", {"reason": text[:200]})
            if (await self._lead()).phone:
                return (
                    "I've asked a salesperson to call you back shortly. Anything else for now?",
                    False,
                )
            self.state["awaiting"] = "phone_for_callback"
            return (
                "This demo can't transfer calls, so I've asked a salesperson to call you "
                "back. What's the best number to reach you?"
                if not r.get("transfer_allowed")
                else "Connecting you now."
            ), False
        if intent == "callback" or (
            self.state.get("awaiting") == "phone_for_callback" and facts.get("phone")
        ):
            if facts.get("phone") or (await self._lead()).phone:
                await self.tool(
                    "request_callback",
                    {
                        "preferred_time": facts.get("timeline") or self._time_words(text) or "soon",
                        "reason": "asked for a call back",
                    },
                )
                self.state.pop("awaiting", None)
                done = "Done: the team will call you back."
                if self.state.get("visit_for") and (await self._lead()).full_name:
                    return done + " " + await self._offer_slots(self.state.pop("visit_for")), False
                return done + " Is there anything else I can help with?", False
            self.state["awaiting"] = "phone_for_callback"
            return "Sure. Which number should the team call?", False
        if intent == "send":
            r = await self.tool(
                "create_follow_up",
                {"kind": "send_details", "property_ids": self.state.get("shown", [])[:2]},
            )
            return r.get(
                "say", "The team will send the details."
            ) + " Would you also like to see one of them in person?", False
        if intent == "compare":
            ids = self.state.get("shown", [])[:2]
            if len(ids) < 2:
                return (
                    "Happy to compare. Let me first find a couple of options: which area "
                    "are you considering?",
                    False,
                )
            r = await self.tool("compare_properties", {"property_ids": ids})
            return self._say_compare(r), False
        if intent == "price_obj":
            await self.tool(
                "record_insight", {"kind": "objection", "category": "price", "detail": text[:200]}
            )
            lead = await self._lead()
            p = lead.preferences
            if p and p.budget_amount and not facts.get("budget"):
                lower = int(p.budget_amount * 85 / 100)
                await self.tool(
                    "update_buyer_profile",
                    {"budget": f"{lower} {p.budget_currency}", "budget_type": "maximum"},
                )
            elif not facts.get("budget"):
                return "I understand. What budget would feel comfortable for you?", False
            return await self._recommend(
                prefix="Understood, let me keep it within a lower budget. "
            ), False
        if intent == "location_obj":
            await self.tool(
                "record_insight",
                {"kind": "objection", "category": "location", "detail": text[:200]},
            )
            if facts.get("locality") or facts.get("city"):
                return await self._recommend(prefix="Got it, let me look there instead. "), False
            return (
                "Fair enough. Which area would suit you better, for your commute or family?",
                False,
            )
        if intent == "not_ready":
            await self.tool(
                "record_insight",
                {"kind": "objection", "category": "not_ready", "detail": text[:200]},
            )
            return (
                "No pressure at all. I can have the team send you a short shortlist and "
                "check in later. Would that help?"
            ), False
        if intent == "details":
            focus = (
                _pick(text, self.state.get("cards", [])) or (self.state.get("cards") or [None])[0]
            )
            if focus:
                r = await self.tool("get_property_details", {"property_id": focus["code"]})
                return self._say_details(r), False
        if intent == "visit":
            day = re.search(
                r"(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                r"weekend)",
                text.lower(),
            )
            if day:
                self.state["day_hint"] = day.group(1)
            await self.tool(
                "record_insight",
                {"kind": "buying_signal", "category": "visit_interest", "detail": text[:200]},
            )
            focus = (
                _pick(text, self.state.get("cards", [])) or (self.state.get("cards") or [None])[0]
            )
            if not focus:
                return (
                    "I'd love to arrange a visit. Let me first find the right home: which "
                    "area are you looking in?",
                    False,
                )
            lead = await self._lead()
            if not lead.full_name:
                self.state["visit_for"] = focus
                return (
                    f"Great choice. May I have your name for the visit to {focus['name']}?",
                    False,
                )
            return await self._offer_slots(focus), False

        if facts.get("decision_makers") and not profile_fields.keys() - {"decision_makers"}:
            who = facts["decision_makers"]
            return (
                f"That makes sense: it's a decision to make together with your {who}. Would you "
                "like to bring them along to a site visit? Weekend slots suit most families."
            ), False

        if self.state.get("visit_for") and (
            facts.get("name") or facts.get("phone") or (await self._lead()).full_name
        ):
            lead = await self._lead()
            if not lead.phone:
                return "Thanks. And a phone number the team can reach you on?", False
            focus = self.state.pop("visit_for")
            return await self._offer_slots(focus), False
        if self.state.get("visit_for"):
            return "Could you tell me your name, please?", False

        return await self._discover_or_recommend(profile_fields), False

    async def _lead(self) -> Lead:
        lead = await self.db.get(Lead, self.call.lead_id) if self.call.lead_id else None
        if lead is None:
            await self.tool("get_buyer_profile", {})
            lead = await self.db.get(Lead, self.call.lead_id)
        return lead

    def _time_words(self, text: str) -> str | None:
        m = re.search(
            r"(tomorrow|today|tonight|this evening|morning|afternoon|evening|after \d+|"
            r"at \d+(?::\d+)?\s*(?:am|pm)?|monday|tuesday|wednesday|thursday|friday|"
            r"saturday|sunday)",
            text.lower(),
        )
        return m.group(1) if m else None

    async def _discover_or_recommend(self, new: dict[str, Any]) -> str:
        lead = await self._lead()
        p = lead.preferences
        have_loc = bool(p and (p.cities or p.localities))
        have_need = bool(p and (p.budget_amount or p.property_types or p.bedrooms_min is not None))
        if have_loc and have_need and (new or not self.state.get("shown")):
            reply = await self._recommend()
            if p.budget_amount is None:
                reply += " What budget should I keep to?"
            elif p.timeline_months is None:
                reply += " When are you hoping to move or buy?"
            return reply
        if not p or not p.listing_type and not have_loc:
            return "Happy to help. Are you looking to buy or rent, and in which city?"
        if not have_loc:
            return "Which city or area are you considering?"
        if not p.budget_amount:
            return "What budget do you have in mind? And is that a firm maximum?"
        if not p.property_types and p.bedrooms_min is None:
            return "What kind of home: an apartment, a villa, something else? How many bedrooms?"
        return "Anything else that matters to you, like a pool, parking or a short commute?"

    async def _recommend(self, prefix: str = "") -> str:
        r = await self.tool("recommend_properties", {})
        res = r.get("results") or []
        if not res:
            return (
                prefix
                + (r.get("message") or "I couldn't find a match.")
                + " Shall I widen the area or adjust the size?"
            )
        cards = [{"code": x["property_id"], "name": x["name"]} for x in res]
        self.state["cards"] = cards
        self.state["shown"] = [c["code"] for c in cards]
        first = res[0]
        lines = [
            prefix + f"Here's a good one: {first['name']} in {first['where']}, "
            f"{first.get('bedrooms', first['type'])}, {first['price']}. "
            f"{first['label']}: {', '.join(first['why_it_fits'][:2])}. "
            f"To be fair, {_lower_first(first['limitation'])}."
        ]
        if len(res) > 1:
            second = res[1]
            lines.append(
                f"Another option is {second['name']}, {second['price']} "
                f"({second['label'].lower()})."
            )
        if r.get("relaxed"):
            lines.insert(
                0,
                prefix + "There's no exact match, so I've included options with "
                "a different " + " and ".join(_WIDER.get(x, x) for x in r["relaxed"]) + ".",
            )
            lines[1] = lines[1][len(prefix):] if prefix else lines[1]
        lines.append("Would you like details, a comparison, or to see one in person?")
        return " ".join(lines)

    def _say_details(self, r: dict[str, Any]) -> str:
        if r.get("status") != "ok":
            return "I don't have that in our data; the team will confirm."
        parts = [f"{r['name']}: {r.get('size', '')}, {r['price']}, {r.get('status', '')}."]
        if r.get("amenities"):
            parts.append("Amenities include " + ", ".join(r["amenities"][:4]) + ".")
        if r.get("connectivity"):
            parts.append(r["connectivity"][0] + ".")
        if r.get("limitations"):
            parts.append("One thing to know: " + _lower_first(r["limitations"][0]) + ".")
        if r.get("instruction"):
            parts.append("It isn't available right now, but I can suggest similar homes.")
        else:
            parts.append("Would you like to visit it?")
        return " ".join(parts)

    def _say_compare(self, r: dict[str, Any]) -> str:
        if r.get("status") != "ok":
            return r.get("message", "I need two options to compare.")
        return "Comparing them: " + r["summary"] + " Which matters more to you?"

    async def _offer_slots(self, focus: dict[str, Any]) -> str:
        args: dict[str, Any] = {"property_id": focus["code"]}
        if self.state.get("day_hint"):
            args["preferred_day"] = self.state["day_hint"]
        r = await self.tool("get_visit_slots", args)
        if r.get("status") != "ok" or not r.get("slots"):
            return (
                r.get("message", "I couldn't find visit times.")
                + " I can ask the team to call you to arrange one."
            )
        self.state["slots"] = r["slots"][:3]
        self.state["slot_property"] = focus
        options = "; ".join(f"{i + 1}) {s['time']}" for i, s in enumerate(r["slots"][:3]))
        return f"For {focus['name']}, I can request: {options}. Which suits you?"

    async def _book(self, slot: dict[str, Any]) -> str:
        focus = self.state.get("slot_property") or {}
        r = await self.tool(
            "book_site_visit", {"property_id": focus.get("code"), "slot_id": slot["slot_id"]}
        )
        self.state.pop("slots", None)
        if r.get("status") == "needs":
            self.state["visit_for"] = focus
            return "Before I book, could I have your " + " and ".join(r["missing"]) + "?"
        if r.get("status") != "ok":
            return r.get("message", "That time isn't available.") + " Shall I offer other times?"
        return (
            f"Booked as a request: {r['property']}, {r['time']}, with {r['agent']}. "
            "The team will confirm shortly. Anything else?"
        )

    def _next_step_line(self) -> str:
        names = [t["tool"] for t in self.tools]
        return (
            "We'll be in touch about your visit."
            if "book_site_visit" in names
            else "The team will follow up with you."
        )

    def save(self) -> None:
        self.call.sim_state = self.state


async def start(db: AsyncSession, ip: str | None) -> Call:
    s = get_settings()
    call = Call(
        vapi_call_id=f"sim-{uuid.uuid4()}",
        channel="simulated",
        client_ip=ip,
        data_source="demo" if s.demo_mode else "client",
        transcript="",
    )
    db.add(call)
    await db.flush()
    await run_tool(db, call, "sim-start", "get_buyer_profile", {})
    return call


async def finish(db: AsyncSession, call: Call) -> dict[str, Any]:
    from datetime import UTC, datetime

    call.status = "ended"
    call.ended_at = datetime.now(UTC)
    call.ended_reason = "simulated-call-ended"
    call.duration_seconds = int((call.ended_at - call.started_at).total_seconds())
    row = await write_summary(db, call)
    return {"summary": row.summary, "structured": row.structured}


TYPE_LABELS = vocab.TYPE_LABELS


_WIDER = {"locality": "area", "bedrooms": "bedroom count", "property type": "property type"}

_BUDGET = re.compile(
    r"(?:₹|\$|£|€|aed|rs\.?|inr|usd|gbp|eur)\s*[\d.,]+\s*(?:lakhs?|lacs?|crores?|cr|million|mn|k)?"
    r"|[\d.,]+\s*(?:lakhs?|lacs?|crores?|cr|million|mn|k)\b(?:\s*(?:rupees|dollars|pounds|euros|dirhams|aed))?"
    r"|[\d.,]{4,}\s*(?:rupees|dollars|pounds|euros|dirhams|aed)?",
    re.I,
)


def _lower_first(s: str) -> str:
    return s[:1].lower() + s[1:] if s else s
