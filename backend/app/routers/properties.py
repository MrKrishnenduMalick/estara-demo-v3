"""Property routes: staff (search, detail, edit, compare, recommend) and public (website)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.audit import record
from app.auth import CurrentUser, require
from app.crm import service as crm
from app.db import get_db
from app.models import Lead, Property
from app.money import USD_RATES
from app.properties import engine

router = APIRouter(prefix="/api/properties", tags=["properties"])
public = APIRouter(prefix="/api/public", tags=["public"])
Db = Annotated[AsyncSession, Depends(get_db)]


def criteria(
    q: str | None,
    country: str | None,
    city: str | None,
    locality: str | None,
    type_: list[str] | None,
    category: str | None,
    listing: str | None,
    beds_min: int | None,
    beds_max: int | None,
    price_min: Decimal | None,
    price_max: Decimal | None,
    currency: str | None,
    area_min: Decimal | None,
    amenity: list[str] | None,
    status: str | None,
    availability: list[str] | None,
    purpose: str | None,
    possession_by: date | None,
    source: str | None,
    sort: str,
) -> engine.Criteria:
    return engine.Criteria(
        q=q,
        countries=[country] if country else [],
        cities=[city] if city else [],
        localities=[locality] if locality else [],
        property_types=type_ or [],
        category=category,
        listing_type=listing,
        bedrooms_min=beds_min,
        bedrooms_max=beds_max,
        price_min=price_min,
        price_max=price_max,
        currency=currency if currency in USD_RATES else None,
        area_min=area_min,
        amenities=amenity or [],
        construction_status=status,
        availability=availability or [],
        purpose=purpose,
        possession_by=possession_by,
        data_source=source,
        sort=sort,
    )


def filters(
    q: str | None = None,
    country: str | None = None,
    city: str | None = None,
    locality: str | None = None,
    type: Annotated[list[str] | None, Query()] = None,  # noqa: A002
    category: str | None = None,
    listing: str | None = None,
    beds_min: int | None = None,
    beds_max: int | None = None,
    price_min: Decimal | None = None,
    price_max: Decimal | None = None,
    currency: str | None = None,
    area_min: Decimal | None = None,
    amenity: Annotated[list[str] | None, Query()] = None,
    status: str | None = None,
    availability: Annotated[list[str] | None, Query()] = None,
    purpose: str | None = None,
    possession_by: date | None = None,
    source: str | None = None,
    sort: str = "relevance",
) -> engine.Criteria:
    return criteria(
        q,
        country,
        city,
        locality,
        type,
        category,
        listing,
        beds_min,
        beds_max,
        price_min,
        price_max,
        currency,
        area_min,
        amenity,
        status,
        availability,
        purpose,
        possession_by,
        source,
        sort,
    )


@router.get("")
async def list_properties(
    db: Db,
    _: Annotated[CurrentUser, Depends(require("properties.read"))],
    c: Annotated[engine.Criteria, Depends(filters)],
    page: int = 1,
    page_size: int = Query(24, le=100),
) -> dict[str, Any]:
    rows, total = await engine.search(db, c, page=max(1, page), page_size=page_size)
    return {"total": total, "page": page, "items": [engine.card(p) for p in rows]}


@router.get("/facets")
async def facets(db: Db, _: Annotated[CurrentUser, Depends(require("properties.read"))]) -> dict:
    return await _facets(db)


async def _facets(db: AsyncSession) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(Property.country, Property.city, func.count())
            .group_by(Property.country, Property.city)
            .order_by(Property.country, Property.city)
        )
    ).all()
    countries: dict[str, list[dict[str, Any]]] = {}
    for country, city, n in rows:
        countries.setdefault(country, []).append({"city": city, "count": n})
    types = dict(
        (
            await db.execute(
                select(Property.property_type, func.count()).group_by(Property.property_type)
            )
        ).all()
    )
    return {
        "countries": countries,
        "types": [
            {"value": t, "label": vocab.TYPE_LABELS.get(t, t), "count": types[t]}
            for t in sorted(types)
        ],
        "currencies": sorted(USD_RATES),
        "statuses": vocab.CONSTRUCTION,
        "availability": vocab.AVAILABILITY,
        "total": sum(types.values()),
    }


@router.get("/{property_id}")
async def get_property(
    property_id: uuid.UUID, db: Db, _: Annotated[CurrentUser, Depends(require("properties.read"))]
) -> dict:
    p = await db.get(Property, property_id)
    if p is None:
        raise HTTPException(404, "Property not found")
    medians = await engine.locality_medians(db)
    return engine.detail(p, medians.get((p.city, p.locality, p.area_unit))) | {
        "media": [],
        "id": str(p.id),
    }


class PropertyPatch(BaseModel):
    availability: str | None = None
    price_amount: Decimal | None = Field(None, gt=0)
    construction_status: str | None = None
    possession_date: date | None = None
    description: str | None = Field(None, max_length=4000)


@router.patch("/{property_id}")
async def patch_property(
    property_id: uuid.UUID,
    body: PropertyPatch,
    db: Db,
    user: Annotated[CurrentUser, Depends(require("properties.write"))],
) -> dict:
    p = await db.get(Property, property_id)
    if p is None:
        raise HTTPException(404, "Property not found")
    changes = body.model_dump(exclude_none=True)
    if "availability" in changes and changes["availability"] not in vocab.AVAILABILITY:
        raise HTTPException(422, "Unknown availability")
    if (
        "construction_status" in changes
        and changes["construction_status"] not in vocab.CONSTRUCTION
    ):
        raise HTTPException(422, "Unknown construction status")
    for k, v in changes.items():
        setattr(p, k, v)
    if "price_amount" in changes:
        from app.money import to_usd

        p.price_usd = to_usd(p.price_amount, p.currency)
    await record(
        db,
        user.member,
        "property.update",
        entity="property",
        entity_id=p.id,
        detail={k: str(v) for k, v in changes.items()},
    )
    await db.commit()
    engine.reset_medians()
    return engine.card(p)


class CompareIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=2, max_length=3)
    lead_id: uuid.UUID | None = None


@router.post("/compare")
async def compare_route(
    body: CompareIn, db: Db, _: Annotated[CurrentUser, Depends(require("properties.read"))]
) -> dict:
    props = [p for p in [await db.get(Property, i) for i in body.ids] if p]
    if len(props) < 2:
        raise HTTPException(404, "Two of these properties were not found")
    budget = currency = None
    if body.lead_id:
        lead = await db.get(Lead, body.lead_id)
        if lead and lead.preferences:
            budget, currency = lead.preferences.budget_amount, lead.preferences.budget_currency
    return engine.compare(props, budget, currency, await engine.locality_medians(db))


class RecommendIn(BaseModel):
    lead_id: uuid.UUID | None = None
    city: str | None = None
    property_type: str | None = None
    bedrooms: int | None = None
    budget: Decimal | None = None
    currency: str | None = None
    budget_type: str | None = None
    purpose: str | None = None


@router.post("/recommend")
async def recommend_route(
    body: RecommendIn, db: Db, _: Annotated[CurrentUser, Depends(require("properties.read"))]
) -> dict:
    if body.lead_id:
        lead = await db.get(Lead, body.lead_id)
        if lead is None:
            raise HTTPException(404, "Lead not found")
        buyer = crm.buyer_of(lead)
    else:
        buyer = engine.Buyer(
            cities=[body.city] if body.city else [],
            property_types=[body.property_type] if body.property_type else [],
            bedrooms_min=body.bedrooms,
            bedrooms_max=body.bedrooms,
            budget=body.budget,
            currency=body.currency,
            budget_type=body.budget_type or ("preferred" if body.budget else None),
            purpose=body.purpose,
        )
    return await engine.recommend(db, buyer)


# ---------------------------------------------------------------- public website


@public.get("/properties")
async def public_list(
    db: Db,
    c: Annotated[engine.Criteria, Depends(filters)],
    page: int = 1,
    page_size: int = Query(24, le=48),
) -> dict[str, Any]:
    c.data_source = None
    rows, total = await engine.search(db, c, page=max(1, page), page_size=page_size)
    return {"total": total, "page": page, "items": [engine.card(p) for p in rows]}


@public.get("/properties/{code}")
async def public_detail(code: str, db: Db) -> dict[str, Any]:
    p = await db.scalar(select(Property).where(Property.property_code == code.upper()))
    if p is None:
        raise HTTPException(404, "Property not found")
    medians = await engine.locality_medians(db)
    return engine.detail(p, medians.get((p.city, p.locality, p.area_unit)))


@public.get("/facets")
async def public_facets(db: Db) -> dict[str, Any]:
    return await _facets(db)


@public.get("/stats")
async def public_stats(db: Db) -> dict[str, Any]:
    return {
        "properties": await db.scalar(select(func.count()).select_from(Property)) or 0,
        "cities": await db.scalar(select(func.count(distinct(Property.city)))) or 0,
        "countries": await db.scalar(select(func.count(distinct(Property.country)))) or 0,
    }
