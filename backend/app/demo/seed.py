"""Demo data: roles, sign-ins, FAQs, the 1,182 fictional properties (through the real importer)
and a realistic CRM history (leads, calls, summaries, visits, follow-ups).

    python -m app.demo.seed --auto     # on every start: roles + admin; demo data if empty
    python -m app.demo.seed --reset    # delete demo records and load them again

A reset only deletes rows marked data_source = "demo": client data is never touched."""

from __future__ import annotations

import asyncio
import logging
import random
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.auth import hash_password
from app.crm import service as crm
from app.db import sessionmaker
from app.imports import service as importer
from app.models import (
    BuyerPreferences,
    Call,
    Developer,
    FollowUp,
    ImportBatch,
    Lead,
    LeadEvent,
    Project,
    Property,
    Role,
    Setting,
    SiteVisit,
    TeamMember,
    ToolCall,
    VisitSlot,
)
from app.properties import engine
from app.settings import get_settings
from app.vapi.gateway import write_summary
from app.visits import service as visits

log = logging.getLogger("estara.seed")

TEAM = [  # fictional people
    ("manager@estara-demo.com", "Meera Kapoor", "manager", "Head of Sales", []),
    (
        "agent@estara-demo.com",
        "Arjun Sen",
        "agent",
        "Sales consultant",
        ["Kolkata", "Howrah", "Bhubaneswar"],
    ),
    (
        "fatima@estara-demo.com",
        "Fatima Rahman",
        "agent",
        "Senior consultant, UAE",
        ["Dubai", "Abu Dhabi"],
    ),
    (
        "oliver@estara-demo.com",
        "Oliver Grant",
        "agent",
        "Consultant, UK and Europe",
        ["London", "Manchester", "Birmingham", "Lisbon"],
    ),
    (
        "daniel@estara-demo.com",
        "Daniel Brooks",
        "agent",
        "Consultant, North America",
        ["New York", "Houston", "Los Angeles", "Chicago", "Toronto", "Vancouver"],
    ),
    (
        "ananya@estara-demo.com",
        "Ananya Rao",
        "agent",
        "Consultant, South India",
        ["Bengaluru", "Hyderabad", "Chennai", "Kochi", "Pune"],
    ),
    (
        "rohan@estara-demo.com",
        "Rohan Malhotra",
        "agent",
        "Consultant, North and West India",
        [
            "Delhi",
            "Gurgaon",
            "Noida",
            "Greater Noida",
            "Mumbai",
            "Thane",
            "Navi Mumbai",
            "Jaipur",
            "Chandigarh",
            "Lucknow",
            "Ahmedabad",
        ],
    ),
    (
        "lin@estara-demo.com",
        "Lin Tan",
        "agent",
        "Consultant, Asia-Pacific",
        ["Singapore", "Sydney"],
    ),
]

FAQS = [
    {
        "q": "What documents do I need to book a property?",
        "keywords": ["documents", "book", "booking", "kyc", "id"],
        "a": "For a booking the team asks for photo ID, address proof and a booking form. The "
        "exact list depends on the country; the team confirms it before any payment.",
    },
    {
        "q": "How does the booking process work?",
        "keywords": ["process", "booking", "steps"],
        "a": "Visit the property, choose a unit, and the team holds it with a booking form. "
        "Payment terms are confirmed in writing by the team; nothing is charged on a call.",
    },
    {
        "q": "Do you help with home loans?",
        "keywords": ["loan", "mortgage", "finance", "bank"],
        "a": "The team can introduce you to lending partners. Loan approval and rates are decided "
        "by the lender, never by Estara Realty.",
    },
    {
        "q": "How long does a site visit take?",
        "keywords": ["visit", "long", "duration", "tour"],
        "a": "A site visit usually takes about an hour, including the show unit and amenities.",
    },
    {
        "q": "Can I bring my family to the site visit?",
        "keywords": ["family", "bring", "visit"],
        "a": "Yes, family members are welcome on every visit.",
    },
    {
        "q": "Are the properties on this demo real?",
        "keywords": ["real", "demo", "fictional"],
        "a": "No. This is a demonstration: every property, developer and price is fictional.",
    },
    {
        "q": "What are your office hours?",
        "keywords": ["hours", "open", "office", "time"],
        "a": "The sales team works Monday to Saturday, 9 AM to 7 PM local time.",
    },
    {
        "q": "Is there a brokerage fee?",
        "keywords": ["brokerage", "fee", "commission", "charges"],
        "a": "Fees depend on the property and country; the team confirms them in writing before "
        "you decide.",
    },
    {
        "q": "Can I buy from abroad as an NRI or foreign buyer?",
        "keywords": ["nri", "abroad", "foreign", "overseas"],
        "a": "Many buyers purchase from abroad. Rules differ by country; the team shares the "
        "requirements and can arrange a video walkthrough.",
    },
]


