"""The call summary for the human agent, built from what the backend recorded during the call
(never invented). Vapi's own analysis, when present, is stored beside it."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.crm import service as crm
from app.models import Call, FollowUp, Lead, LeadEvent, LeadProperty, SiteVisit
from app.visits.service import label


async def build(db: AsyncSession, call: Call) -> tuple[str, dict[str, Any]]:
    if call.lead_id is None:
        return "No caller details were captured on this call.", {}
    lead = await db.get(Lead, call.lead_id)
    profile = crm.profile_text(lead)
    events = list(
        await db.scalars(
            select(LeadEvent)
            .where(LeadEvent.lead_id == lead.id, LeadEvent.created_at >= call.started_at)
            .order_by(LeadEvent.created_at)
        )
    )
    links = list(await db.scalars(select(LeadProperty).where(LeadProperty.lead_id == lead.id)))
    visits = list(
        await db.scalars(
            select(SiteVisit).where(
                SiteVisit.lead_id == lead.id, SiteVisit.created_at >= call.started_at
            )
        )
    )
    tasks = list(
        await db.scalars(
            select(FollowUp).where(
                FollowUp.lead_id == lead.id, FollowUp.created_at >= call.started_at
            )
        )
    )

    def names(rel: str) -> list[str]:
        return sorted({lp.property.name for lp in links if lp.relation == rel})

    objections = [f"{e.category}: {e.detail}" for e in events if e.kind == "objection"]
    signals = [f"{e.category}: {e.detail}" for e in events if e.kind == "buying_signal"]
    next_steps = [
        f"Site visit {v.status}: {v.property.name if v.property else ''}, "
        f"{label(v.scheduled_at, v.property.city if v.property else None)}"
        for v in visits
    ]
    next_steps += [
        f"{t.kind.replace('_', ' ').capitalize()}"
        + (f" ({t.preferred_time})" if t.preferred_time else "")
        for t in tasks
    ]
    structured = {
        "customer_profile": {
            "name": lead.full_name,
            "phone_on_file": bool(lead.phone),
            "buyer_type": profile.get("purpose"),
        },
        "requirements": {
            k: profile.get(k)
            for k in (
                "locations",
                "property_types",
                "bedrooms",
                "budget",
                "purpose",
                "amenities",
                "for",
            )
        },
        "qualification": {
            "temperature": lead.temperature.upper(),
            "score": lead.score,
            "timeline": profile.get("timeline"),
            "financing": profile.get("financing"),
            "reasons": [f"{f['factor']}: {f['reason']}" for f in lead.score_factors],
        },
        "properties": {
            "recommended": names("recommended"),
            "compared": names("compared"),
            "favourites": names("favourite"),
            "viewed": names("viewed"),
        },
        "objections": objections,
        "buying_signals": signals,
        "next_steps": next_steps,
        "status": vocab.STATUS_LABELS.get(lead.status),
    }
    structured["agent_recommendation"] = recommendation(lead, profile, structured)
    who = lead.full_name or "The caller"
    kind = (profile.get("property_types") or "property").lower()
    beds = profile.get("bedrooms")
    wants = (f"a {beds}-bedroom {kind}" if beds and beds != "0" else f"a {kind}") + (
        f" in {profile['locations']}" if profile.get("locations") else ""
    )
    text = (
        f"{who} is looking for {wants}"
        + (f" within {profile['budget']}" if profile.get("budget") else "")
        + ". "
        + f"Temperature {lead.temperature.upper()} (score {lead.score}). "
        + (f"Recommended: {', '.join(names('recommended')[:3])}. " if names("recommended") else "")
        + (
            f"Concerns: {'; '.join(o.split(': ', 1)[-1] for o in objections[:2])}. "
            if objections
            else ""
        )
        + (f"Next: {'; '.join(next_steps[:2])}. " if next_steps else "")
        + structured["agent_recommendation"]
    )
    return text.strip(), structured


def recommendation(lead: Lead, profile: dict[str, Any], s: dict[str, Any]) -> str:
    if s["next_steps"] and any(n.startswith("Site visit") for n in s["next_steps"]):
        return "Recommended action: confirm the site visit with the customer today."
    if any(n.startswith("Callback") for n in s["next_steps"]):
        return "Recommended action: call back at the time the customer asked for."
    if lead.temperature == "hot":
        return "Recommended action: call within the hour and offer a site visit."
    if lead.temperature == "warm":
        return "Recommended action: send the recommended options and follow up in two days."
    missing = [k for k in ("budget", "locations", "timeline") if not profile.get(k)]
    if missing:
        return f"Recommended action: a short call to learn their {' and '.join(missing)}."
    return "Recommended action: add to the nurture list and follow up next week."
