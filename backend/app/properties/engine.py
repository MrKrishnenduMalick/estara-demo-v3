"""Property search, recommendation and comparison. Pure backend rules: every result comes from
the database, every label has a reason a salesperson can read."""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.models import Property
from app.money import USD_RATES, approx_usd_text, short_price, spoken_price, to_usd

SQM = Decimal("10.7639")
LIVE = ("available", "limited")


@dataclass
class Criteria:
    q: str | None = None
    countries: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    localities: list[str] = field(default_factory=list)
    property_types: list[str] = field(default_factory=list)
    category: str | None = None
    listing_type: str | None = None
    bedrooms_min: int | None = None
    bedrooms_max: int | None = None
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    currency: str | None = None
    area_min: Decimal | None = None
    area_unit: str = "sqft"
    amenities: list[str] = field(default_factory=list)
    construction_status: str | None = None
    availability: list[str] = field(default_factory=list)
    furnishing: str | None = None
    purpose: str | None = None
    possession_by: date | None = None
    data_source: str | None = None
    exclude_ids: list[uuid.UUID] = field(default_factory=list)
    sort: str = "relevance"


def _ilike_any(col: Any, values: list[str]) -> Any:
    return or_(*[col.ilike(f"%{v.strip()}%") for v in values if v.strip()])


def apply_filters(stmt: Select, c: Criteria) -> Select:
    if c.q:
        like = f"%{c.q.strip()}%"
        stmt = stmt.where(
            or_(
                Property.name.ilike(like),
                Property.city.ilike(like),
                Property.locality.ilike(like),
                Property.property_code.ilike(like),
                Property.description.ilike(like),
            )
        )
    if c.countries:
        stmt = stmt.where(_ilike_any(Property.country, c.countries))
    if c.cities:
        stmt = stmt.where(_ilike_any(Property.city, c.cities))
    if c.localities:
        stmt = stmt.where(_ilike_any(Property.locality, c.localities))
    if c.property_types:
        stmt = stmt.where(Property.property_type.in_(c.property_types))
    if c.category:
        stmt = stmt.where(Property.category == c.category)
    if c.listing_type:
        stmt = stmt.where(Property.listing_type == c.listing_type)
    if c.bedrooms_min is not None:
        stmt = stmt.where(Property.bedrooms >= c.bedrooms_min)
    if c.bedrooms_max is not None:
        stmt = stmt.where(Property.bedrooms <= c.bedrooms_max)
    if c.price_max is not None or c.price_min is not None:
        cur = (c.currency or "USD").upper()
        if c.price_max is not None:
            stmt = stmt.where(
                or_(
                    and_(Property.currency == cur, Property.price_amount <= c.price_max),
                    and_(Property.currency != cur, Property.price_usd <= to_usd(c.price_max, cur)),
                )
            )
        if c.price_min is not None:
            stmt = stmt.where(
                or_(
                    and_(Property.currency == cur, Property.price_amount >= c.price_min),
                    and_(Property.currency != cur, Property.price_usd >= to_usd(c.price_min, cur)),
                )
            )
    if c.area_min is not None:
        sq = c.area_min if c.area_unit == "sqft" else c.area_min * SQM
        sm = c.area_min if c.area_unit == "sqm" else c.area_min / SQM
        stmt = stmt.where(
            or_(
                and_(Property.area_unit == "sqft", Property.area >= sq),
                and_(Property.area_unit == "sqm", Property.area >= sm),
            )
        )
    for a in c.amenities:
        stmt = stmt.where(
            func.lower(func.cast(Property.amenities, type_=_text_type())).contains(a.lower())
        )
    if c.construction_status:
        stmt = stmt.where(Property.construction_status == c.construction_status)
    if c.availability:
        stmt = stmt.where(Property.availability.in_(c.availability))
    if c.furnishing:
        stmt = stmt.where(Property.furnishing == c.furnishing)
    if c.purpose in ("investment", "rental_income"):
        stmt = stmt.where(
            or_(
                Property.tags.contains(["investment"]),
                Property.category.in_(["commercial", "investment"]),
            )
        )
    elif c.purpose == "family_home":
        stmt = stmt.where(or_(Property.tags.contains(["family"]), Property.bedrooms >= 3))
    if c.possession_by:
        stmt = stmt.where(
            or_(Property.possession_date.is_(None), Property.possession_date <= c.possession_by)
        )
    if c.data_source:
        stmt = stmt.where(Property.data_source == c.data_source)
    if c.exclude_ids:
        stmt = stmt.where(Property.id.not_in(c.exclude_ids))
    return stmt


