"""Lead operations shared by the dashboard, the Vapi tools and the simulated call."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.crm.scoring import qualify
from app.models import (
    BuyerPreferences,
    FollowUp,
    Lead,
    LeadEvent,
    LeadProperty,
    SiteVisit,
    TeamMember,
)
from app.money import short_price
from app.properties.engine import Buyer

ORDER = {s: i for i, s in enumerate(vocab.LEAD_STATUSES)}


def prefs(lead: Lead) -> BuyerPreferences:
    if lead.preferences is None:
        lead.preferences = BuyerPreferences()
    return lead.preferences


def buyer_of(lead: Lead) -> Buyer:
    p = prefs(lead)
    return Buyer(
        cities=p.cities,
        countries=p.countries,
        localities=p.localities,
        property_types=p.property_types,
        listing_type=p.listing_type,
        bedrooms_min=p.bedrooms_min,
        bedrooms_max=p.bedrooms_max,
        budget=p.budget_amount,
        currency=p.budget_currency,
        budget_type=p.budget_type,
        stretch_pct=p.stretch_pct,
        purpose=p.purpose,
        amenities=p.amenities,
        area_min=p.area_min,
        area_unit=p.area_unit or "sqft",
        timeline_months=p.timeline_months,
    )


async def buyer_for(db: AsyncSession, lead: Lead) -> Buyer:
    """The buyer with their active requirements from memory (must-haves, proximity,
    possession), as the matching engine needs it."""
    from app.memory import service as memory

    b = buyer_of(lead)
    c = memory.criteria(await memory.active(db, lead.id))
    b.mandatory, b.proximity = c.mandatory, c.proximity
    b.possession_by, b.possession_priority = c.possession_by, c.possession_priority
    b.ready_to_move = c.ready_to_move
    return b


async def rejected_ids(db: AsyncSession, lead: Lead) -> list[uuid.UUID]:
    return list(
        await db.scalars(
            select(LeadProperty.property_id).where(
                LeadProperty.lead_id == lead.id, LeadProperty.relation == "rejected"
            )
        )
    )


async def event(
    db: AsyncSession,
    lead: Lead,
    kind: str,
    detail: str,
    *,
    actor: str = "ai",
    category: str | None = None,
    property_id: uuid.UUID | None = None,
    call_id: uuid.UUID | None = None,
) -> None:
    db.add(
        LeadEvent(
            lead_id=lead.id,
            kind=kind,
            detail=detail[:2000],
            actor=actor,
            category=category,
            property_id=property_id,
            call_id=call_id,
        )
    )


async def advance(db: AsyncSession, lead: Lead, status: str, *, actor: str = "ai") -> bool:
    """Move a lead forward. The AI never moves backwards or into staff-only statuses."""
    if status not in ORDER:
        raise ValueError(f"unknown status {status}")
    if actor == "ai":
        if status not in vocab.AI_STATUSES or ORDER[status] <= ORDER.get(lead.status, 0):
            return False
        if lead.status in vocab.STAFF_ONLY_STATUSES:
            return False
        if status == "follow_up" and ORDER[lead.status] >= ORDER["site_visit_scheduled"]:
            return False  # a booked visit stays the headline status
    if status == lead.status:
        return False
    old = lead.status
    lead.status = status
    await event(
        db,
        lead,
        "status_change",
        f"{vocab.STATUS_LABELS.get(old)} → {vocab.STATUS_LABELS[status]}",
        actor=actor,
    )
    return True


async def rescore(db: AsyncSession, lead: Lead, *, actor: str = "system") -> dict[str, Any]:
    visit = (
        await db.scalar(
            select(func.count())
            .select_from(SiteVisit)
            .where(SiteVisit.lead_id == lead.id, SiteVisit.status != "cancelled")
        )
        or 0
    )
    counts = dict(
        (
            await db.execute(
                select(LeadEvent.kind, func.count())
                .where(
                    LeadEvent.lead_id == lead.id, LeadEvent.kind.in_(["buying_signal", "objection"])
                )
                .group_by(LeadEvent.kind)
            )
        ).all()
    )
    score, temp, factors = qualify(
        lead.preferences,
        visit_requested=visit > 0,
        buying_signals=counts.get("buying_signal", 0),
        objections=counts.get("objection", 0),
    )
    if temp != lead.temperature:
        await event(
            db,
            lead,
            "temperature_change",
            f"{lead.temperature.upper()} → {temp.upper()} (score {score})",
            actor=actor,
        )
    lead.score, lead.temperature, lead.score_factors = score, temp, factors
    return {"score": score, "temperature": temp.upper(), "factors": factors}


async def assign(db: AsyncSession, lead: Lead, *, city: str | None = None) -> TeamMember | None:
    """Agent by city, then the least open leads."""
    if lead.assigned_to:
        return await db.get(TeamMember, lead.assigned_to)
    agents = list(
        await db.scalars(
            select(TeamMember).where(
                TeamMember.active.is_(True), TeamMember.role.in_(["agent", "manager"])
            )
        )
    )
    if not agents:
        return None
    city = city or (prefs(lead).cities[0] if prefs(lead).cities else None)
    local = [a for a in agents if city and any(city.lower() == c.lower() for c in a.cities)]
    pool = local or [a for a in agents if a.role == "agent"] or agents
    loads = dict(
        (
            await db.execute(
                select(Lead.assigned_to, func.count())
                .where(
                    Lead.assigned_to.in_([a.id for a in pool]),
                    Lead.status.not_in(["converted", "lost"]),
                )
                .group_by(Lead.assigned_to)
            )
        ).all()
    )
    chosen = min(pool, key=lambda a: (loads.get(a.id, 0), a.full_name))
    lead.assigned_to = chosen.id
    await event(db, lead, "assignment", f"Assigned to {chosen.full_name}", actor="system")
    return chosen


async def link_property(
    db: AsyncSession, lead: Lead, property_id: uuid.UUID, relation: str, reason: str | None = None
) -> None:
    exists = await db.get(LeadProperty, (lead.id, property_id, relation))
    if exists is None:
        db.add(
            LeadProperty(lead_id=lead.id, property_id=property_id, relation=relation, reason=reason)
        )


async def add_follow_up(
    db: AsyncSession,
    lead: Lead,
    kind: str,
    *,
    note: str | None = None,
    preferred_time: str | None = None,
    due_at: datetime | None = None,
    created_by: str = "ai",
) -> FollowUp:
    if kind not in vocab.FOLLOW_UP_KINDS:
        raise ValueError(f"unknown follow-up kind {kind}")
    task = FollowUp(
        lead_id=lead.id,
        kind=kind,
        note=note,
        preferred_time=preferred_time,
        due_at=due_at,
        assigned_to=lead.assigned_to,
        created_by=created_by,
    )
    db.add(task)
    await event(
        db,
        lead,
        "follow_up",
        f"{kind.replace('_', ' ').capitalize()}: {preferred_time or ''} {note or ''}".strip(),
        actor=created_by,
    )
    return task


def profile_text(lead: Lead) -> dict[str, Any]:
    """The buyer's profile in plain words (for the agent and the dashboard)."""
    p = prefs(lead)
    budget = None
    if p.budget_amount:
        budget = short_price(p.budget_amount, p.budget_currency or "USD")
        if p.budget_type:
            budget += f" ({p.budget_type}"
            budget += (
                f", can stretch {p.stretch_pct}%"
                if p.budget_type == "flexible" and p.stretch_pct
                else ""
            )
            budget += ")"
    beds = None
    if p.bedrooms_min is not None:
        beds = (
            str(p.bedrooms_min)
            if p.bedrooms_max in (None, p.bedrooms_min)
            else f"{p.bedrooms_min}-{p.bedrooms_max}"
        )
    return {
        k: v
        for k, v in {
            "name": lead.full_name,
            "has_phone": bool(lead.phone),
            "locations": ", ".join(p.localities + p.cities) or None,
            "property_types": ", ".join(vocab.TYPE_LABELS.get(t, t) for t in p.property_types)
            or None,
            "for": p.listing_type,
            "bedrooms": beds,
            "budget": budget,
            "purpose": p.purpose.replace("_", " ") if p.purpose else None,
            "timeline": p.timeline_text
            or (f"{p.timeline_months} months" if p.timeline_months else None),
            "financing": p.financing.replace("_", " ") if p.financing else None,
            "decision_makers": p.decision_makers,
            "amenities": ", ".join(p.amenities) or None,
            "status": vocab.STATUS_LABELS.get(lead.status),
            "temperature": lead.temperature.upper(),
        }.items()
        if v not in (None, "", [])
    }


def touch(lead: Lead) -> None:
    lead.last_contact_at = datetime.now(UTC)


def as_decimal(v: Any) -> Decimal | None:
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except ArithmeticError:
        return None