def dataset_dir() -> Path:
    s = get_settings()
    if s.dataset_dir:
        return Path(s.dataset_dir)
    return Path(__file__).resolve().parents[3] / "dataset" / "ESTARA_DEMO_DATA"


async def ensure_roles(db: AsyncSession) -> None:
    for name, (label, perms) in vocab.ROLES.items():
        role = await db.get(Role, name)
        if role is None:
            db.add(Role(name=name, label=label, permissions=perms))
        else:
            role.label, role.permissions = label, perms
    await db.flush()


async def ensure_people(db: AsyncSession) -> list[str]:
    s = get_settings()
    notes = []
    admin_pw = s.seed_admin_password.get_secret_value() if s.seed_admin_password else None
    if admin_pw is None and s.environment != "production":
        admin_pw = s.demo_password.get_secret_value()
    admin = await db.scalar(select(TeamMember).where(TeamMember.email == s.seed_admin_email))
    if admin is None and admin_pw:
        db.add(
            TeamMember(
                email=s.seed_admin_email.lower(),
                full_name="Estara Owner",
                role="admin",
                title="Owner",
                password_hash=hash_password(admin_pw),
            )
        )
        notes.append(f"admin {s.seed_admin_email} created")
    elif admin is None:
        notes.append("SEED_ADMIN_PASSWORD is not set: no admin sign-in created")
    if s.demo_mode:
        demo_hash = hash_password(s.demo_password.get_secret_value())
        for email, name, role, title, cities in TEAM:
            m = await db.scalar(select(TeamMember).where(TeamMember.email == email))
            if m is None:
                db.add(
                    TeamMember(
                        email=email,
                        full_name=name,
                        role=role,
                        title=title,
                        cities=cities,
                        password_hash=demo_hash,
                        is_demo=True,
                    )
                )
            else:  # a visitor may have changed things: put them back
                m.password_hash, m.role, m.active, m.cities = demo_hash, role, True, cities
    await db.flush()
    return notes


async def ensure_settings(db: AsyncSession) -> None:
    if await db.get(Setting, "faqs") is None:
        db.add(Setting(key="faqs", value=FAQS))
    if await db.get(Setting, "visit_rules") is None:
        db.add(
            Setting(
                key="visit_rules",
                value={
                    "days": "Monday to Saturday",
                    "times": ["10:00", "12:00", "15:00", "17:00"],
                    "per_slot": visits.CAPACITY,
                },
            )
        )
    await db.flush()


async def import_dataset(db: AsyncSession) -> dict[str, Any]:
    folder = dataset_dir()
    files = sorted(folder.glob("properties_*/*.json"))
    if not files:
        return {"imported": 0, "note": f"no dataset files in {folder}"}
    batch = await importer.preview(
        db, [(f.name, f.read_bytes()) for f in files], user_id=None, data_source="demo"
    )
    if batch.new + batch.updates:
        await importer.start_commit(db, batch)
        await importer.commit(batch.id)
    await db.refresh(batch)
    engine.reset_medians()
    return {
        "imported": batch.created + batch.updated,
        "invalid": batch.invalid,
        "batch": str(batch.id),
    }


# ---------------------------------------------------------------- CRM history

