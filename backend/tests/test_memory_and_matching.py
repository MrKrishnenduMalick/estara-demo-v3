"""Buyer memory across calls, identity resolution, requirement history, and matching that
never compromises a mandatory requirement. Everything goes through the real Vapi gateway."""

import itertools
import json
from decimal import Decimal

from conftest import VAPI, vapi_message
from sqlalchemy import select

from app.memory import service as memory
from app.models import BuyerRequirement, Lead, LeadProperty, Property
from app.properties import engine

URL = "/api/vapi/tools"
_seq = itertools.count()


async def tool(
    client,
    call_id: str,
    name: str,
    args: dict,
    *,
    number: str | None = None,
    tid: str | None = None,
) -> dict:  # noqa: ANN001
    body = vapi_message(call_id, (tid or f"{call_id}-{next(_seq)}", name, args), number=number)
    r = await client.post(URL, json=body, headers=VAPI)
    assert r.status_code == 200, r.text
    return json.loads(r.json()["results"][0]["result"])


def codes(out: dict) -> list[str]:
    return [r["property_id"] for r in out.get("results", [])]


async def test_mandatory_hospital_requirement_is_a_hard_filter(client, seeded) -> None:  # noqa: ANN001
    base = {"city": "Kolkata", "bedrooms": 3, "budget": "1.6 crore", "budget_type": "maximum"}
    free = await tool(client, "h0", "recommend_properties", base)
    assert free["status"] == "ok"

    await tool(client, "h1", "update_buyer_profile", base)
    saved = await tool(
        client,
        "h1",
        "save_buyer_requirement",
        {"key": "near_hospital", "value": "within 3 km", "priority": "mandatory"},
    )
    assert saved["status"] == "ok" and saved["priority"] == "mandatory"
    out = await tool(client, "h1", "recommend_properties", {})
    assert out["status"] == "ok", out
    # Only Salt Lake 0033 (hospital 2.7 km, 1.53 crore) meets every must-have.
    assert codes(out) == ["EST-IN-KOL-0033"], out
    first = out["results"][0]
    assert first["mandatory_compliance"]["compliant"] is True
    assert any("hospital" in c and ": pass" in c for c in first["mandatory_compliance"]["checks"])
    # Homes that matched everything else but failed the hospital rule are reported, not offered.
    assert out["excluded"] and all(e["failed"] for e in out["excluded"])
    assert all(e["name"] not in [r["name"] for r in out["results"]] for e in out["excluded"])


async def test_no_compliant_property_is_said_honestly(client, seeded) -> None:  # noqa: ANN001
    await tool(
        client,
        "h2",
        "update_buyer_profile",
        {"city": "Kolkata", "bedrooms": 3, "budget": "1.6 crore", "budget_type": "maximum"},
    )
    await tool(
        client,
        "h2",
        "save_buyer_requirement",
        {"key": "near_hospital", "value": "within 1 km", "priority": "mandatory"},
    )
    widened = await tool(client, "h2", "recommend_properties", {})
    # Bedrooms are only a preference here, so they may be widened (and that is disclosed),
    # but the hospital must-have is never given up.
    if widened["results"]:
        assert widened["relaxed"]
        assert all(r["mandatory_compliance"]["compliant"] for r in widened["results"])
    await tool(
        client,
        "h2",
        "save_buyer_requirement",
        {"key": "bedrooms", "value": "3", "priority": "mandatory"},
    )
    out = await tool(client, "h2", "recommend_properties", {})
    assert out["status"] == "none" and out["results"] == []
    assert "must-have" in out["message"] and out["excluded"]
    search = await tool(client, "h2", "search_properties", {})
    assert search["status"] == "none" and search["excluded"]


async def test_strict_budget_is_never_exceeded(client, seeded) -> None:  # noqa: ANN001
    out = await tool(
        client,
        "b1",
        "recommend_properties",
        {"city": "Kolkata", "budget": "1 crore", "budget_type": "maximum"},
    )
    picks = list(
        await seeded.scalars(select(Property).where(Property.property_code.in_(codes(out))))
    )
    assert picks and all(p.price_amount <= Decimal("10000000") for p in picks)
    assert all("above_stated_budget" not in r for r in out["results"])


async def test_flexible_budget_without_a_ceiling_is_flagged(client, seeded) -> None:  # noqa: ANN001
    b = engine.Buyer(
        cities=["Kolkata"],
        property_types=["flat"],
        bedrooms_min=4,
        bedrooms_max=4,
        budget=Decimal("10000000"),
        currency="INR",
        budget_type="flexible",
        listing_type="sale",
    )
    out = await engine.recommend(seeded, b)
    above = [r for r in out["results"] if r.get("above_stated_budget")]
    assert above and all(r["ceiling_unconfirmed"] for r in above)
    assert "not confirmed" in out["budget_rule"]


async def test_requirement_changes_are_kept_as_history(client, seeded) -> None:  # noqa: ANN001
    await tool(client, "m1", "update_buyer_profile", {"budget": "80 lakh", "city": "Kolkata"})
    out = await tool(client, "m1", "update_buyer_profile", {"budget": "1 crore"})
    assert out["changed_from_before"] and "80" in out["changed_from_before"][0]
    rows = list(
        await seeded.scalars(
            select(BuyerRequirement)
            .where(BuyerRequirement.key == "budget")
            .order_by(BuyerRequirement.created_at)
        )
    )
    assert [r.status for r in rows] == ["superseded", "active"]
    assert rows[0].superseded_by == rows[1].id