def _text_type() -> Any:
    from sqlalchemy import Text

    return Text()


SORTS = {
    "price_asc": [Property.price_usd.asc()],
    "price_desc": [Property.price_usd.desc()],
    "newest": [Property.created_at.desc()],
    "area_desc": [Property.area.desc()],
    "relevance": [Property.availability.asc(), Property.price_usd.asc()],
}


async def search(
    db: AsyncSession, c: Criteria, *, page: int = 1, page_size: int = 24
) -> tuple[list[Property], int]:
    base = apply_filters(select(Property), c)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = await db.scalars(
        base.order_by(*SORTS.get(c.sort, SORTS["relevance"]), Property.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows.unique()), total


# ---------------------------------------------------------------- facts and serialisation


def transit_km(p: Property) -> float | None:
    for line in p.connectivity or []:
        if "station" in line.lower():
            m = re.search(r"([\d.]+)\s*km", line)
            if m:
                return float(m.group(1))
    return None


def area_sqft(p: Property) -> Decimal | None:
    if p.area is None:
        return None
    return p.area if p.area_unit == "sqft" else p.area * SQM


def price_per_area(p: Property) -> Decimal | None:
    if not p.area or p.price_period != "total":
        return None
    return (p.price_amount / p.area).quantize(Decimal("1"))


_median_cache: tuple[float, dict[tuple[str, str | None, str], Decimal]] = (0.0, {})


async def locality_medians(db: AsyncSession) -> dict[tuple[str, str | None, str], Decimal]:
    global _median_cache
    if time.monotonic() - _median_cache[0] < 300 and _median_cache[1]:
        return _median_cache[1]
    rows = await db.execute(
        select(
            Property.city,
            Property.locality,
            Property.area_unit,
            func.percentile_cont(0.5).within_group(Property.price_amount / Property.area),
        )
        .where(Property.price_period == "total", Property.area > 0)
        .group_by(Property.city, Property.locality, Property.area_unit)
    )
    data = {(r[0], r[1], r[2]): Decimal(str(round(r[3]))) for r in rows if r[3]}
    _median_cache = (time.monotonic(), data)
    return data


def reset_medians() -> None:
    global _median_cache
    _median_cache = (0.0, {})


def card(p: Property) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "code": p.property_code,
        "name": p.name,
        "project": p.project.name if p.project else None,
        "developer": p.developer.name if p.developer else None,
        "country": p.country,
        "city": p.city,
        "locality": p.locality,
        "latitude": float(p.latitude) if p.latitude is not None else None,
        "longitude": float(p.longitude) if p.longitude is not None else None,
        "location_source": p.location_source,
        "location_verified": bool(p.location_verified),
        "type": p.property_type,
        "type_label": vocab.TYPE_LABELS.get(p.property_type),
        "category": p.category,
        "listing_type": p.listing_type,
        "price": float(p.price_amount),
        "currency": p.currency,
        "price_period": p.price_period,
        "price_text": short_price(p.price_amount, p.currency, p.price_period),
        "price_usd": float(p.price_usd),
        "price_usd_text": approx_usd_text(p.price_usd),
        "bedrooms": p.bedrooms,
        "bathrooms": p.bathrooms,
        "area": float(p.area) if p.area is not None else None,
        "area_unit": p.area_unit,
        "construction_status": p.construction_status,
        "status_label": vocab.CONSTRUCTION.get(p.construction_status),
        "possession_date": p.possession_date.isoformat() if p.possession_date else None,
        "availability": p.availability,
        "availability_label": vocab.AVAILABILITY.get(p.availability),
        "floors": p.total_floors,
        "tags": p.tags,
        "data_source": p.data_source,
        "demo_status": p.demo_status,
    }