FIRST = [
    "Aarav",
    "Diya",
    "Kabir",
    "Ishita",
    "Rahul",
    "Priyanka",
    "Vikram",
    "Neha",
    "Omar",
    "Layla",
    "James",
    "Sophie",
    "Ethan",
    "Grace",
    "Wei",
    "Mei",
    "Arnav",
    "Sana",
    "Lucas",
    "Amelia",
    "Karan",
    "Riya",
    "Yusuf",
    "Hannah",
    "Nikhil",
    "Tara",
    "Leo",
    "Zara",
    "Dev",
    "Maya",
    "Imran",
    "Chloe",
    "Siddharth",
    "Aisha",
    "Noah",
    "Kavya",
]
LAST = [
    "Sharma",
    "Bose",
    "Iyer",
    "Khan",
    "Patel",
    "Reddy",
    "Mehta",
    "Das",
    "Haddad",
    "Smith",
    "Walker",
    "Chen",
    "Lim",
    "Nair",
    "Fernandes",
    "Gupta",
    "Okafor",
    "Martin",
    "Kapoor",
]
OBJ = [
    ("price", "Feels a little above what I planned"),
    ("location", "Worried about the commute to the office"),
    ("family", "Need to discuss with my spouse first"),
    ("not_ready", "Not ready to decide this month"),
    ("payment_plan", "Wants to know the payment plan options"),
    ("trust", "Has not heard of the developer before"),
    ("investment_returns", "Asked what returns to expect"),
    ("size", "Bedrooms feel small"),
]
SIGNALS = [
    ("visit_interest", "Asked if they can see it this weekend"),
    ("availability", "Asked whether the corner unit is still available"),
    ("possession", "Asked when possession is"),
    ("payment", "Asked about the booking amount"),
    ("decision", "Said the family likes it"),
]


