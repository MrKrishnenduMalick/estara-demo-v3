"""Leads, buyer profiles, timeline, follow-ups and the pipeline (staff)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.audit import record
from app.auth import CurrentUser, require
from app.crm import service as crm
from app.db import get_db
from app.models import (
    BuyerPreferences,
    Call,
    CallSummary,
    FollowUp,
    Lead,
    LeadEvent,
    LeadProperty,
    SiteVisit,
    TeamMember,
    TransferEvent,
)
from app.properties.engine import card
from app.visits.service import label

router = APIRouter(prefix="/api", tags=["crm"])
Db = Annotated[AsyncSession, Depends(get_db)]
Reader = Annotated[CurrentUser, Depends(require("leads.read"))]
Writer = Annotated[CurrentUser, Depends(require("leads.write"))]


def lead_row(lead: Lead) -> dict[str, Any]:
    p = lead.preferences
    profile = crm.profile_text(lead)
    return {
        "id": str(lead.id),
        "name": lead.full_name or "Unknown caller",
        "phone": lead.phone,
        "email": lead.email,
        "source": lead.source,
        "status": lead.status,
        "status_label": vocab.STATUS_LABELS.get(lead.status),
        "temperature": lead.temperature,
        "score": lead.score,
        "agent": lead.agent.full_name if lead.agent else None,
        "agent_id": str(lead.assigned_to) if lead.assigned_to else None,
        "locations": profile.get("locations"),
        "budget": profile.get("budget"),
        "property_types": profile.get("property_types"),
        "city": (p.cities[0] if p and p.cities else None),
        "next_action": lead.next_action,
        "last_contact_at": lead.last_contact_at.isoformat() if lead.last_contact_at else None,
        "created_at": lead.created_at.isoformat(),
        "data_source": lead.data_source,
    }


@router.get("/leads")
async def leads(
    db: Db,
    user: Reader,
    q: str | None = None,
    status: str | None = None,
    temperature: str | None = None,
    agent: uuid.UUID | None = None,
    city: str | None = None,
    source: str | None = None,
    mine: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    stmt = select(Lead).outerjoin(BuyerPreferences).where(Lead.merged_into_id.is_(None))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(Lead.full_name.ilike(like), Lead.phone.ilike(like), Lead.email.ilike(like))
        )
    if status:
        stmt = stmt.where(Lead.status == status)
    if temperature:
        stmt = stmt.where(Lead.temperature == temperature)
    if agent:
        stmt = stmt.where(Lead.assigned_to == agent)
    if mine:
        stmt = stmt.where(Lead.assigned_to == user.member.id)
    if source:
        stmt = stmt.where(Lead.source == source)
    if city:
        stmt = stmt.where(BuyerPreferences.cities.contains([city]))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        await db.scalars(
            stmt.order_by(Lead.updated_at.desc())
            .offset((max(page, 1) - 1) * page_size)
            .limit(min(page_size, 100))
        )
    ).unique()
    return {"total": total, "items": [lead_row(x) for x in rows]}


@router.get("/leads/{lead_id}")
async def lead_detail(lead_id: uuid.UUID, db: Db, _: Reader) -> dict[str, Any]:
    lead = await db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "Lead not found")
    p = crm.prefs(lead)
    events = await db.scalars(
        select(LeadEvent)
        .where(LeadEvent.lead_id == lead_id)
        .order_by(LeadEvent.created_at.desc())
        .limit(200)
    )
    links = await db.scalars(select(LeadProperty).where(LeadProperty.lead_id == lead_id))
    calls = await db.scalars(
        select(Call).where(Call.lead_id == lead_id).order_by(Call.started_at.desc())
    )
    summaries = {
        s.call_id: s
        for s in await db.scalars(select(CallSummary).join(Call).where(Call.lead_id == lead_id))
    }
    visits = await db.scalars(
        select(SiteVisit)
        .where(SiteVisit.lead_id == lead_id)
        .order_by(SiteVisit.scheduled_at.desc().nulls_first())
    )
    tasks = await db.scalars(
        select(FollowUp).where(FollowUp.lead_id == lead_id).order_by(FollowUp.created_at.desc())
    )
    props: dict[str, dict[str, Any]] = {}
    for lp in links:
        entry = props.setdefault(
            str(lp.property_id), card(lp.property) | {"relations": [], "reasons": []}
        )
        entry["relations"].append(lp.relation)
        if lp.reason:
            entry["reasons"].append(lp.reason)
    return lead_row(lead) | {
        "notes": lead.notes,
        "score_factors": lead.score_factors,
        "profile": crm.profile_text(lead),
        "preferences": {
            "cities": p.cities,
            "localities": p.localities,
            "property_types": p.property_types,
            "listing_type": p.listing_type,
            "bedrooms_min": p.bedrooms_min,
            "bedrooms_max": p.bedrooms_max,
            "budget_amount": float(p.budget_amount) if p.budget_amount else None,
            "budget_currency": p.budget_currency,
            "budget_type": p.budget_type,
            "stretch_pct": p.stretch_pct,
            "purpose": p.purpose,
            "timeline_months": p.timeline_months,
            "timeline_text": p.timeline_text,
            "financing": p.financing,
            "decision_makers": p.decision_makers,
            "decision_makers_involved": p.decision_makers_involved,
            "amenities": p.amenities,
            "family_size": p.family_size,
            "site_visit_interest": p.site_visit_interest,
        },
        "timeline": [
            {
                "kind": e.kind,
                "category": e.category,
                "detail": e.detail,
                "actor": e.actor,
                "at": e.created_at.isoformat(),
            }
            for e in events
        ],
        "properties": list(props.values()),
        "calls": [
            {
                "id": str(c.id),
                "channel": c.channel,
                "status": c.status,
                "started_at": c.started_at.isoformat(),
                "duration": c.duration_seconds,
                "summary": summaries[c.id].summary if c.id in summaries else None,
            }
            for c in calls
        ],
        "visits": [visit_row(v) for v in visits],
        "tasks": [task_row(t) for t in tasks],
        "memory": await _memory(db, lead),
        "transfers": [
            {
                "id": str(t.id),
                "reason": t.reason,
                "status": t.status,
                "destination": t.destination,
                "context": t.context,
                "detail": t.detail,
                "at": t.created_at.isoformat(),
            }
            for t in await db.scalars(
                select(TransferEvent)
                .where(TransferEvent.lead_id == lead_id)
                .order_by(TransferEvent.created_at.desc())
            )
        ],
        "statuses": [{"value": s, "label": vocab.STATUS_LABELS[s]} for s in vocab.LEAD_STATUSES],
    }


async def _memory(db: AsyncSession, lead: Lead) -> dict[str, Any]:
    from app.memory import service as memory

    rows = await memory.history(db, lead.id)
    merged = await db.scalar(
        select(func.count()).select_from(Lead).where(Lead.merged_into_id == lead.id)
    )
    return {
        "active": [memory.as_dict(r) for r in rows if r.status == "active"],
        "history": [memory.as_dict(r) for r in rows if r.status != "active"],
        "identity_method": lead.identity_method,
        "identity_verified_at": lead.identity_verified_at.isoformat()
        if lead.identity_verified_at
        else None,
        "merged_records": merged or 0,
    }


def visit_row(v: SiteVisit) -> dict[str, Any]:
    city = v.property.city if v.property else None
    return {
        "id": str(v.id),
        "lead_id": str(v.lead_id),
        "lead": v.lead.full_name if v.lead else None,
        "property": v.property.name if v.property else None,
        "property_id": str(v.property_id) if v.property_id else None,
        "city": city,
        "when": label(v.scheduled_at, city) if v.scheduled_at else "No time booked yet",
        "scheduled_at": v.scheduled_at.isoformat() if v.scheduled_at else None,
        "status": v.status,
        "status_label": vocab.VISIT_LABELS.get(v.status, v.status),
        "agent": v.agent.full_name if v.agent else None,
        "notes": v.notes,
        "created_by": v.created_by,
    }


def task_row(t: FollowUp) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "lead_id": str(t.lead_id),
        "kind": t.kind,
        "status": t.status,
        "due_at": t.due_at.isoformat() if t.due_at else None,
        "preferred_time": t.preferred_time,
        "note": t.note,
        "created_by": t.created_by,
        "overdue": bool(
            t.due_at and t.status in ("open", "in_progress") and t.due_at < datetime.now(UTC)
        ),
    }


class LeadPatch(BaseModel):
    status: str | None = None
    assigned_to: uuid.UUID | None = None
    notes: str | None = Field(None, max_length=5000)
    next_action: str | None = Field(None, max_length=300)
    full_name: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=254)


@router.patch("/leads/{lead_id}")
async def patch_lead(lead_id: uuid.UUID, body: LeadPatch, db: Db, user: Writer) -> dict:
    lead = await db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "Lead not found")
    actor = f"staff:{user.member.full_name}"
    if body.status:
        if body.status not in vocab.LEAD_STATUSES:
            raise HTTPException(422, "Unknown status")
        await crm.advance(db, lead, body.status, actor=actor)
    if body.assigned_to:
        agent = await db.get(TeamMember, body.assigned_to)
        if agent is None:
            raise HTTPException(422, "Unknown team member")
        lead.assigned_to = agent.id
        await crm.event(db, lead, "assignment", f"Assigned to {agent.full_name}", actor=actor)
    for f in ("notes", "next_action", "full_name", "phone", "email"):
        if getattr(body, f) is not None:
            setattr(lead, f, getattr(body, f))
    await crm.rescore(db, lead, actor=actor)
    await record(
        db,
        user.member,
        "lead.update",
        entity="lead",
        entity_id=lead.id,
        detail=body.model_dump(exclude_none=True, mode="json"),
    )
    await db.commit()
    await db.refresh(lead, ["agent", "preferences"])
    return lead_row(lead)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/leads/{lead_id}/notes")
async def add_note(lead_id: uuid.UUID, body: NoteIn, db: Db, user: Writer) -> dict:
    lead = await db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "Lead not found")
    await crm.event(db, lead, "note", body.text, actor=f"staff:{user.member.full_name}")
    await db.commit()
    return {"ok": True}


class LeadIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=254)
    city: str | None = None
    budget: Decimal | None = None
    currency: str | None = None
    source: str = "manual"


@router.post("/leads")
async def create_lead(body: LeadIn, db: Db, user: Writer) -> dict:
    lead = Lead(
        full_name=body.full_name,
        phone=body.phone,
        email=body.email,
        source=body.source if body.source in vocab.LEAD_SOURCES else "manual",
    )
    lead.preferences = BuyerPreferences(
        cities=[body.city] if body.city else [],
        budget_amount=body.budget,
        budget_currency=body.currency,
        budget_type="preferred" if body.budget else None,
    )
    db.add(lead)
    await db.flush()
    await crm.event(
        db, lead, "note", "Lead created by staff", actor=f"staff:{user.member.full_name}"
    )
    await crm.assign(db, lead)
    await crm.rescore(db, lead)
    await record(db, user.member, "lead.create", entity="lead", entity_id=lead.id)
    await db.commit()
    await db.refresh(lead, ["agent", "preferences"])
    return lead_row(lead)


@router.get("/pipeline")
async def pipeline(db: Db, _: Reader, agent: uuid.UUID | None = None) -> dict[str, Any]:
    stmt = select(Lead).order_by(Lead.updated_at.desc())
    if agent:
        stmt = stmt.where(Lead.assigned_to == agent)
    columns: dict[str, list[dict[str, Any]]] = {s: [] for s in vocab.LEAD_STATUSES}
    for lead in (await db.scalars(stmt.limit(600))).unique():
        if len(columns[lead.status]) < 40:
            columns[lead.status].append(lead_row(lead))
    counts = dict((await db.execute(select(Lead.status, func.count()).group_by(Lead.status))).all())
    return {
        "columns": [
            {
                "status": s,
                "label": vocab.STATUS_LABELS[s],
                "count": counts.get(s, 0),
                "leads": columns[s],
            }
            for s in vocab.LEAD_STATUSES
        ]
    }


@router.get("/tasks")
async def tasks(
    db: Db, user: Reader, status: str = "open", kind: str | None = None, mine: bool = False
) -> list[dict[str, Any]]:
    stmt = select(FollowUp, Lead).join(Lead, Lead.id == FollowUp.lead_id)
    if status == "open":
        stmt = stmt.where(FollowUp.status.in_(["open", "in_progress"]))
    elif status != "all":
        stmt = stmt.where(FollowUp.status == status)
    if kind:
        stmt = stmt.where(FollowUp.kind == kind)
    if mine:
        stmt = stmt.where(FollowUp.assigned_to == user.member.id)
    rows = (await db.execute(stmt.order_by(FollowUp.due_at.asc().nulls_last()).limit(300))).all()
    return [
        task_row(t)
        | {
            "lead": lead.full_name or "Unknown caller",
            "phone": lead.phone,
            "temperature": lead.temperature,
        }
        for t, lead in rows
    ]


class TaskPatch(BaseModel):
    status: str
    note: str | None = Field(None, max_length=1000)


@router.patch("/tasks/{task_id}")
async def patch_task(task_id: uuid.UUID, body: TaskPatch, db: Db, user: Writer) -> dict:
    t = await db.get(FollowUp, task_id)
    if t is None:
        raise HTTPException(404, "Task not found")
    if body.status not in vocab.TASK_STATUSES:
        raise HTTPException(422, "Unknown task status")
    t.status = body.status
    t.completed_at = datetime.now(UTC) if body.status == "done" else None
    if body.note:
        t.note = ((t.note or "") + f"\n{user.member.full_name}: {body.note}").strip()
    lead = await db.get(Lead, t.lead_id)
    await crm.event(
        db,
        lead,
        "follow_up",
        f"{t.kind.replace('_', ' ')} marked {body.status}",
        actor=f"staff:{user.member.full_name}",
    )
    await record(db, user.member, f"task.{body.status}", entity="task", entity_id=t.id)
    await db.commit()
    return task_row(t)