def detail(p: Property, median: Decimal | None = None) -> dict[str, Any]:
    ppa = price_per_area(p)
    out = card(p) | {
        "address": p.address,
        "carpet_area": _f(p.carpet_area),
        "built_up_area": _f(p.built_up_area),
        "furnishing": p.furnishing,
        "floor": p.floor,
        "total_floors": p.total_floors,
        "parking": p.parking,
        "amenities": p.amenities,
        "connectivity": p.connectivity,
        "landmarks": p.landmarks,
        "lifestyle": p.lifestyle,
        "investment": p.investment,
        "buyer_profiles": p.buyer_profiles,
        "description": p.description,
        "features": p.features,
        "usps": p.usps,
        "advantages": p.advantages,
        "disadvantages": p.disadvantages,
        "talking_points": p.talking_points,
        "price_per_area": float(ppa) if ppa else None,
        "price_per_area_text": f"{short_price(ppa, p.currency)}/{p.area_unit}" if ppa else None,
        "locality_median_per_area": float(median) if median else None,
    }
    return out


def _f(v: Decimal | None) -> float | None:
    return float(v) if v is not None else None


def say_name(name: str) -> str:
    """'Skylark Gardens A-0508, 2 BHK flat' -> 'Skylark Gardens unit A 508, 2 BHK flat', so a
    voice reads the unit number naturally instead of 'A minus zero five zero eight'."""
    return re.sub(r"\b([A-Z])-0*(\d+)", r"unit \1 \2", name)


def spoken(p: Property) -> dict[str, Any]:
    """Short facts for the voice agent: ready-to-say strings, no raw formatting needed."""
    beds = (
        ("studio" if p.bedrooms == 0 else f"{p.bedrooms} bedrooms")
        if p.bedrooms is not None
        else None
    )
    status = vocab.CONSTRUCTION.get(p.construction_status, "")
    if p.possession_date and p.construction_status != "ready":
        status += f", possession {p.possession_date:%B %Y}"
    return {
        k: v
        for k, v in {
            "property_id": p.property_code,
            "name": say_name(p.name),
            "where": f"{p.locality}, {p.city}" if p.locality else p.city,
            "type": vocab.TYPE_LABELS.get(p.property_type, p.property_type),
            "bedrooms": beds,
            "price": spoken_price(p.price_amount, p.currency, p.price_period),
            "size": f"{int(p.area):,} square {'feet' if p.area_unit == 'sqft' else 'metres'}"
            if p.area
            else None,
            "status": status,
            "availability": vocab.AVAILABILITY.get(p.availability),
            "for": "rent" if p.listing_type == "rent" else "sale",
        }.items()
        if v
    }


# ---------------------------------------------------------------- recommendations

# Words buyers use for the same thing: in India "flat" and "apartment" mean the same home.
SAME_TYPE = {"flat": ["flat", "apartment"], "apartment": ["apartment", "flat"]}


def _types(types: list[str]) -> list[str]:
    out: list[str] = []
    for t in types:
        for x in SAME_TYPE.get(t, [t]):
            if x not in out:
                out.append(x)
    return out



@dataclass
class Buyer:
    cities: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    localities: list[str] = field(default_factory=list)
    property_types: list[str] = field(default_factory=list)
    listing_type: str | None = None
    bedrooms_min: int | None = None
    bedrooms_max: int | None = None
    budget: Decimal | None = None
    currency: str | None = None
    budget_type: str | None = None  # fixed preferred flexible maximum undecided
    stretch_pct: int | None = None
    purpose: str | None = None
    amenities: list[str] = field(default_factory=list)
    area_min: Decimal | None = None
    area_unit: str = "sqft"
    timeline_months: int | None = None
    # From buyer memory (app/memory/service.py): what must not be compromised.
    mandatory: set[str] = field(default_factory=set)  # location bedrooms property_type budget
    proximity: list[tuple[str, float, str]] = field(default_factory=list)  # key, km, priority
    possession_by: date | None = None
    possession_priority: str | None = None
    ready_to_move: str | None = None  # the priority, when the buyer needs ready-to-move

    def cap(self) -> Decimal | None:
        """The highest price allowed. Fixed, maximum and preferred budgets are never exceeded;
        a flexible budget may stretch (default 10%)."""
        if self.budget is None or self.budget_type == "undecided":
            return None
        if self.budget_type == "flexible":
            return self.budget * (1 + Decimal(self.stretch_pct or 10) / 100)
        return self.budget


