"""The 15 conversation scenarios from the requirements, scripted at the tool level: each test
sends the tool calls a Vapi assistant would make, in order, through the real gateway and
database, and checks what the assistant would be given to say.

The language model is NOT in the loop here. These tests prove the backend gives correct,
evidence-based, fail-closed answers; how naturally the assistant phrases them (and whether it
calls the right tool) can only be checked on a live Vapi call."""

import itertools
import json

from conftest import MANAGER, VAPI, login, vapi_message
from sqlalchemy import select

from app.models import Call, CallSummary, FollowUp, Lead, SiteVisit

URL = "/api/vapi/tools"
_seq = itertools.count()


async def say(
    client,
    call: str,
    name: str,
    args: dict | None = None,  # noqa: ANN001
    number: str | None = None,
) -> dict:
    body = vapi_message(call, (f"{call}-{next(_seq)}", name, args or {}), number=number)
    r = await client.post(URL, json=body, headers=VAPI)
    assert r.status_code == 200, r.text
    return json.loads(r.json()["results"][0]["result"])


async def test_01_first_time_buyer(client, seeded) -> None:  # noqa: ANN001
    p = await say(client, "s1", "get_buyer_profile")
    assert p["returning_buyer"] is False and "budget" in p["still_unknown"]
    await say(
        client,
        "s1",
        "update_buyer_profile",
        {
            "purpose": "family_home",
            "city": "Kolkata",
            "bedrooms": 3,
            "budget": "1.6 crore",
            "budget_type": "preferred",
        },
    )
    rec = await say(client, "s1", "recommend_properties")
    first = rec["results"][0]
    assert first["why_it_fits"] and first["limitation"]  # reasons, not "it's good"


async def test_02_strict_budget(client, seeded) -> None:  # noqa: ANN001
    rec = await say(
        client,
        "s2",
        "recommend_properties",
        {"city": "Kolkata", "budget": "90 lakh", "budget_type": "maximum"},
    )
    for r in rec["results"]:
        assert r["mandatory_compliance"]["compliant"] and "above_stated_budget" not in r


async def test_03_flexible_budget_with_a_ceiling(client, seeded) -> None:  # noqa: ANN001
    await say(
        client,
        "s3",
        "update_buyer_profile",
        {
            "city": "Kolkata",
            "bedrooms": 4,
            "property_type": "flat",
            "budget": "1 crore",
            "budget_type": "flexible",
            "stretch_percent": 10,
        },
    )
    rec = await say(client, "s3", "recommend_properties")
    assert "10%" in rec["budget_rule"]
    assert all(not r.get("ceiling_unconfirmed") for r in rec["results"])


async def test_04_buyer_needs_a_nearby_hospital(client, seeded) -> None:  # noqa: ANN001
    await say(
        client,
        "s4",
        "update_buyer_profile",
        {"city": "Kolkata", "bedrooms": 3, "budget": "1.6 crore", "budget_type": "maximum"},
    )
    await say(
        client,
        "s4",
        "save_buyer_requirement",
        {
            "key": "near_hospital",
            "value": "within 3 km",
            "priority": "mandatory",
            "note": "parents live with me",
        },
    )
    rec = await say(client, "s4", "recommend_properties")
    assert [r["property_id"] for r in rec["results"]] == ["EST-IN-KOL-0033"]


async def test_05_comparing_two_properties_by_reference(client, seeded) -> None:  # noqa: ANN001
    rec = await say(
        client,
        "s5",
        "recommend_properties",
        {"city": "Kolkata", "budget": "1.6 crore", "budget_type": "maximum"},
    )
    first, second = rec["results"][0], rec["results"][1]
    # "Compare the first one with the second one": the assistant passes the spoken names.
    cmp = await say(
        client, "s5", "compare_properties", {"property_ids": [first["name"], second["property_id"]]}
    )
    assert cmp["status"] == "ok" and len(cmp["properties"]) == 2
    detail = await say(client, "s5", "get_property_details", {"property_id": second["name"]})
    assert detail["property_id"] == second["property_id"]


async def test_06_unexpected_question(client, seeded) -> None:  # noqa: ANN001
    out = await say(
        client,
        "s6",
        "search_verified_knowledge",
        {"question": "Do you allow pets like a parrot in the clubhouse?"},
    )
    assert out["status"] == "not_found" and "incorrect" in out["say"]
    strat = await say(
        client,
        "s6",
        "sales_intelligence",
        {"utterance": "Honestly why should I trust a builder I have never heard of"},
    )
    assert strat["status"] in ("ok", "clarify", "no_match") or "instruction" in strat


async def test_07_buyer_changes_requirements(client, seeded) -> None:  # noqa: ANN001
    await say(
        client,
        "s7",
        "update_buyer_profile",
        {"city": "Kolkata", "budget": "80 lakh", "budget_type": "maximum"},
    )
    out = await say(client, "s7", "update_buyer_profile", {"budget": "1.2 crore"})
    assert out["changed_from_before"]
    rec = await say(client, "s7", "recommend_properties")
    assert "1.2" in rec["cap_text"]


