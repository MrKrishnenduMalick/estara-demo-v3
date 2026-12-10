"""Buyer memory across calls.

- Requirements are stored one row per statement with priority (mandatory, strong, flexible,
  exploratory) and source (explicit: the buyer said it; inferred: the agent guessed it). A
  change supersedes the old row instead of overwriting it, so the history stays visible.
- Identity: a call ID is not a buyer ID. A phone call is matched to an existing buyer by the
  caller's number (caller ID). On a web call, or when a different number is given, the buyer
  is recognised only when the number they give *and* their name match an existing record;
  until then nothing from that record is revealed. A recognised buyer's in-call record is
  merged into the existing one (and kept, marked merged, for the audit trail)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.models import (
    BuyerRequirement,
    Call,
    FollowUp,
    Lead,
    LeadEvent,
    LeadProperty,
    Notification,
    SiteVisit,
    TransferEvent,
)
from app.parsing import parse_int  # noqa: F401  (re-exported for tools)
from app.settings import get_settings

CORE_KEYS = {"location", "budget", "bedrooms", "property_type", "purpose"}
MULTI_VALUE_KEYS = {"amenity", "other", "workplace", "transport"}  # several may be active


# ---------------------------------------------------------------- phone numbers


def phone_key(phone: str | None) -> str | None:
    """The comparable part of a phone number: its last ten digits."""
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:] if len(digits) >= 7 else None


def clean_phone(phone: Any) -> str | None:
    raw = re.sub(r"[^\d+]", "", str(phone or ""))
    return raw[:20] if phone_key(raw) else None


def _phone_sql_key() -> Any:
    return func.right(func.regexp_replace(Lead.phone, r"\D", "", "g"), 10)


async def by_phone(
    db: AsyncSession, phone: str | None, *, exclude: uuid.UUID | None = None
) -> list[Lead]:
    """Every live record with this number, most trustworthy first: identity verified, then
    first seen on a phone call (caller ID), then the oldest. A number someone merely claimed
    on a web call never outranks its owner's record."""
    key = phone_key(phone)
    if key is None:
        return []
    q = select(Lead).where(_phone_sql_key() == key, Lead.merged_into_id.is_(None))
    if exclude:
        q = q.where(Lead.id != exclude)
    rows = list(await db.scalars(q.limit(20)))
    rows.sort(
        key=lambda x: (
            x.identity_verified_at is None,
            x.source != "phone_call",
            x.created_at,
        )
    )
    return rows


async def find_by_phone(
    db: AsyncSession, phone: str | None, *, exclude: uuid.UUID | None = None
) -> Lead | None:
    rows = await by_phone(db, phone, exclude=exclude)
    return rows[0] if rows else None


async def resolve(db: AsyncSession, lead: Lead | None) -> Lead | None:
    """Follow merge pointers to the record that is still in use."""
    seen = 0
    while lead is not None and lead.merged_into_id and seen < 5:
        lead = await db.get(Lead, lead.merged_into_id)
        seen += 1
    return lead


# ---------------------------------------------------------------- requirements


def _norm(v: Any) -> Any:
    return v.strip().lower() if isinstance(v, str) else v


async def active(db: AsyncSession, lead_id: uuid.UUID) -> list[BuyerRequirement]:
    return list(
        await db.scalars(
            select(BuyerRequirement)
            .where(BuyerRequirement.lead_id == lead_id, BuyerRequirement.status == "active")
            .order_by(BuyerRequirement.created_at)
        )
    )


async def history(db: AsyncSession, lead_id: uuid.UUID, limit: int = 200) -> list[BuyerRequirement]:
    return list(
        await db.scalars(
            select(BuyerRequirement)
            .where(BuyerRequirement.lead_id == lead_id)
            .order_by(BuyerRequirement.created_at.desc())
            .limit(limit)
        )
    )