_DIST = re.compile(r"^\s*(.+?)\s*:\s*(\d+(?:\.\d+)?)\s*km", re.I)


def distance_km(p: Property, words: tuple[str, ...]) -> tuple[float | None, str | None]:
    """The nearest stored distance to a kind of place (hospital, school, metro...), from the
    property's own landmark and connectivity data. (None, None) when the data has none."""
    best: tuple[float | None, str | None] = (None, None)
    for line in [*(p.landmarks or []), *(p.connectivity or [])]:
        m = _DIST.match(str(line))
        if not m or not any(w in m[1].lower() for w in words):
            continue
        km = float(m[2])
        if best[0] is None or km < best[0]:
            best = (km, str(line))
    return best


def _in_location(p: Property, b: Buyer) -> bool:
    if b.localities and p.locality and any(x.lower() in p.locality.lower() for x in b.localities):
        return True
    return bool(b.cities) and any(c.lower() in p.city.lower() for c in b.cities) and not (
        b.localities and "location" in b.mandatory
    )


def compliance(p: Property, b: Buyer) -> dict[str, Any]:
    """Check one property against the buyer's requirements. A mandatory requirement that fails
    or cannot be verified from the data makes the property non-compliant, whatever its
    score. Softer requirements become preferences met / not met."""
    checks: list[dict[str, Any]] = []
    met: list[str] = []
    not_met: list[str] = []

    def check(requirement: str, ok: bool | None, evidence: str, priority: str) -> None:
        if priority == "mandatory":
            result = "pass" if ok else ("unknown" if ok is None else "fail")
            checks.append({"requirement": requirement, "result": result, "evidence": evidence})
        elif ok:
            met.append(f"{requirement} ({evidence})")
        else:
            not_met.append(f"{requirement} ({evidence})")

    live = p.availability in LIVE
    check("available now", live, vocab.AVAILABILITY.get(p.availability, p.availability),
          "mandatory")
    cap = b.cap()
    if cap is not None and (b.budget_type in ("maximum", "fixed", "preferred")
                            or "budget" in b.mandatory):
        cur = (b.currency or p.currency).upper()
        price = p.price_amount if p.currency == cur else (
            p.price_usd * USD_RATES[cur] if cur in USD_RATES else None)
        check("within budget", None if price is None else price <= cap,
              f"price {short_price(p.price_amount, p.currency)}, limit {short_price(cap, cur)}",
              "mandatory")
    if "location" in b.mandatory and (b.cities or b.localities):
        check("location", _in_location(p, b), f"{p.locality or ''} {p.city}".strip(),
              "mandatory")
    if "bedrooms" in b.mandatory and b.bedrooms_min is not None:
        hi = b.bedrooms_max if b.bedrooms_max is not None else b.bedrooms_min
        ok = None if p.bedrooms is None else b.bedrooms_min <= p.bedrooms <= hi
        check("bedrooms", ok, f"{p.bedrooms} bedrooms" if p.bedrooms is not None else
              "bedrooms not recorded", "mandatory")
    if "property_type" in b.mandatory and b.property_types:
        check("property type", p.property_type in _types(b.property_types),
              vocab.TYPE_LABELS.get(p.property_type, p.property_type), "mandatory")
    for key, km, priority in b.proximity:
        words = vocab.PROXIMITY_KEYS.get(key, (key,))
        dist, line = distance_km(p, words)
        label = f"within {km:g} km of a {words[0]}"
        if dist is None:
            check(label, None, f"no {words[0]} distance in the verified listing data", priority)
        else:
            check(label, dist <= km, line or f"{dist} km", priority)
    if b.possession_by and b.possession_priority:
        if p.construction_status == "ready":
            ok, ev = True, "ready to move"
        elif p.possession_date:
            ok, ev = p.possession_date <= b.possession_by, f"possession {p.possession_date:%B %Y}"
        else:
            ok, ev = None, "possession date not recorded"
        check(f"possession by {b.possession_by:%B %Y}", ok, ev, b.possession_priority)
    if b.ready_to_move:
        check("ready to move in", p.construction_status == "ready",
              vocab.CONSTRUCTION.get(p.construction_status, p.construction_status),
              b.ready_to_move)
    for a in b.amenities:
        have = " ".join(p.amenities).lower()
        if a.lower() in have:
            met.append(f"has {a}")
        else:
            not_met.append(f"{a} not listed")
    return {
        "compliant": all(c["result"] == "pass" for c in checks),
        "checks": checks,
        "preferences_met": met,
        "preferences_not_met": not_met,
    }