async def seed_crm(db: AsyncSession, n: int = 40) -> int:
    rng = random.Random(7)
    props = list(
        (
            await db.scalars(
                select(Property).where(
                    Property.data_source == "demo",
                    Property.availability.in_(engine.LIVE),
                    Property.listing_type == "sale",
                    Property.project_id.is_not(None),
                )
            )
        ).unique()
    )
    if not props:
        return 0
    now = datetime.now(UTC)
    for _ in range(n):
        anchor = rng.choice(props)
        created = now - timedelta(days=rng.randint(0, 20), hours=rng.randint(0, 20))
        source = rng.choices(
            ["web_call", "phone_call", "simulated_call", "website", "manual"],
            weights=[40, 20, 15, 15, 10],
        )[0]
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        lead = Lead(
            full_name=name,
            phone=f"+1555{rng.randint(1000000, 9999999)}",
            source=source,
            data_source="demo",
            created_at=created,
            last_contact_at=created + timedelta(hours=1),
        )
        budget = anchor.price_amount * Decimal(rng.choice([0.9, 1.0, 1.05, 1.15, 1.3]))
        btype = rng.choice(["preferred", "maximum", "flexible", "fixed"])
        depth = rng.choices(["light", "medium", "full"], weights=[35, 35, 30])[0]
        full, some = depth == "full", depth != "light"
        lead.preferences = BuyerPreferences(
            cities=[anchor.city],
            localities=[anchor.locality] if rng.random() < 0.6 else [],
            property_types=[anchor.property_type] if some or rng.random() < 0.5 else [],
            listing_type="sale",
            bedrooms_min=anchor.bedrooms,
            bedrooms_max=anchor.bedrooms,
            budget_amount=budget.quantize(Decimal("1000")) if some else None,
            budget_currency=anchor.currency,
            budget_type=btype if some else None,
            stretch_pct=10 if btype == "flexible" else None,
            purpose=rng.choice(["family_home", "self_use", "investment", "rental_income"]),
            timeline_months=rng.choice([1, 2, 3, 6])
            if full
            else (rng.choice([9, 12, 24, None]) if some else None),
            financing=rng.choice(["own_funds", "loan_approved"])
            if full
            else (rng.choice(["loan_needed", "undecided", None]) if some else None),
            decision_makers=rng.choice([None, "spouse", "parents"]) if some else None,
            decision_makers_involved=full and rng.random() < 0.6,
            site_visit_interest=full or (some and rng.random() < 0.3),
        )
        db.add(lead)
        await db.flush()
        channel = {"phone_call": "phone", "simulated_call": "simulated"}.get(source, "web")
        call = None
        if source in ("web_call", "phone_call", "simulated_call"):
            call = Call(
                vapi_call_id=f"demo-{uuid.uuid4()}",
                lead_id=lead.id,
                channel=channel,
                status="ended",
                started_at=created,
                ended_at=created + timedelta(seconds=rng.randint(120, 290)),
                ended_reason="customer-ended-call",
                data_source="demo",
                cost_usd=Decimal(str(round(rng.uniform(0.2, 0.45), 2)))
                if channel != "simulated"
                else None,
            )
            call.duration_seconds = int((call.ended_at - call.started_at).total_seconds())
            call.transcript = (
                f"Priya: Hi, this is Priya, an AI assistant with Estara Realty.\n"
                f"Caller: Hi, I'm {name.split()[0]}. I'm looking for a "
                f"{vocab.TYPE_LABELS[anchor.property_type].lower()} in "
                f"{anchor.locality or anchor.city}.\n"
                "Priya: Happy to help. What budget do you have in mind?\n"
                "(demo transcript, fictional)"
            )
            db.add(call)
            await db.flush()
            for j, (tool, args) in enumerate(
                [
                    ("get_buyer_profile", {}),
                    (
                        "update_buyer_profile",
                        {"city": anchor.city, "budget": f"{int(budget):,} {anchor.currency}"},
                    ),
                    ("recommend_properties", {}),
                ]
            ):
                db.add(
                    ToolCall(
                        vapi_call_id=call.vapi_call_id,
                        tool_call_id=f"demo-{j}",
                        tool_name=tool,
                        arguments=args,
                        result={"status": "ok"},
                        ok=True,
                        duration_ms=rng.randint(60, 420),
                        created_at=created + timedelta(seconds=10 + 20 * j),
                    )
                )
        rec = await engine.recommend(db, crm.buyer_of(lead), data_source="demo")
        for r in rec["results"][:3]:
            await crm.link_property(
                db,
                lead,
                uuid.UUID(r["id"]),
                "recommended",
                f"{r['label']}: {'; '.join(r['why_it_fits'][:2])}",
            )
        statuses = ["contacted", "qualified", "property_recommended"]
        lead.status = rng.choice(statuses)
        for _ in range(rng.randint(0, 2)):
            cat, detail = rng.choice(OBJ)
            db.add(
                LeadEvent(
                    lead_id=lead.id,
                    kind="objection",
                    category=cat,
                    detail=detail,
                    actor="ai",
                    created_at=created + timedelta(minutes=2),
                    call_id=call.id if call else None,
                )
            )
        for _ in range(rng.randint(0, 2)):
            cat, detail = rng.choice(SIGNALS)
            db.add(
                LeadEvent(
                    lead_id=lead.id,
                    kind="buying_signal",
                    category=cat,
                    detail=detail,
                    actor="ai",
                    created_at=created + timedelta(minutes=3),
                    call_id=call.id if call else None,
                )
            )
        await crm.assign(db, lead, city=anchor.city)
        roll = rng.random()
        if roll < 0.35 and rec["results"] and depth != "light":
            prop = await db.get(Property, uuid.UUID(rec["results"][0]["id"]))
            slots = await visits.open_slots(db, prop.project, limit=40)
            if slots:
                v = await visits.book(
                    db, lead, prop, rng.choice(slots).id, actor="ai", data_source="demo"
                )
                v.status = rng.choice(["requested", "confirmed", "confirmed"])
        elif roll < 0.5:
            past = created + timedelta(days=2)
            if past < now and anchor.project_id:
                v = SiteVisit(
                    lead_id=lead.id,
                    property_id=anchor.id,
                    project_id=anchor.project_id,
                    scheduled_at=past,
                    status=rng.choice(["completed", "completed", "no_show"]),
                    assigned_to=lead.assigned_to,
                    created_by="ai",
                    data_source="demo",
                )
                db.add(v)
                lead.status = "site_visit_completed" if v.status == "completed" else "follow_up"
                if rng.random() < 0.4 and v.status == "completed":
                    lead.status = rng.choice(["negotiation", "converted", "lost"])
        elif roll < 0.75:
            await crm.add_follow_up(
                db,
                lead,
                rng.choice(["callback", "send_details", "send_shortlist", "follow_up"]),
                preferred_time=rng.choice(
                    ["tomorrow evening", "after 6 pm", "Saturday morning", None]
                ),
                due_at=now + timedelta(hours=rng.randint(-20, 60)),
            )
            lead.status = "follow_up"
        await crm.rescore(db, lead)
        lead.next_action = {
            "follow_up": "Follow up as agreed",
            "site_visit_scheduled": "Confirm the site visit",
        }.get(lead.status)
        if call:
            await db.flush()
            await write_summary(db, call)
        for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead.id)):
            if e.created_at > created + timedelta(hours=1):
                e.created_at = created + timedelta(minutes=rng.randint(1, 50))
        lead.updated_at = created + timedelta(hours=rng.randint(1, 30))
        await db.flush()
    return n