async def save(
    db: AsyncSession,
    lead: Lead,
    key: str,
    value: Any,
    *,
    label: str = "",
    priority: str | None = None,
    source: str = "explicit",
    note: str | None = None,
    call_id: uuid.UUID | None = None,
    actor: str = "ai",
) -> tuple[BuyerRequirement | None, BuyerRequirement | None, str]:
    """Record a requirement. Returns (new row, the row it replaced, what happened):
    "created", "changed" (old one superseded), "unchanged" or "upgraded" (same value, now
    explicit or a different priority)."""
    if key not in vocab.REQUIREMENT_KEYS:
        key = "other"
    if source not in vocab.REQUIREMENT_SOURCES:
        source = "explicit"
    q = select(BuyerRequirement).where(
        BuyerRequirement.lead_id == lead.id,
        BuyerRequirement.key == key,
        BuyerRequirement.status == "active",
    )
    current = list(await db.scalars(q))
    if key in MULTI_VALUE_KEYS:
        current = [r for r in current if _norm(r.value) == _norm(value)]
    old = current[-1] if current else None
    if priority not in vocab.REQUIREMENT_PRIORITIES:
        priority = old.priority if old else "strong"
    if (
        old
        and _norm(old.value) == _norm(value)
        and old.priority == priority
        and (old.source == source or source == "inferred")
    ):
        return old, None, "unchanged"
    row = BuyerRequirement(
        lead_id=lead.id,
        key=key,
        value=value,
        label=(label or describe(key, value))[:300],
        priority=priority,
        source=source,
        note=(note or None) and str(note)[:500],
        call_id=call_id,
        actor=actor,
    )
    db.add(row)
    await db.flush()
    for r in current:
        r.status, r.superseded_by, r.superseded_at = "superseded", row.id, datetime.now(UTC)
    what = (
        "created"
        if old is None
        else ("changed" if _norm(old.value) != _norm(value) else "upgraded")
    )
    return row, old, what


async def withdraw(db: AsyncSession, lead: Lead, key: str, value: Any = None) -> int:
    rows = await active(db, lead.id)
    n = 0
    for r in rows:
        if r.key == key and (value is None or _norm(r.value) == _norm(value)):
            r.status, r.superseded_at = "withdrawn", datetime.now(UTC)
            n += 1
    return n


def describe(key: str, value: Any) -> str:
    v = str(value).strip() if value not in (None, "") else ""
    if key in vocab.PROXIMITY_KEYS:
        place = vocab.PROXIMITY_KEYS[key][0]
        return f"Near a {place}" + (f" ({v})" if v else "")
    names = {
        "possession_by": "Possession by",
        "ready_to_move": "Ready to move in",
        "bedrooms": "Bedrooms",
        "budget": "Budget",
        "location": "Location",
        "property_type": "Property type",
        "purpose": "Purpose",
        "amenity": "Amenity",
        "workplace": "Close to workplace",
        "transport": "Transport",
        "family": "Family needs",
    }
    return (
        f"{names.get(key, key.replace('_', ' ').capitalize())}: {v}" if v else names.get(key, key)
    )


def km_of(value: Any, default: float | None = None) -> float:
    text = str(value or "").lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(km|kilomet|k\.m)", text)
    if m:
        return float(m[1])
    m = re.search(r"(\d+(?:\.\d+)?)\s*(m|metre|meter)s?\b", text)
    if m:
        return float(m[1]) / 1000
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if m and float(m[1]) <= 50:
        return float(m[1])
    return default if default is not None else get_settings().proximity_default_km


MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}


def date_of(value: Any, today: date | None = None) -> date | None:
    """'December 2027', 'by 2028', 'within 12 months', '2027-06' -> a last acceptable date."""
    today = today or date.today()
    text = str(value or "").lower()
    m = re.search(r"(\d{4})-(\d{1,2})", text)
    if m:
        return _month_end(int(m[1]), int(m[2]))
    year = re.search(r"\b(20\d{2})\b", text)
    month = next((n for k, n in MONTHS.items() if re.search(rf"\b{k}", text)), None)
    if year:
        return _month_end(int(year[1]), month or 12)
    n = parse_int(text)
    if n and "year" in text:
        return _month_end(today.year + n, today.month)
    if n and "month" in text:
        total = today.month + n
        return _month_end(today.year + (total - 1) // 12, (total - 1) % 12 + 1)
    return None


def _month_end(y: int, m: int) -> date:
    m = max(1, min(12, m))
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


@dataclass
class Criteria:
    """What the matching engine needs from the active requirements."""

    mandatory: set[str] = field(default_factory=set)  # core keys that must not be relaxed
    proximity: list[tuple[str, float, str]] = field(default_factory=list)  # key, km, priority
    possession_by: date | None = None
    possession_priority: str | None = None
    ready_to_move: str | None = None  # priority, if required


def criteria(rows: list[BuyerRequirement]) -> Criteria:
    c = Criteria()
    for r in rows:
        if r.key in CORE_KEYS and r.priority == "mandatory":
            c.mandatory.add(r.key)
        elif r.key in vocab.PROXIMITY_KEYS:
            c.proximity.append((r.key, km_of(r.value), r.priority))
        elif r.key == "possession_by":
            c.possession_by, c.possession_priority = date_of(r.value), r.priority
        elif r.key == "ready_to_move" and str(r.value).lower() not in ("false", "no", "0"):
            c.ready_to_move = r.priority
    return c


def as_dict(r: BuyerRequirement) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "key": r.key,
        "value": r.value,
        "label": r.label,
        "priority": r.priority,
        "source": r.source,
        "status": r.status,
        "note": r.note,
        "actor": r.actor,
        "created_at": r.created_at.isoformat(),
        "superseded_at": r.superseded_at.isoformat() if r.superseded_at else None,
    }