def _soft_points(c: dict[str, Any]) -> int:
    return 6 * len([m for m in c["preferences_met"] if "within" in m or "possession" in m
                    or "ready" in m]) - 4 * len(
        [m for m in c["preferences_not_met"] if "within" in m or "possession" in m])


LABELS = {
    "best_overall": "Best overall match",
    "best_within_budget": "Best within budget",
    "best_value": "Best value",
    "best_for_family": "Best for a family",
    "best_investment": "Best for investment",
    "best_location": "Best location",
    "premium_alternative": "Premium alternative",
    "stretch_option": "Slight stretch",
}


def _score(p: Property, b: Buyer, medians: dict) -> tuple[int, list[str], bool]:
    pts, why = 0, []
    cur = (b.currency or p.currency).upper()
    price_local = (
        p.price_amount
        if p.currency == cur
        else (p.price_usd * USD_RATES[cur] if cur in USD_RATES else p.price_amount)
    )
    stretch = False
    if b.budget:
        ratio = float(price_local / b.budget) if b.budget else 1
        if ratio <= 1:
            pts += 25 if ratio >= 0.7 else 18
            why.append("within your budget")
        else:
            stretch = True
            pts += 10
            why.append(f"about {round((ratio - 1) * 100)}% above your budget")
    if b.localities and p.locality and any(x.lower() in p.locality.lower() for x in b.localities):
        pts += 20
        why.append(f"in {p.locality}, as you asked")
    elif b.cities and any(c.lower() in p.city.lower() for c in b.cities):
        pts += 10
        why.append(f"in {p.city}")
    if b.property_types and p.property_type in _types(b.property_types):
        pts += 15
        kind = vocab.TYPE_LABELS.get(p.property_type, "").lower()
        why.append(f"{'an' if kind[:1] in 'aeiou' else 'a'} {kind}")
    if b.bedrooms_min is not None and p.bedrooms is not None:
        if p.bedrooms >= b.bedrooms_min and (
            b.bedrooms_max is None or p.bedrooms <= b.bedrooms_max
        ):
            pts += 15
            why.append(f"{p.bedrooms} bedrooms")
        elif abs(p.bedrooms - b.bedrooms_min) == 1:
            pts += 6
    if b.amenities:
        have = " ".join(p.amenities).lower()
        hits = [a for a in b.amenities if a.lower() in have]
        pts += min(10, 4 * len(hits))
        if hits:
            why.append("has " + ", ".join(hits))
    yld = (p.investment or {}).get("estimated_gross_rental_yield_pct")
    if b.purpose in ("investment", "rental_income") and yld:
        pts += min(10, int(yld * 1.5))
        why.append(f"estimated gross rental yield {yld}% in the listing data")
    if b.purpose == "family_home" and ((p.bedrooms or 0) >= 3 or "family" in p.tags):
        pts += 8
        why.append("suits a family")
    if b.timeline_months is not None and b.timeline_months <= 12:
        if p.construction_status == "ready":
            pts += 15
            why.append("ready to move in, which fits your timeline")
        elif p.possession_date:
            months = (p.possession_date.year - date.today().year) * 12 + (
                p.possession_date.month - date.today().month
            )
            if months > b.timeline_months + 6:
                pts -= 12
    med = medians.get((p.city, p.locality, p.area_unit))
    ppa = price_per_area(p)
    if med and ppa and ppa < med * Decimal("0.95"):
        pts += 8
        why.append("priced below the locality's typical rate per area")
    if p.availability == "limited":
        pts += 1
    return pts, why, stretch