# ---------------------------------------------------------------- entry points


async def seed_all(db: AsyncSession, *, crm_history: bool = True) -> dict[str, Any]:
    await ensure_roles(db)
    notes = await ensure_people(db)
    await ensure_settings(db)
    await db.commit()
    out: dict[str, Any] = {"notes": notes}
    if get_settings().demo_mode:
        if not await db.scalar(
            select(func.count()).select_from(Property).where(Property.data_source == "demo")
        ):
            out["dataset"] = await import_dataset(db)
        if crm_history and not await db.scalar(
            select(func.count()).select_from(Lead).where(Lead.data_source == "demo")
        ):
            out["leads"] = await seed_crm(db)
            await db.commit()
    return out


async def delete_demo(db: AsyncSession) -> None:
    demo_calls = select(Call.vapi_call_id).where(Call.data_source == "demo")
    await db.execute(delete(ToolCall).where(ToolCall.vapi_call_id.in_(demo_calls)))
    await db.execute(delete(Call).where(Call.data_source == "demo"))
    await db.execute(delete(Lead).where(Lead.data_source == "demo"))
    await db.execute(delete(SiteVisit).where(SiteVisit.data_source == "demo"))
    await db.execute(delete(FollowUp).where(FollowUp.lead_id.not_in(select(Lead.id))))
    await db.execute(
        delete(VisitSlot).where(
            VisitSlot.id.not_in(select(SiteVisit.slot_id).where(SiteVisit.slot_id.is_not(None)))
        )
    )
    await db.execute(
        update(VisitSlot).values(
            booked=select(func.count())
            .where(
                SiteVisit.slot_id == VisitSlot.id, SiteVisit.status.not_in(["cancelled", "no_show"])
            )
            .scalar_subquery()
        )
    )
    await db.execute(delete(Property).where(Property.data_source == "demo"))
    await db.execute(
        delete(Project).where(
            Project.data_source == "demo",
            Project.id.not_in(select(Property.project_id).where(Property.project_id.is_not(None))),
        )
    )
    await db.execute(
        delete(Developer).where(
            Developer.data_source == "demo", Developer.id.not_in(select(Project.developer_id))
        )
    )
    await db.execute(delete(ImportBatch).where(ImportBatch.data_source == "demo"))
    await db.execute(delete(Setting).where(Setting.key == "voice_paused_until"))
    await db.commit()


async def reset_demo() -> dict[str, Any]:
    async with sessionmaker()() as db:
        await delete_demo(db)
        out = await seed_all(db)
        engine.reset_medians()
        return {"ok": True, **out}


async def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    async with sessionmaker()() as db:
        if "--reset" in argv:
            out = await reset_demo()
        else:
            out = await seed_all(db)
    print(f"[seed] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