async def test_inferred_requirements_are_marked(client, seeded) -> None:  # noqa: ANN001
    out = await tool(
        client,
        "m2",
        "save_buyer_requirement",
        {"key": "near_school", "value": "within 2 km", "priority": "strong", "source": "inferred"},
    )
    assert "confirm" in out["instruction"]
    profile = await tool(client, "m2", "get_buyer_profile", {})
    assert any("inferred" in x for x in profile["requirements"]["strong"])


async def test_returning_phone_caller_is_remembered(client, seeded) -> None:  # noqa: ANN001
    number = "+919830000111"
    await tool(
        client,
        "call-a",
        "update_buyer_profile",
        {"name": "Ravi Sen", "budget": "80 lakh", "bedrooms": 3, "city": "Kolkata"},
        number=number,
    )
    await tool(
        client,
        "call-a",
        "save_buyer_requirement",
        {"key": "near_hospital", "value": "within 5 km", "priority": "mandatory"},
        number=number,
    )
    second = await tool(client, "call-b", "get_buyer_profile", {}, number=number)
    assert second["returning_buyer"] is True and second["identity"] == "verified"
    assert "80" in second["profile"]["budget"] and second["profile"]["bedrooms"] == "3"
    assert any("hospital" in x for x in second["requirements"]["mandatory"])
    assert "budget" not in second["still_unknown"]
    assert await seeded.scalar(select(Lead.id).where(Lead.merged_into_id.is_(None))) is not None


async def test_web_caller_is_recognised_only_with_matching_name(client, seeded) -> None:  # noqa: ANN001
    await tool(
        client,
        "p1",
        "update_buyer_profile",
        {"name": "Meera Das", "budget": "1.2 crore", "city": "Kolkata"},
        number="+919830000222",
    )
    # A web caller gives the same number but a different name: nothing is revealed.
    wrong = await tool(client, "w1", "identify_buyer", {"phone": "98300 00222", "name": "Arjun"})
    assert wrong["identity"] == "not_verified" and "profile" not in wrong
    # A web caller with the right name is recognised and the records are merged.
    await tool(client, "w2", "update_buyer_profile", {"bedrooms": 2})
    right = await tool(
        client, "w2", "identify_buyer", {"phone": "+91 98300 00222", "name": "meera"}
    )
    assert right["identity"] == "verified" and right["welcome_back"] == "Meera Das"
    assert "1.2" in right["profile"]["budget"] and right["profile"]["bedrooms"] == "2"
    leads = list(await seeded.scalars(select(Lead)))
    merged = [x for x in leads if x.merged_into_id]
    assert len(merged) == 1  # the web call's record is kept, pointing at Meera's
    after = await tool(client, "w2", "get_buyer_profile", {})
    assert after["profile"]["name"] == "Meera Das"


async def test_someone_elses_number_is_never_merged_or_revealed(client, seeded) -> None:  # noqa: ANN001
    await tool(
        client,
        "o1",
        "update_buyer_profile",
        {"name": "Owner", "budget": "2 crore"},
        number="+919830000333",
    )
    out = await tool(
        client, "o2", "update_buyer_profile", {"name": "Stranger", "phone": "+919830000333"}
    )
    # Kept so the team can call back, but under another name: no merge, nothing revealed.
    assert "earlier enquiry under another name" in out["identity_check"]
    assert "budget" not in out["profile"]
    assert await seeded.scalar(select(Lead.id).where(Lead.merged_into_id.is_not(None))) is None
    # Same number with the matching name in the same breath: recognised.
    out = await tool(
        client, "o3", "update_buyer_profile", {"name": "Owner", "phone": "+91 98300 00333"}
    )
    assert "recognised" in out["identity_check"] and "2" in out["profile"]["budget"]


async def test_rejected_property_is_not_suggested_again(client, seeded) -> None:  # noqa: ANN001
    args = {"city": "Kolkata", "bedrooms": 3, "budget": "1.6 crore", "budget_type": "maximum"}
    first = await tool(client, "r1", "recommend_properties", args)
    top = first["results"][0]["property_id"]
    out = await tool(
        client,
        "r1",
        "record_insight",
        {"kind": "rejected", "property_id": top, "detail": "too far from work"},
    )
    assert out["status"] == "ok"
    again = await tool(client, "r1", "recommend_properties", {})
    assert top not in codes(again)
    link = await seeded.scalar(select(LeadProperty).where(LeadProperty.relation == "rejected"))
    assert link.reason == "too far from work"


def test_parsers() -> None:
    assert memory.km_of("within 3 km") == 3 and memory.km_of("500 metres") == 0.5
    assert memory.date_of("December 2027").isoformat() == "2027-12-31"
    assert memory.phone_key("+91 98300-00222") == "9830000222"
    assert memory.names_match("Meera Das", "meera") and not memory.names_match("Meera", "Arjun")