async def recommend(
    db: AsyncSession,
    b: Buyer,
    *,
    limit: int = 3,
    exclude: list[uuid.UUID] | None = None,
    data_source: str | None = None,
) -> dict[str, Any]:
    cap = b.cap()
    strict_beds = "bedrooms" in b.mandatory
    base = Criteria(
        countries=b.countries,
        cities=b.cities,
        localities=b.localities,
        property_types=_types(b.property_types),
        listing_type=b.listing_type or "sale",
        bedrooms_min=b.bedrooms_min if strict_beds or not b.bedrooms_min else b.bedrooms_min - 1,
        bedrooms_max=b.bedrooms_max if strict_beds or not b.bedrooms_max else b.bedrooms_max + 1,
        price_max=cap,
        currency=b.currency,
        area_min=b.area_min,
        area_unit=b.area_unit,
        availability=list(LIVE),
        exclude_ids=exclude or [],
        data_source=data_source,
    )
    # A buyer who named no property type but wants bedrooms or a home sees homes first.
    if not b.property_types and (
        b.bedrooms_min is not None or b.purpose in (None, "self_use", "family_home", "second_home")
    ):
        base.category = "residential"
    relaxed: list[str] = []
    candidates: list[Property] = []
    excluded: list[dict[str, Any]] = []
    checked: dict[uuid.UUID, dict[str, Any]] = {}
    steps = [
        ("", {}, None),
        ("locality", {"localities": []}, "location"),
        ("bedrooms", {"bedrooms_min": None, "bedrooms_max": None}, "bedrooms"),
        ("property type", {"property_types": [], "category": None}, "property_type"),
    ]
    for name, change, guard in steps:
        if guard and guard in b.mandatory:
            continue  # a must-have is never widened
        for k, v in change.items():
            setattr(base, k, v)
        if name:
            relaxed.append(name)
        rows = await db.scalars(
            apply_filters(select(Property), base).order_by(Property.price_usd.desc()).limit(200)
        )
        found = list(rows.unique())
        compliant = []
        for p in found:
            c = checked.setdefault(p.id, compliance(p, b))
            if c["compliant"]:
                compliant.append(p)
            elif len(excluded) < 3 and p.id not in {e["_id"] for e in excluded}:
                excluded.append({
                    "_id": p.id,
                    "name": say_name(p.name),
                    "failed": [f"{x['requirement']}: {x['evidence']}" for x in c["checks"]
                               if x["result"] != "pass"],
                })
        candidates = compliant
        if candidates:
            break
    for e in excluded:
        e.pop("_id", None)
    if not candidates:
        must = bool(b.mandatory or any(x[2] == "mandatory" for x in b.proximity)
                    or b.possession_priority == "mandatory" or b.ready_to_move == "mandatory")
        return {
            "results": [],
            "relaxed": relaxed,
            "excluded": excluded,
            "cap_text": short_price(cap, b.currency or "USD") if cap else None,
            "message": (
                "No available property meets all of the buyer's must-have requirements."
                if must and excluded
                else "No available property matches these needs"
                + (" within the budget" if cap else "")
                + "."
            ),
        }
    medians = await locality_medians(db)
    scored = []
    for p in candidates:
        pts, why, stretch = _score(p, b, medians)
        pts += _soft_points(checked[p.id])
        scored.append((pts, p, why, stretch))
    scored.sort(key=lambda t: (-t[0], float(t[1].price_usd)))
    if b.bedrooms_min is not None:  # exact bedroom matches first, when there are any
        exact = [
            s
            for s in scored
            if s[1].bedrooms is not None
            and b.bedrooms_min <= s[1].bedrooms <= (b.bedrooms_max or b.bedrooms_min)
        ]
        scored = exact or scored
    within = [s for s in scored if not s[3]]
    picks: list[tuple[str, tuple]] = []
    used: set[uuid.UUID] = set()

    def take(label: str, pool: list[tuple]) -> None:
        for s in pool:
            if s[1].id not in used:
                used.add(s[1].id)
                picks.append((label, s))
                return

    take("best_within_budget" if b.budget and within else "best_overall", within or scored)
    if b.purpose in ("investment", "rental_income"):
        take(
            "best_investment",
            sorted(
                within or scored,
                key=lambda s: (
                    -float((s[1].investment or {}).get("estimated_gross_rental_yield_pct") or 0)
                ),
            ),
        )
    if b.purpose == "family_home" or (b.bedrooms_min or 0) >= 3:
        take(
            "best_for_family",
            sorted(
                within or scored,
                key=lambda s: (-(s[1].bedrooms or 0), -float(area_sqft(s[1]) or 0)),
            ),
        )

    def value_key(s: tuple) -> float:
        med = medians.get((s[1].city, s[1].locality, s[1].area_unit))
        ppa = price_per_area(s[1])
        return float(ppa / med) if med and ppa else 9.0

    take("best_value", sorted(within or scored, key=value_key))
    stretched = [s for s in scored if s[3]]
    if stretched:
        take("stretch_option", stretched)
    take("best_location", sorted(within or scored, key=lambda s: transit_km(s[1]) or 99))
    if cap is None:
        take("premium_alternative", sorted(scored, key=lambda s: -float(s[1].price_usd)))
    picks = picks[:limit]

    results = []
    chosen = [s[1] for _, s in picks]
    for label, (pts, p, why, _stretch) in picks:
        others = [o for o in chosen if o.id != p.id]
        c = checked[p.id]
        above = bool(b.budget and _stretch)
        results.append(
            spoken(p)
            | {
                "id": str(p.id),
                "label": LABELS[label],
                "score": pts,
                "mandatory_compliance": {
                    "compliant": c["compliant"],
                    # Compact for voice: "requirement: result (evidence)"; availability is
                    # always checked and only shown if it failed.
                    "checks": [
                        f"{x['requirement']}: {x['result']} ({x['evidence']})"
                        for x in c["checks"]
                        if x["requirement"] != "available now" or x["result"] != "pass"
                    ],
                },
                **({"preferences_met": c["preferences_met"][:3]} if c["preferences_met"] else {}),
                **(
                    {"preferences_not_met": c["preferences_not_met"][:3]}
                    if c["preferences_not_met"]
                    else {}
                ),
                **(
                    {
                        "above_stated_budget": True,
                        "ceiling_unconfirmed": not b.stretch_pct,
                    }
                    if above
                    else {}
                ),
                "why_it_fits": why[:4] or ["closest available match"],
                "limitation": (
                    p.disadvantages[0] if p.disadvantages else "none listed in the data"
                ),
                "compared_to_others": _differences(p, others),
                "talking_point": p.talking_points[0] if p.talking_points else None,
            }
        )
    if b.bedrooms_min is not None and "bedrooms" not in relaxed:
        hi = b.bedrooms_max if b.bedrooms_max is not None else 99
        if not any(
            s[1].bedrooms is not None and b.bedrooms_min <= s[1].bedrooms <= hi for _, s in picks
        ):
            relaxed.append("bedrooms")
    return {
        "results": results,
        "relaxed": relaxed,
        "excluded": excluded,
        "cap_text": short_price(cap, b.currency or "USD") if cap else None,
        "budget_rule": {
            "maximum": "never above the budget",
            "fixed": "never above the budget",
            "preferred": "within the budget first",
            "flexible": f"up to {b.stretch_pct}% above the budget (the buyer's ceiling)"
            if b.stretch_pct
            else "the buyer's ceiling is not confirmed: ask before discussing anything above "
            "the stated budget",
            "undecided": "no budget limit yet",
        }.get(b.budget_type or ""),
    }


