"""The import format: field names, accepted aliases (column mapping), parsing and validation.

One record in, one normalised dict (Property columns + developer/project names) or a list of
plain-English errors out. JSON records and CSV rows share this code."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app import vocab
from app.money import USD_RATES, to_usd

LIST_SEPARATORS = (" | ", "|", ";")

# canonical field -> accepted source names (lower-cased, spaces/dashes as underscores)
FIELDS: dict[str, list[str]] = {
    "property_id": ["id", "property_code", "listing_id", "code", "ref", "reference"],
    "property_name": ["name", "title", "listing_name", "unit_name"],
    "project_name": ["project", "building", "development"],
    "developer": ["developer_name", "builder", "builder_name"],
    "country": [],
    "city": ["town"],
    "locality": ["area_name", "neighbourhood", "neighborhood", "district", "sector", "location"],
    "address": ["street_address"],
    "latitude": ["lat"],
    "longitude": ["lng", "lon"],
    "location_source": ["gps_source", "coordinate_source"],
    "location_verified": ["gps_verified", "coordinates_verified"],
    "property_type": ["type", "unit_type"],
    "property_category": ["category"],
    "listing_type": ["listing", "for", "transaction_type", "sale_or_rent"],
    "price": ["price_amount", "amount", "asking_price", "list_price", "rent"],
    "currency": ["currency_code", "ccy"],
    "price_period": ["period"],
    "bedrooms": ["beds", "bhk", "bedroom_count"],
    "bathrooms": ["baths", "bathroom_count"],
    "area": ["size", "super_area", "area_value"],
    "area_unit": ["unit", "size_unit"],
    "carpet_area": ["carpet"],
    "built_up_area": ["built_up", "builtup_area"],
    "furnishing": ["furnished"],
    "floor": ["floor_number"],
    "total_floors": ["floors"],
    "parking": ["parking_spaces", "car_parks"],
    "construction_status": ["status", "build_status"],
    "possession_date": ["possession", "handover_date", "completion_date"],
    "availability_status": ["availability", "available"],
    "amenities": ["facilities"],
    "connectivity": [],
    "nearby_landmarks": ["landmarks"],
    "lifestyle": [],
    "investment_estimated_gross_rental_yield_pct": ["rental_yield", "yield_pct", "gross_yield"],
    "investment_estimated_monthly_rent": ["monthly_rent_estimate", "estimated_rent"],
    "buyer_profile": ["buyer_profiles", "ideal_for"],
    "description": ["details", "summary"],
    "main_features": ["features"],
    "unique_selling_points": ["usps", "usp"],
    "advantages": ["pros"],
    "disadvantages": ["cons"],
    "sales_talking_points": ["talking_points"],
    "tags": ["labels"],
    "image_references": ["images", "image_urls", "photos"],
    "demo_status": [],
}
REQUIRED = [
    "property_id",
    "property_name",
    "country",
    "city",
    "property_type",
    "listing_type",
    "price",
    "currency",
    "area",
    "construction_status",
]
LIST_FIELDS = {
    "amenities",
    "connectivity",
    "nearby_landmarks",
    "lifestyle",
    "buyer_profile",
    "main_features",
    "unique_selling_points",
    "advantages",
    "disadvantages",
    "sales_talking_points",
    "tags",
    "image_references",
}
TYPE_ALIASES = {
    "condo": "apartment",
    "condominium": "apartment",
    "house": "independent_house",
    "single_family": "independent_house",
    "bungalow": "villa",
    "land": "plot",
    "shop": "retail",
    "showroom": "retail",
    "commercial_office": "office",
    "serviced_apartment": "investment_unit",
    "row_house": "townhouse",
    "luxury_flat": "luxury_apartment",
}
STATUS_ALIASES = {
    "ready_to_move": "ready",
    "completed": "ready",
    "ready_to_move_in": "ready",
    "off_plan": "under_construction",
    "construction": "under_construction",
    "launch": "new_launch",
    "pre_launch": "new_launch",
}
AVAIL_ALIASES = {
    "sold": "sold_out",
    "hold": "on_hold",
    "few_left": "limited",
    "yes": "available",
    "true": "available",
}


def key(name: str) -> str:
    return re.sub(r"[\s\-/]+", "_", str(name).strip().lower())


def auto_mapping(columns: list[str]) -> dict[str, str]:
    """canonical field -> source column, for the columns we recognise."""
    by_key = {key(c): c for c in columns}
    out = {}
    for field, aliases in FIELDS.items():
        for candidate in [field, *aliases]:
            if candidate in by_key:
                out[field] = by_key[candidate]
                break
    return out


def flatten(record: dict[str, Any]) -> dict[str, Any]:
    """JSON records nest investment; CSV rows flatten it. Bring both to one flat shape."""
    flat = dict(record)
    inv = flat.pop("investment", None)
    if isinstance(inv, dict):
        for k, v in inv.items():
            flat.setdefault(f"investment_{k}", v)
    return flat


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _text(v: Any, limit: int) -> str | None:
    return None if _blank(v) else str(v).strip()[:limit]


def _list(v: Any) -> list[str]:
    if _blank(v):
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if not _blank(x)][:60]
    s = str(v)
    for sep in LIST_SEPARATORS:
        if sep in s:
            return [p.strip() for p in s.split(sep) if p.strip()][:60]
    return [s.strip()]


def _number(
    v: Any, field: str, errs: list[str], *, integer: bool = False, minimum: float | None = None
) -> Any:
    if _blank(v):
        return None
    try:
        d = Decimal(str(v).replace(",", "").strip())
    except InvalidOperation:
        errs.append(f"{field} is not a number ({v!r})")
        return None
    if minimum is not None and d < Decimal(str(minimum)):
        errs.append(f"{field} must be at least {minimum}")
        return None
    if integer:
        if d != d.to_integral_value():
            errs.append(f"{field} must be a whole number")
            return None
        return int(d)
    return d


def normalise(
    raw: dict[str, Any], mapping: dict[str, str] | None = None
) -> tuple[dict[str, Any], list[str]]:
    rec = flatten(raw)
    auto = auto_mapping(list(rec.keys()))
    auto.update({f: c for f, c in (mapping or {}).items() if f in FIELDS and c})

    def get(f: str) -> Any:
        return rec.get(auto[f]) if f in auto else None

    errs: list[str] = []
    for f in REQUIRED:
        if _blank(get(f)):
            errs.append(f"{f} is required")

    ptype = key(get("property_type") or "")
    ptype = TYPE_ALIASES.get(ptype, ptype)
    if ptype and ptype not in vocab.PROPERTY_TYPES:
        errs.append(f"property_type '{get('property_type')}' is not a known type")
    category = key(get("property_category") or "") or vocab.PROPERTY_TYPES.get(ptype, "")
    listing = key(get("listing_type") or "sale")
    listing = {
        "buy": "sale",
        "for_sale": "sale",
        "lease": "rent",
        "for_rent": "rent",
        "rental": "rent",
    }.get(listing, listing)
    if listing not in vocab.LISTING_TYPES:
        errs.append(f"listing_type must be sale or rent, not '{get('listing_type')}'")
    currency = str(get("currency") or "").strip().upper()
    if currency and currency not in USD_RATES:
        errs.append(f"currency '{currency}' is not supported ({', '.join(sorted(USD_RATES))})")
    price = _number(get("price"), "price", errs)
    if price is not None and price <= 0:
        errs.append("price must be above zero")
        price = None
    period = key(get("price_period") or ("month" if listing == "rent" else "total"))
    period = {"monthly": "month", "per_month": "month", "pm": "month"}.get(period, period)
    if period not in ("total", "month"):
        errs.append("price_period must be total or month")
    area = _number(get("area"), "area", errs, minimum=1)
    unit = key(get("area_unit") or "sqft")
    unit = {
        "sq_ft": "sqft",
        "sqft": "sqft",
        "square_feet": "sqft",
        "ft2": "sqft",
        "sq_m": "sqm",
        "sqm": "sqm",
        "square_metres": "sqm",
        "m2": "sqm",
    }.get(unit, unit)
    if unit not in vocab.AREA_UNITS:
        errs.append("area_unit must be sqft or sqm")
    beds = _number(get("bedrooms"), "bedrooms", errs, integer=True, minimum=0)
    if beds is not None and beds > 12:
        errs.append("bedrooms looks wrong (over 12)")
    if beds and vocab.PROPERTY_TYPES.get(ptype) in ("land", "commercial"):
        errs.append(f"a {ptype} cannot have bedrooms")
    status = key(get("construction_status") or "")
    status = STATUS_ALIASES.get(status, status)
    if status and status not in vocab.CONSTRUCTION:
        errs.append(f"construction_status '{get('construction_status')}' is not known")
    possession = None
    if not _blank(get("possession_date")):
        try:
            possession = date.fromisoformat(str(get("possession_date"))[:10])
        except ValueError:
            errs.append("possession_date must be a date like 2027-06-01")
    avail = key(get("availability_status") or "available")
    avail = AVAIL_ALIASES.get(avail, avail)
    if avail not in vocab.AVAILABILITY:
        errs.append(f"availability_status '{get('availability_status')}' is not known")
    furnishing = key(get("furnishing") or "") or None
    if furnishing and furnishing not in vocab.FURNISHING:
        furnishing = {
            "semi": "semi_furnished",
            "fully_furnished": "furnished",
            "unfurnished": "unfurnished",
        }.get(furnishing)
    latitude = _number(get("latitude"), "latitude", errs)
    longitude = _number(get("longitude"), "longitude", errs)
    if latitude is not None and not Decimal("-90") <= latitude <= Decimal("90"):
        errs.append("latitude must be between -90 and 90")
    if longitude is not None and not Decimal("-180") <= longitude <= Decimal("180"):
        errs.append("longitude must be between -180 and 180")

    code = _text(get("property_id"), 40)
    if code and not re.fullmatch(r"[A-Za-z0-9._\-]+", code):
        errs.append("property_id may only contain letters, digits, dot, dash and underscore")

    data: dict[str, Any] = {
        "property_code": code,
        "name": _text(get("property_name"), 200),
        "developer_name": _text(get("developer"), 160),
        "project_name": _text(get("project_name"), 160),
        "country": _text(get("country"), 64),
        "city": _text(get("city"), 80),
        "locality": _text(get("locality"), 120),
        "address": _text(get("address"), 300),
        "latitude": latitude,
        "longitude": longitude,
        "location_source": _text(get("location_source"), 32),
        "location_verified": str(get("location_verified") or "").lower()
        in ("true", "1", "yes", "verified"),
        "property_type": ptype,
        "category": category or "residential",
        "listing_type": listing,
        "price_amount": price,
        "currency": currency,
        "price_period": period,
        "bedrooms": beds,
        "bathrooms": _number(get("bathrooms"), "bathrooms", errs, integer=True, minimum=0),
        "area": area,
        "area_unit": unit,
        "carpet_area": _number(get("carpet_area"), "carpet_area", errs, minimum=0),
        "built_up_area": _number(get("built_up_area"), "built_up_area", errs, minimum=0),
        "furnishing": furnishing,
        "floor": _number(get("floor"), "floor", errs, integer=True),
        "total_floors": _number(get("total_floors"), "total_floors", errs, integer=True, minimum=0),
        "parking": _number(get("parking"), "parking", errs, integer=True, minimum=0),
        "construction_status": status,
        "possession_date": possession,
        "availability": avail,
        "amenities": _list(get("amenities")),
        "connectivity": _list(get("connectivity")),
        "landmarks": _list(get("nearby_landmarks")),
        "lifestyle": _list(get("lifestyle")),
        "investment": {
            k: v
            for k, v in {
                "estimated_gross_rental_yield_pct": _number(
                    get("investment_estimated_gross_rental_yield_pct"), "rental yield", errs
                ),
                "estimated_monthly_rent": _number(
                    get("investment_estimated_monthly_rent"), "estimated monthly rent", errs
                ),
            }.items()
            if v is not None
        },
        "buyer_profiles": _list(get("buyer_profile")),
        "description": _text(get("description"), 4000) or "",
        "features": _list(get("main_features")),
        "usps": _list(get("unique_selling_points")),
        "advantages": _list(get("advantages")),
        "disadvantages": _list(get("disadvantages")),
        "talking_points": _list(get("sales_talking_points")),
        "tags": _list(get("tags")),
        "images": _list(get("image_references")),
        "demo_status": _text(get("demo_status"), 80),
    }
    if status in ("under_construction", "new_launch") and possession is None and not errs:
        errs.append("possession_date is required for a project that is not ready")
    if price is not None and currency in USD_RATES and not errs:
        data["price_usd"] = to_usd(price, currency)
    return data, errs


def comparable(data: dict[str, Any]) -> dict[str, Any]:
    """Values compared to decide update vs unchanged (JSON-safe)."""
    out = {}
    for k, v in data.items():
        if k in ("images",):
            continue
        if isinstance(v, Decimal):
            v = float(v)
        elif isinstance(v, date):
            v = v.isoformat()
        elif isinstance(v, dict):
            v = {a: float(b) if isinstance(b, Decimal) else b for a, b in v.items()}
        out[k] = v
    return out