def spoken(rows: list[BuyerRequirement]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in rows:
        text = r.label + (
            " (inferred: confirm before relying on it)" if r.source == "inferred" else ""
        )
        out.setdefault(r.priority, []).append(text)
    return out


# ---------------------------------------------------------------- identity


def names_match(stored: str | None, given: str | None) -> bool:
    a = re.findall(r"[a-z]+", (stored or "").lower())
    b = re.findall(r"[a-z]+", (given or "").lower())
    return bool(a and b and a[0] == b[0])


async def merge(db: AsyncSession, source: Lead, target: Lead) -> None:
    """Move everything recorded on `source` (this call's record) onto `target` (the
    returning buyer). Newer statements from this call win; nothing is deleted."""
    if source.id == target.id:
        return
    sid, tid = source.id, target.id
    for model in (LeadEvent, FollowUp, SiteVisit, TransferEvent, Notification):
        await db.execute(update(model).where(model.lead_id == sid).values(lead_id=tid))
    await db.execute(update(Call).where(Call.lead_id == sid).values(lead_id=tid))
    for lp in list(await db.scalars(select(LeadProperty).where(LeadProperty.lead_id == sid))):
        exists = await db.get(LeadProperty, (tid, lp.property_id, lp.relation))
        if exists is None:
            db.add(
                LeadProperty(
                    lead_id=tid,
                    property_id=lp.property_id,
                    relation=lp.relation,
                    reason=lp.reason,
                    created_at=lp.created_at,
                )
            )
        await db.delete(lp)
    # Requirements: this call's statements are newer, so they supersede the target's.
    new_rows = await active(db, sid)
    await db.execute(
        update(BuyerRequirement).where(BuyerRequirement.lead_id == sid).values(lead_id=tid)
    )
    for r in new_rows:
        older = [
            o
            for o in await active(db, tid)
            if o.key == r.key
            and o.id != r.id
            and o.created_at <= r.created_at
            and (r.key not in MULTI_VALUE_KEYS or _norm(o.value) == _norm(r.value))
        ]
        for o in older:
            o.status, o.superseded_by, o.superseded_at = "superseded", r.id, datetime.now(UTC)
    # Snapshot preferences: copy what this call learned over the stored ones.
    sp, tp = source.preferences, target.preferences
    if sp is not None and tp is not None:
        for col in sp.__table__.columns.keys():  # noqa: SIM118
            if col in ("lead_id", "updated_at"):
                continue
            v = getattr(sp, col)
            if v not in (None, [], ""):
                setattr(tp, col, v)
    for attr in ("full_name", "email"):
        if getattr(source, attr) and not getattr(target, attr):
            setattr(target, attr, getattr(source, attr))
    source.merged_into_id = tid
    source.phone = None  # the number now belongs to the target record
    await db.flush()


async def recall(db: AsyncSession, lead: Lead) -> dict[str, Any]:
    """Earlier contact with this buyer, for a returning-buyer greeting."""
    calls = await db.scalar(select(func.count()).select_from(Call).where(Call.lead_id == lead.id))
    return {
        "previous_calls": max(0, (calls or 0) - 1),
        "known_since": lead.created_at.date().isoformat(),
    }


async def assign_phone(
    db: AsyncSession, lead: Lead, phone: Any, name: str | None, *, call: Call | None = None
) -> tuple[Lead, str]:
    """The one rule for a phone number given on a call. Returns (the lead to use, outcome):

    - "saved": no other buyer has it, so it is stored on this record;
    - "recognised": another record has it AND the name matches, so this call's record is
      merged into it (a returning buyer, identified by phone + name);
    - "not_verified": another record has it but the name does not match (or no name was
      given). The number is kept on this record so the team can call back, but nothing is
      merged or revealed;
    - "invalid": not a usable number."""
    clean = clean_phone(phone)
    if clean is None:
        return lead, "invalid"
    if phone_key(lead.phone) == phone_key(clean):
        return lead, "saved"
    others = await by_phone(db, clean, exclude=lead.id)
    if not others:
        lead.phone = clean
        return lead, "saved"
    other = next((o for o in others if names_match(o.full_name, name or lead.full_name)), None)
    if other is not None:
        await merge(db, lead, other)
        other.identity_method = "phone+name"
        other.identity_verified_at = datetime.now(UTC)
        if call is not None:
            call.lead_id = other.id
        return other, "recognised"
    lead.phone = clean
    return lead, "not_verified"