def _differences(p: Property, others: list[Property]) -> list[str]:
    out = []
    for o in others:
        diff = []
        if o.price_usd:
            r = float(p.price_usd / o.price_usd) - 1
            if abs(r) >= 0.05:
                diff.append(f"{abs(round(r * 100))}% {'cheaper' if r < 0 else 'more expensive'}")
        a, oa = area_sqft(p), area_sqft(o)
        if a and oa and abs(a - oa) / oa >= Decimal("0.08"):
            diff.append("larger" if a > oa else "smaller")
        t, ot = transit_km(p), transit_km(o)
        if t is not None and ot is not None and abs(t - ot) >= 0.8:
            diff.append("closer to transit" if t < ot else "farther from transit")
        if p.construction_status != o.construction_status:
            diff.append("ready sooner" if p.construction_status == "ready" else "ready later")
        if diff:
            out.append(f"Than {o.name}: " + ", ".join(diff))
    return out[:2]


# ---------------------------------------------------------------- comparison


def compare(
    props: list[Property],
    budget: Decimal | None = None,
    currency: str | None = None,
    medians: dict | None = None,
) -> dict[str, Any]:
    medians = medians or {}
    rows = []
    for p in props:
        med = medians.get((p.city, p.locality, p.area_unit))
        ppa = price_per_area(p)
        yld = (p.investment or {}).get("estimated_gross_rental_yield_pct")
        fit = None
        if budget:
            cur = (currency or p.currency).upper()
            local = p.price_amount if p.currency == cur else p.price_usd * USD_RATES.get(cur, 1)
            fit = (
                "within budget"
                if local <= budget
                else f"{round((float(local / budget) - 1) * 100)}% above budget"
            )
        rows.append(
            spoken(p)
            | {
                "id": str(p.id),
                "price_display": short_price(p.price_amount, p.currency, p.price_period),
                "price_usd": float(p.price_usd),
                "area_sqft": float(area_sqft(p) or 0),
                "price_per_area": f"{short_price(ppa, p.currency)} per {p.area_unit}"
                if ppa
                else None,
                "vs_locality": (
                    f"{round((float(ppa / med) - 1) * 100):+d}% vs typical in {p.locality}"
                    if med and ppa
                    else None
                ),
                "bathrooms": p.bathrooms,
                "amenities_count": len(p.amenities),
                "transit_km": transit_km(p),
                "rental_yield_pct": yld,
                "budget_fit": fit,
                "advantages": p.advantages[:3],
                "disadvantages": p.disadvantages[:3],
                "developer": p.developer.name if p.developer else None,
            }
        )
    winners: dict[str, str] = {}

    def best(key: str, fn: Any, reverse: bool = False) -> None:
        vals = [(fn(p), p) for p in props if fn(p) is not None]
        if len(vals) >= 2:
            vals.sort(key=lambda t: t[0], reverse=reverse)
            if vals[0][0] != vals[1][0]:
                winners[key] = vals[0][1].name

    best("lower price", lambda p: float(p.price_usd))
    best("more space", lambda p: float(area_sqft(p) or 0) or None, reverse=True)
    best(
        "better price per area",
        lambda p: (
            float(price_per_area(p) / medians[(p.city, p.locality, p.area_unit)])
            if price_per_area(p) and (p.city, p.locality, p.area_unit) in medians
            else None
        ),
    )
    best("closer to transit", transit_km)
    best("more amenities", lambda p: len(p.amenities), reverse=True)
    best(
        "ready sooner",
        lambda p: (
            0
            if p.construction_status == "ready"
            else (p.possession_date.toordinal() if p.possession_date else None)
        ),
    )
    best(
        "higher estimated rental yield",
        lambda p: (p.investment or {}).get("estimated_gross_rental_yield_pct"),
        reverse=True,
    )
    by_name: dict[str, list[str]] = {}
    for k, name in winners.items():
        by_name.setdefault(name, []).append(k)
    lines = [f"{name} wins on {', '.join(ks)}" for name, ks in by_name.items()]
    return {
        "properties": rows,
        "winners": winners,
        "summary": "; ".join(lines) + "."
        if lines
        else "They are very close on the facts in the data.",
    }
