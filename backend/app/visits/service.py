"""Site-visit slots and bookings. Slots are generated per project for the next two weeks in
the project's own time zone. The AI can only *request* a visit; staff confirm it."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crm import service as crm
from app.models import Lead, Project, Property, SiteVisit, VisitSlot

CITY_TZ = {
    "Dubai": "Asia/Dubai",
    "Abu Dhabi": "Asia/Dubai",
    "London": "Europe/London",
    "Manchester": "Europe/London",
    "Birmingham": "Europe/London",
    "New York": "America/New_York",
    "Houston": "America/Chicago",
    "Chicago": "America/Chicago",
    "Los Angeles": "America/Los_Angeles",
    "Toronto": "America/Toronto",
    "Vancouver": "America/Vancouver",
    "Singapore": "Asia/Singapore",
    "Sydney": "Australia/Sydney",
    "Lisbon": "Europe/Lisbon",
}
SLOT_TIMES = [time(10, 0), time(12, 0), time(15, 0), time(17, 0)]
SLOT_MINUTES, DAYS_AHEAD, CAPACITY = 60, 14, 2


def tz_for(city: str | None) -> ZoneInfo:
    return ZoneInfo(CITY_TZ.get(city or "", "Asia/Kolkata"))


def label(dt: datetime, city: str | None) -> str:
    local = dt.astimezone(tz_for(city))
    hour = local.strftime("%I").lstrip("0")
    mins = "" if local.minute == 0 else local.strftime(":%M")
    return f"{local:%A} {local.day} {local:%B}, {hour}{mins} {local:%p}"


async def ensure_slots(db: AsyncSession, project: Project, today: date | None = None) -> None:
    tz = tz_for(project.city)
    start = today or datetime.now(tz).date()
    have = set(
        (
            await db.scalars(
                select(VisitSlot.starts_at).where(
                    VisitSlot.project_id == project.id,
                    VisitSlot.starts_at >= datetime.combine(start, time(0), tz),
                )
            )
        ).all()
    )
    for d in range(1, DAYS_AHEAD + 1):
        day = start + timedelta(days=d)
        if day.weekday() == 6:  # no visits on Sundays
            continue
        for t in SLOT_TIMES:
            starts = datetime.combine(day, t, tz).astimezone(UTC)
            if starts not in have:
                db.add(
                    VisitSlot(
                        project_id=project.id,
                        starts_at=starts,
                        ends_at=starts + timedelta(minutes=SLOT_MINUTES),
                        capacity=CAPACITY,
                    )
                )
    await db.flush()


async def open_slots(
    db: AsyncSession, project: Project, *, limit: int = 6, day_hint: str | None = None
) -> list[VisitSlot]:
    await ensure_slots(db, project)
    rows = list(
        await db.scalars(
            select(VisitSlot)
            .where(
                VisitSlot.project_id == project.id,
                VisitSlot.starts_at > datetime.now(UTC),
                VisitSlot.booked < VisitSlot.capacity,
            )
            .order_by(VisitSlot.starts_at)
            .limit(60)
        )
    )
    if day_hint:
        h = day_hint.lower()
        want = [
            s
            for s in rows
            if h[:3] in label(s.starts_at, project.city).lower()[:3]
            or ("weekend" in h and s.starts_at.astimezone(tz_for(project.city)).weekday() == 5)
            or ("morning" in h and s.starts_at.astimezone(tz_for(project.city)).hour < 12)
            or ("evening" in h and s.starts_at.astimezone(tz_for(project.city)).hour >= 15)
        ]
        rows = want or rows
    picked, days = [], set()
    for s in rows:  # spread over several days
        d = s.starts_at.astimezone(tz_for(project.city)).date()
        if len([x for x in picked if x[1] == d]) < 2:
            picked.append((s, d))
            days.add(d)
        if len(picked) >= limit:
            break
    return [s for s, _ in picked]


class VisitError(ValueError):
    pass


async def book(
    db: AsyncSession,
    lead: Lead,
    prop: Property,
    slot_id: uuid.UUID,
    *,
    actor: str = "ai",
    notes: str | None = None,
    data_source: str = "client",
) -> SiteVisit:
    slot = await db.scalar(select(VisitSlot).where(VisitSlot.id == slot_id).with_for_update())
    if slot is None or slot.project_id != prop.project_id:
        raise VisitError("That time is not offered for this property")
    if slot.booked >= slot.capacity or slot.starts_at <= datetime.now(UTC):
        raise VisitError("That time was just taken; please choose another")
    existing = await db.scalar(
        select(SiteVisit).where(
            SiteVisit.lead_id == lead.id,
            SiteVisit.property_id == prop.id,
            SiteVisit.status.in_(["requested", "confirmed", "rescheduled"]),
        )
    )
    if existing:
        raise VisitError("A visit to this property is already booked for this caller")
    slot.booked += 1
    agent = await crm.assign(db, lead, city=prop.city)
    # A visit offered or accepted earlier on the call becomes this request (one record).
    visit = await db.scalar(
        select(SiteVisit).where(
            SiteVisit.lead_id == lead.id,
            SiteVisit.property_id == prop.id,
            SiteVisit.status.in_(["offered", "accepted"]),
        )
    )
    if visit is None:
        visit = SiteVisit(lead_id=lead.id, property_id=prop.id, data_source=data_source)
        db.add(visit)
    visit.project_id, visit.slot_id, visit.scheduled_at = prop.project_id, slot.id, slot.starts_at
    visit.status, visit.created_by = "requested", actor
    visit.assigned_to = agent.id if agent else None
    visit.notes = notes or visit.notes
    crm.prefs(lead).site_visit_interest = True
    await crm.link_property(db, lead, prop.id, "visit")
    await crm.advance(db, lead, "site_visit_scheduled", actor=actor)
    await crm.event(
        db,
        lead,
        "visit",
        f"Visit requested: {prop.name}, {label(slot.starts_at, prop.city)}",
        actor=actor,
        property_id=prop.id,
    )
    await db.flush()
    return visit


async def offer(
    db: AsyncSession, lead: Lead, prop: Property | None, response: str, *, actor: str = "ai",
    data_source: str = "client",
) -> SiteVisit | None:
    """Record that a visit was offered, accepted or declined on the call (no time booked)."""
    q = select(SiteVisit).where(
        SiteVisit.lead_id == lead.id, SiteVisit.status.in_(["offered", "accepted"])
    )
    if prop:
        q = q.where(SiteVisit.property_id == prop.id)
    visit = await db.scalar(q.order_by(SiteVisit.created_at.desc()).limit(1))
    if response == "declined":
        if visit:
            visit.status = "cancelled"
            visit.notes = ((visit.notes or "") + " Declined on the call.").strip()
        await crm.event(db, lead, "visit", "Visit offered and declined", actor=actor,
                        property_id=prop.id if prop else None)
        return visit
    if visit is None:
        visit = SiteVisit(
            lead_id=lead.id,
            property_id=prop.id if prop else None,
            project_id=prop.project_id if prop else None,
            status=response,
            created_by=actor,
            data_source=data_source,
        )
        db.add(visit)
    elif not (visit.status == "accepted" and response == "offered"):
        visit.status = response
    if response == "accepted":
        crm.prefs(lead).site_visit_interest = True
    await crm.advance(db, lead, "site_visit_interested", actor=actor)
    await crm.event(db, lead, "visit", f"Visit {response}" + (f": {prop.name}" if prop else ""),
                    actor=actor, property_id=prop.id if prop else None)
    await db.flush()
    return visit


async def release(db: AsyncSession, visit: SiteVisit) -> None:
    if visit.slot_id:
        slot = await db.get(VisitSlot, visit.slot_id)
        if slot and slot.booked > 0:
            slot.booked -= 1


async def reschedule(
    db: AsyncSession, visit: SiteVisit, prop: Property, slot_id: uuid.UUID, *, actor: str
) -> SiteVisit:
    slot = await db.scalar(select(VisitSlot).where(VisitSlot.id == slot_id).with_for_update())
    if slot is None or slot.project_id != prop.project_id or slot.booked >= slot.capacity:
        raise VisitError("That time is not available")
    await release(db, visit)
    slot.booked += 1
    visit.slot_id, visit.scheduled_at, visit.status = slot.id, slot.starts_at, "rescheduled"
    await crm.event(
        db,
        visit.lead,
        "visit",
        f"Visit moved to {label(slot.starts_at, prop.city)}",
        actor=actor,
        property_id=prop.id,
    )
    return visit


async def set_status(db: AsyncSession, visit: SiteVisit, status: str, *, actor: str) -> SiteVisit:
    if status in ("cancelled", "no_show") and visit.status not in (
        "cancelled",
        "no_show",
        "completed",
    ):
        await release(db, visit)
    booked_only = ("confirmed", "completed", "rescheduled", "no_show")
    if status in booked_only and visit.scheduled_at is None:
        raise VisitError("Book a time for this visit first")
    visit.status = status
    lead = visit.lead
    await crm.event(
        db,
        lead,
        "visit",
        f"Visit {status.replace('_', ' ')}",
        actor=actor,
        property_id=visit.property_id,
    )
    if status == "completed":
        await crm.advance(db, lead, "site_visit_completed", actor=actor)
        await crm.add_follow_up(
            db,
            lead,
            "visit_follow_up",
            note="Call after the site visit",
            due_at=datetime.now(UTC) + timedelta(days=1),
            created_by=actor,
        )
    return visit