async def test_08_returning_buyer(client, seeded) -> None:  # noqa: ANN001
    n = "+919830007777"
    await say(
        client,
        "s8a",
        "update_buyer_profile",
        {"name": "Ira", "budget": "80 lakh", "bedrooms": 3, "city": "Kolkata"},
        number=n,
    )
    again = await say(client, "s8b", "get_buyer_profile", number=n)
    assert again["returning_buyer"] and again["profile"]["bedrooms"] == "3"
    assert "budget" not in again["still_unknown"] and "name" not in again["still_unknown"]


async def test_09_refers_to_an_earlier_conversation(client, seeded) -> None:  # noqa: ANN001
    n = "+919830008888"
    rec = await say(
        client, "s9a", "recommend_properties", {"city": "Kolkata", "budget": "1.6 crore"}, number=n
    )
    name = rec["results"][0]["name"]
    later = await say(client, "s9b", "get_buyer_profile", number=n)
    assert name.split(",")[0].split(" unit")[0] in " ".join(later["recommended"])
    detail = await say(client, "s9b", "get_property_details", {"property_id": name}, number=n)
    assert detail["status"] == "ok"  # facts are looked up again, not recalled


async def test_10_challenging_an_earlier_wrong_answer(client, seeded) -> None:  # noqa: ANN001
    db = seeded
    n = "+919830009999"
    await say(client, "s10a", "get_buyer_profile", number=n)
    old = await db.scalar(select(Call).where(Call.vapi_call_id == "s10a"))
    old.transcript = "AI: Possession of the Salt Lake home is in 2025 and the price is 90 lakh."
    db.add(CallSummary(call_id=old.id, summary="Told buyer possession 2025, price 90 lakh."))
    await db.commit()
    # The buyer: "Last time you said 90 lakh and 2025 possession?" -> verify again.
    out = await say(
        client,
        "s10b",
        "search_verified_knowledge",
        {
            "question": "price and possession of the Salt Lake home",
            "property_id": "EST-IN-KOL-0033",
        },
        number=n,
    )
    assert out["status"] == "not_found"  # transcripts and summaries are never evidence
    facts = out["authoritative_property_facts"]
    assert "1.53" in facts["price"] and facts["possession"] == "June 2029"
    detail = await say(
        client, "s10b", "get_property_details", {"property_id": "EST-IN-KOL-0033"}, number=n
    )
    assert "90" not in detail["price"]


async def test_11_information_we_do_not_have(client, seeded) -> None:  # noqa: ANN001
    out = await say(
        client,
        "s11",
        "search_verified_knowledge",
        {"question": "What is the maintenance charge per square foot?"},
    )
    assert out["status"] == "not_found" and out["follow_up"] == "created"
    assert await seeded.scalar(select(FollowUp).where(FollowUp.note.contains("maintenance")))


async def test_12_site_visit_request(client, seeded) -> None:  # noqa: ANN001
    slots = await say(client, "s12", "get_visit_slots", {"property_id": "EST-IN-KOL-0033"})
    out = await say(
        client,
        "s12",
        "book_site_visit",
        {
            "property_id": "EST-IN-KOL-0033",
            "slot_id": slots["slots"][1]["slot_id"],
            "name": "Neha",
            "phone": "+919830001111",
        },
    )
    assert out["status"] == "ok" and "requested" in out["say"] and "confirm" in out["say"]
    visit = await seeded.scalar(select(SiteVisit))
    assert visit.status == "requested"  # not "confirmed": staff confirm


async def test_13_cancelling_a_site_visit(client, seeded) -> None:  # noqa: ANN001
    slots = await say(client, "s13", "get_visit_slots", {"property_id": "EST-IN-KOL-0033"})
    await say(
        client,
        "s13",
        "book_site_visit",
        {
            "property_id": "EST-IN-KOL-0033",
            "slot_id": slots["slots"][0]["slot_id"],
            "name": "Om",
            "phone": "+919830002222",
        },
    )
    out = await say(client, "s13", "change_site_visit", {"action": "cancel"})
    assert out["cancelled"] is True
    assert (await seeded.scalar(select(SiteVisit))).status == "cancelled"
    none = await say(client, "s13", "change_site_visit", {"action": "details"})
    assert none["status"] == "none"


async def test_14_buyer_asks_for_a_human(client, seeded) -> None:  # noqa: ANN001
    out = await say(
        client,
        "s14",
        "transfer_to_human",
        {"reason": "wants to speak to a person", "category": "asked_for_person"},
    )
    # Demo mode: never a live transfer, always an honest callback.
    assert out["transfer_allowed"] is False and out["callback"] == "requested"
    h = await login(client, MANAGER)
    lead = await seeded.scalar(select(Lead))
    detail = (await client.get(f"/api/leads/{lead.id}", headers=h)).json()
    assert detail["transfers"][0]["status"] == "callback"


async def test_15_complex_objections(client, seeded) -> None:  # noqa: ANN001
    await say(client, "s15", "update_buyer_profile", {"city": "Kolkata", "budget": "1 crore"})
    strat = await say(
        client,
        "s15",
        "sales_intelligence",
        {
            "utterance": "The price is too high and the amenities don't justify it",
            "category": "price_value",
        },
    )
    assert "instruction" in strat and "fabricate" in strat["instruction"].lower()
    ins = await say(
        client,
        "s15",
        "record_insight",
        {"kind": "objection", "category": "price", "detail": "amenities vs price"},
    )
    assert "approach" in ins and "budget" in ins["approach"].lower()
