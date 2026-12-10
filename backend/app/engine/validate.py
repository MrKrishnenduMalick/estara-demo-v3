# ruff: noqa: E501  (regex patterns and multilingual phrase tables read better unwrapped)
"""Answer validation: the last check before an answer is given as fact.

Deterministic rules (pattern adapted from the Adamas project, rewritten for real estate). An
answer is split into sentences; a sentence is dropped when it makes a claim the evidence does not
support. If nothing is left, the caller's-language fallback is used. Nothing here can make an
answer *true*; it removes claims that are not backed by the records the answer was built from.

Checks
  numbers     every price, amount, year, distance, size or percentage must appear in the evidence
              (prices compared by value: "₹1.53 Cr" = "1.53 crore" = "15300000")
  dates       a month and year ("June 2029") must match a date in the evidence
  property    availability, ready-to-move / under-construction and possession claims about a
              named property must match its record
  offers      discounts, offers, cashback or free extras need evidence that mentions an offer
  pressure    fake urgency or scarcity, and guaranteed returns, are never allowed
  budget      a property price above a strict budget is never presented as a match
  mandatory   "meets your requirements" for a property that fails a must-have is removed
  comparison  "X is cheaper / bigger than Y" is checked against both records
  visits      "confirmed / booked / scheduled" only when the visit really is confirmed
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app import vocab
from app.engine import language as L

MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]
_MONTH_RX = re.compile(r"\b(" + "|".join(m[:3] for m in MONTHS) + r")[a-z]*\.?\s+(20\d\d)\b", re.I)
_ISO = re.compile(r"\b(20\d\d)-(\d{2})-\d{2}\b")
_MONEY = re.compile(
    r"(?:(₹|rs\.?|inr|\$|usd|aed|£|gbp|€|eur)\s*)?(\d[\d,]*(?:\.\d+)?)\s*"
    r"(crores?|cr\b|lakhs?|lacs?|l\b|millions?|mn\b|m\b|thousand|k\b)?",
    re.I,
)
_MULT = {
    "crore": 10_000_000,
    "crores": 10_000_000,
    "cr": 10_000_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "l": 100_000,
    "million": 1_000_000,
    "millions": 1_000_000,
    "mn": 1_000_000,
    "m": 1_000_000,
    "thousand": 1_000,
    "k": 1_000,
}
PRESSURE = re.compile(
    r"\b(only (a )?(few|couple|handful|\d+) (units? )?(left|remaining)|selling (out )?fast|last (few )?units?|"
    r"prices? (will|are going to) (go up|rise|increase)|book (it )?(today|now) (before|or)|won'?t last|"
    r"limited period|hurry|before it'?s gone|guaranteed (returns?|appreciation|profit|rental)|assured returns?|"
    r"will definitely (appreciate|double|grow)|risk[- ]free|100% (safe|sure|guaranteed))\b",
    re.I,
)
OFFER = re.compile(
    r"\b(discount|offer|cashback|cash back|free (parking|modular|car park|gold|registration)|"
    r"waiver|festive|special price|% off|no stamp duty|freebies?)\b",
    re.I,
)
_CONFIRM_VISIT = re.compile(
    r"\b((visit|appointment|viewing|site visit)\b[^.]{0,40}\b(is |has been )?(confirmed|booked|scheduled|fixed|locked in)|"
    r"(i'?ve|i have|we'?ve|we have) (booked|confirmed|scheduled)|you'?re (all )?(booked|confirmed))\b",
    re.I,
)
_MEETS = re.compile(
    r"\b(meets|matches|ticks|fulfils|fulfills|satisfies) (all |every one of |each of )?"
    r"(your|the) (needs|requirements|must[- ]haves|criteria|conditions)\b",
    re.I,
)
_CHEAPER = re.compile(
    r"(.+?)\bis (much |a bit |slightly )?(cheaper|less expensive|more affordable) than\b(.+)", re.I
)
_COSTLIER = re.compile(
    r"(.+?)\bis (much |a bit |slightly )?(more expensive|costlier|pricier) than\b(.+)", re.I
)
_BIGGER = re.compile(
    r"(.+?)\bis (much |a bit |slightly )?(bigger|larger|more spacious) than\b(.+)", re.I
)


@dataclass
class Evidence:
    """What an answer may rely on: verified texts plus the property records it discusses."""

    texts: list[str] = field(default_factory=list)
    properties: dict[str, dict[str, Any]] = field(default_factory=dict)  # lower name -> facts
    cap: Decimal | None = None  # strict budget limit (same currency as the prices)
    cap_currency: str | None = None
    visit_status: str | None = None  # the visit discussed in this answer, if any
    allowed_numbers: set[str] = field(default_factory=set)  # values the buyer said
    _projects: dict[str, str] = field(default_factory=dict)

    def add_property(self, p: Any, compliance: dict[str, Any] | None = None) -> None:
        """Add one Property row (as the evidence for every fact about it)."""
        from app.money import short_price

        facts = {
            "code": p.property_code,
            "name": p.name,
            "price": Decimal(str(p.price_amount)),
            "currency": p.currency,
            "price_text": short_price(p.price_amount, p.currency, p.price_period),
            "availability": p.availability,
            "construction": p.construction_status,
            "possession": p.possession_date,
            "area": Decimal(str(p.area)) if p.area is not None else None,
            "compliant": None if compliance is None else bool(compliance.get("compliant")),
        }
        from app.engine.context import project_name
        from app.properties.engine import say_name

        spoken = say_name(p.name)
        for key in {
            p.name.lower(),
            spoken.lower(),
            re.split(r",| unit | tower ", p.name, maxsplit=1)[0].strip().lower(),
            re.split(r",", spoken, maxsplit=1)[0].strip().lower(),
        }:
            if key:
                self.properties[key] = facts
        # The project name alone ("Serene Enclave") identifies a property only if no other
        # property of the same project is in the evidence.
        proj = project_name(p.name)
        if proj:
            other = self._projects.get(proj)
            if other is None:
                self._projects[proj] = p.property_code
                self.properties[proj] = facts
            elif other != p.property_code:
                self.properties.pop(proj, None)
        self.texts.append(spoken)
        self.texts.append(
            " ".join(
                str(x)
                for x in (
                    p.name,
                    facts["price_text"],
                    p.price_amount,
                    p.bedrooms,
                    p.bathrooms,
                    p.area,
                    p.area_unit,
                    p.carpet_area,
                    p.parking,
                    p.floor,
                    p.total_floors,
                    p.possession_date.isoformat() if p.possession_date else "",
                    p.possession_date.strftime("%B %Y") if p.possession_date else "",
                    " ".join(p.amenities or []),
                    " ".join(p.connectivity or []),
                    " ".join(p.landmarks or []),
                    " ".join(p.advantages or []),
                    " ".join(p.disadvantages or []),
                    " ".join(p.usps or []),
                    " ".join(str(v) for v in (p.investment or {}).values()),
                    vocab.AVAILABILITY.get(p.availability, p.availability),
                    vocab.CONSTRUCTION.get(p.construction_status, p.construction_status),
                )
                if x not in (None, "")
            )
        )


@dataclass
class Validation:
    ok: bool
    problems: list[str] = field(default_factory=list)
    text: str = ""

    def __bool__(self) -> bool:
        return self.ok


# ---------------------------------------------------------------- numbers


def _num(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except ArithmeticError:
        return None


def claims(text: str) -> tuple[set[Decimal], set[Decimal], set[tuple[int, int]]]:
    """(money values, plain numbers, (year, month) dates) stated in a text."""
    money: set[Decimal] = set()
    plain: set[Decimal] = set()
    dates: set[tuple[int, int]] = set()
    t = text.replace(" ", " ")
    for m in _MONTH_RX.finditer(t):
        mon = [x[:3] for x in MONTHS].index(m.group(1).lower()[:3]) + 1
        dates.add((int(m.group(2)), mon))
    for m in _ISO.finditer(t):
        dates.add((int(m.group(1)), int(m.group(2))))
    t = _ISO.sub(" ", t)
    for m in _MONEY.finditer(t):
        value = _num(m.group(2))
        if value is None:
            continue
        unit = (m.group(3) or "").lower().rstrip(".")
        if unit in _MULT:
            money.add(value * _MULT[unit])
        elif m.group(1):
            money.add(value)
        else:
            plain.add(value)
    return money, plain, dates


def _close(a: Decimal, pool: set[Decimal]) -> bool:
    return any(abs(a - b) <= max(Decimal("0.006") * abs(b), Decimal("0.5")) for b in pool)


def _trivial(n: Decimal) -> bool:
    return n == n.to_integral_value() and 0 <= n <= 10  # counts: "3 bedrooms", "2 options"


# ---------------------------------------------------------------- sentence checks


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?।])\s+(?=[A-Z0-9\"'₹(ঀ-৿ऀ-ॿ])", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _named(sentence: str, ev: Evidence) -> list[dict[str, Any]]:
    s = sentence.lower()
    found: dict[str, dict[str, Any]] = {}
    for name, facts in ev.properties.items():
        if len(name) >= 4 and name in s:
            found[facts["code"]] = facts
    return list(found.values())


def check_sentence(
    sentence: str,
    ev: Evidence,
    ev_money: set[Decimal],
    ev_plain: set[Decimal],
    ev_dates: set[tuple[int, int]],
    ev_text: str,
) -> list[str]:
    problems: list[str] = []
    money, plain, dates = claims(sentence)
    allowed = {_num(x) for x in ev.allowed_numbers} - {None}
    for v in money:  # prices: allow rounding ("₹1.53 Cr" for 15,300,000)
        if not (_close(v, ev_money) or v in ev_plain or v in allowed):
            problems.append(f"unsupported amount {v}")
    for v in plain:
        # Years, distances, sizes and counts must match exactly (no rounding tolerance:
        # 2026 is not "close to" 2029).
        if _trivial(v) or v in allowed or v in ev_plain or v in ev_money:
            continue
        problems.append(f"unsupported number {v}")
    for d in dates:
        if d not in ev_dates and (d[0], 0) not in ev_dates:
            problems.append(f"unsupported date {d[1]}/{d[0]}")
    if PRESSURE.search(sentence):
        problems.append("pressure or guarantee language")
    negated = re.search(
        r"\b(don'?t have|do not have|no confirmed|not confirmed|can'?t confirm|not aware of|"
        r"no (current )?(offers?|discounts?)|team (will|can) confirm)\b",
        sentence,
        re.I,
    )
    if OFFER.search(sentence) and not negated and not OFFER.search(ev_text):
        problems.append("offer or discount without evidence")
    low = sentence.lower()
    named = _named(sentence, ev)
    for p in named:
        live = p["availability"] in ("available", "limited", "launching")
        if re.search(r"\b(sold out|no longer available|not available)\b", low) and live:
            problems.append(f"{p['name']}: says unavailable, record says {p['availability']}")
        elif re.search(r"\b(is|it'?s) (still )?available\b", low) and not live:
            problems.append(f"{p['name']}: says available, record says {p['availability']}")
        if (
            re.search(r"\bready to move\b|\bready for possession\b", low)
            and p["construction"] != "ready"
            and not re.search(r"\bnot ready\b", low)
        ):
            problems.append(f"{p['name']}: says ready to move, record says {p['construction']}")
        if re.search(r"\bunder construction\b", low) and p["construction"] == "ready":
            problems.append(f"{p['name']}: says under construction, record says ready")
        if (
            ev.cap is not None
            and p["currency"] == (ev.cap_currency or p["currency"])
            and p["price"] > ev.cap
            and re.search(r"\b(within|fits|in) (your )?budget\b", low)
        ):
            problems.append(f"{p['name']}: above the strict budget but called within budget")
        if _MEETS.search(sentence) and p["compliant"] is False:
            problems.append(f"{p['name']}: fails a must-have but is said to meet requirements")
    if ev.cap is not None and named:
        prices_here = [p for p in named if p["price"] > ev.cap]
        if prices_here and re.search(
            r"\b(recommend|suggest|good (match|fit)|perfect|ideal|great option)\b", low
        ):
            problems.append("recommends a property above the strict budget")
    for rx, better in ((_CHEAPER, "cheaper"), (_COSTLIER, "costlier"), (_BIGGER, "bigger")):
        m = rx.search(sentence)
        if not m:
            continue
        left = _named(m.group(1), ev)
        right = _named(m.group(4), ev)
        if len(left) == 1 and len(right) == 1:
            a, b = left[0], right[0]
            if better == "cheaper" and not a["price"] < b["price"]:
                problems.append(f"comparison: {a['name']} is not cheaper than {b['name']}")
            if better == "costlier" and not a["price"] > b["price"]:
                problems.append(f"comparison: {a['name']} is not costlier than {b['name']}")
            if better == "bigger" and not (a["area"] and b["area"] and a["area"] > b["area"]):
                problems.append(f"comparison: {a['name']} is not bigger than {b['name']}")
    if _CONFIRM_VISIT.search(sentence) and ev.visit_status != "confirmed":
        problems.append(
            "visit called confirmed, but it is "
            + (ev.visit_status or "not booked")
            + (" (say 'requested'; the team confirms)" if ev.visit_status == "requested" else "")
        )
    return problems


def validate(answer: str, ev: Evidence) -> Validation:
    ev_text = " ".join(ev.texts)
    ev_money, ev_plain, ev_dates = claims(ev_text)
    for p in ev.properties.values():
        ev_money.add(p["price"])
        if p["possession"]:
            ev_dates.add((p["possession"].year, p["possession"].month))
        if p["area"]:
            ev_plain.add(p["area"])
    problems: list[str] = []
    kept: list[str] = []
    for s in sentences(answer):
        found = check_sentence(s, ev, ev_money, ev_plain, ev_dates, ev_text)
        if found:
            problems.extend(found)
        else:
            kept.append(s)
    return Validation(not problems, problems, " ".join(kept))


def guard(answer: str, ev: Evidence, lang: str = "en") -> tuple[str, list[str]]:
    """The answer with unsupported sentences removed; the fallback if nothing is left."""
    v = validate(answer, ev)
    if v.ok:
        return answer, []
    return (v.text or L.tr("fallback", lang)), v.problems


def audit_transcript(transcript: str, ev: Evidence) -> list[dict[str, Any]]:
    """After a call: which of the assistant's sentences had no support in the records and tool
    results of that call. Used to flag calls for review; it cannot change what was said."""
    out: list[dict[str, Any]] = []
    for line in (transcript or "").splitlines():
        m = re.match(r"\s*(?:ai|assistant|bot|priya)\s*:\s*(.+)$", line, re.I)
        if not m:
            continue
        v = validate(m.group(1), ev)
        if not v.ok:
            out.append({"said": m.group(1)[:300], "problems": v.problems[:4]})
    return out[:20]
