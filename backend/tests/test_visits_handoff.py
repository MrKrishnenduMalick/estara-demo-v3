"""Site-visit statuses (offered -> accepted -> requested -> scheduled), no false confirmation,
handoff with context, the transfer lifecycle from Vapi events, and the read-only viewer."""

import itertools
import json

from conftest import MANAGER, VAPI, login, vapi_message
from sqlalchemy import func, select

from app.auth import hash_password
from app.models import FollowUp, Notification, SiteVisit, TeamMember, TransferEvent
from app.settings import get_settings

URL = "/api/vapi/tools"
_seq = itertools.count()
HOME = "EST-IN-KOL-0033"


async def tool(client, call: str, name: str, args: dict, number: str | None = None) -> dict:  # noqa: ANN001
    body = vapi_message(call, (f"{call}-{next(_seq)}", name, args), number=number)
    r = await client.post(URL, json=body, headers=VAPI)
    assert r.status_code == 200, r.text
    return json.loads(r.json()["results"][0]["result"])


async def test_visit_moves_through_its_statuses(client, seeded) -> None:  # noqa: ANN001
    db = seeded
    assert (
        await tool(
            client, "v1", "record_site_visit_interest", {"response": "offered", "property_id": HOME}
        )
    )["visit"] == "offered"
    out = await tool(
        client, "v1", "record_site_visit_interest", {"response": "accepted", "property_id": HOME}
    )
    assert "not booked yet" in out["next"]
    visit = await db.scalar(select(SiteVisit))
    assert visit.status == "accepted" and visit.scheduled_at is None

    # Staff cannot confirm a visit that has no time.
    h = await login(client, MANAGER)
    r = await client.patch(f"/api/visits/{visit.id}", headers=h, json={"status": "confirmed"})
    assert r.status_code == 409
    listed = (await client.get("/api/visits", headers=h)).json()
    assert listed[0]["status_label"] == "Accepted" and listed[0]["scheduled_at"] is None

    slots = await tool(client, "v1", "get_visit_slots", {"property_id": HOME})
    booked = await tool(
        client,
        "v1",
        "book_site_visit",
        {
            "property_id": HOME,
            "slot_id": slots["slots"][0]["slot_id"],
            "name": "Asha Roy",
            "phone": "+919830001234",
        },
    )
    assert booked["status"] == "ok" and booked["visit"] == "requested"
    db.expire_all()
    assert await db.scalar(select(func.count()).select_from(SiteVisit)) == 1  # same record
    visit = await db.scalar(select(SiteVisit))
    assert visit.status == "requested" and visit.scheduled_at is not None
    assert await db.scalar(select(Notification).where(Notification.kind == "visit_requested"))

    r = await client.patch(f"/api/visits/{visit.id}", headers=h, json={"status": "confirmed"})
    assert r.status_code == 200 and r.json()["status_label"] == "Scheduled"

    cancelled = await tool(client, "v1", "change_site_visit", {"action": "cancel"})
    assert cancelled["cancelled"] is True


async def test_failed_booking_never_confirms(client, seeded) -> None:  # noqa: ANN001
    out = await tool(
        client,
        "v2",
        "book_site_visit",
        {
            "property_id": HOME,
            "slot_id": "00000000-0000-0000-0000-000000000000",
            "name": "Asha",
            "phone": "+919830001234",
        },
    )
    assert out["status"] == "unavailable" and "visit" not in out
    assert await seeded.scalar(select(func.count()).select_from(SiteVisit)) == 0


async def test_handoff_in_demo_books_a_callback_with_context(client, seeded) -> None:  # noqa: ANN001
    await tool(
        client,
        "t1",
        "update_buyer_profile",
        {"name": "Kabir", "budget": "1.5 crore", "city": "Kolkata"},
    )
    await tool(client, "t1", "get_property_details", {"property_id": HOME})
    await tool(
        client,
        "t1",
        "record_insight",
        {"kind": "objection", "category": "price", "detail": "feels expensive for Salt Lake"},
    )
    out = await tool(
        client,
        "t1",
        "transfer_to_human",
        {"reason": "wants to negotiate the price", "category": "negotiation"},
    )
    assert out["transfer_allowed"] is False and out["callback"] == "requested"
    ev = await seeded.scalar(select(TransferEvent))
    assert ev.status == "callback" and ev.follow_up_id
    assert ev.context["property_code"] == HOME and ev.context["buyer"] == "Kabir"
    assert "expensive" in ev.context["objections"][0]
    assert await seeded.scalar(select(Notification).where(Notification.kind == "handoff"))


async def test_live_transfer_lifecycle(client, seeded, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("HUMAN_TRANSFER_NUMBER", "+919800000000")
    get_settings.cache_clear()
    try:
        number = "+919830005555"
        out = await tool(
            client,
            "live-1",
            "transfer_to_human",
            {"reason": "legal question about the sale deed", "category": "legal"},
            number=number,
        )
        assert (
            out["transfer_allowed"] is True and "Don't say they are connected" in out["instruction"]
        )
        ev = await seeded.scalar(select(TransferEvent))
        assert ev.status == "requested"
        call = {"id": "live-1", "type": "inboundPhoneCall", "customer": {"number": number}}
        fwd = {
            "message": {
                "type": "status-update",
                "status": "forwarding",
                "call": call,
                "destination": {"type": "number", "number": "+919800000000"},
            }
        }
        assert (await client.post("/api/vapi/events", json=fwd, headers=VAPI)).status_code == 200
        seeded.expire_all()
        ev = await seeded.scalar(select(TransferEvent))
        assert ev.status == "forwarding" and ev.destination == "…0000"  # not yet "transferred"
        end = {
            "message": {
                "type": "end-of-call-report",
                "call": call,
                "endedReason": "assistant-forwarded-call",
                "artifact": {},
            }
        }
        await client.post("/api/vapi/events", json=end, headers=VAPI)
        seeded.expire_all()
        assert (await seeded.scalar(select(TransferEvent))).status == "transferred"

        # A transfer that was allowed but never happened: marked failed, callback created.
        await tool(
            client, "live-2", "transfer_to_human", {"reason": "complaint"}, number="+919830006666"
        )
        call2 = {
            "id": "live-2",
            "type": "inboundPhoneCall",
            "customer": {"number": "+919830006666"},
        }
        await client.post(
            "/api/vapi/events",
            headers=VAPI,
            json={
                "message": {
                    "type": "end-of-call-report",
                    "call": call2,
                    "endedReason": "customer-ended-call",
                    "artifact": {},
                }
            },
        )
        seeded.expire_all()
        failed = await seeded.scalar(
            select(TransferEvent).where(TransferEvent.reason == "complaint")
        )
        assert failed.status == "failed" and failed.follow_up_id
        assert await seeded.get(FollowUp, failed.follow_up_id)
    finally:
        monkeypatch.setenv("DEMO_MODE", "true")
        monkeypatch.delenv("HUMAN_TRANSFER_NUMBER")
        get_settings.cache_clear()


async def test_viewer_is_read_only(client, seeded) -> None:  # noqa: ANN001
    seeded.add(
        TeamMember(
            email="viewer@estara-demo.com",
            full_name="Vera Viewer",
            role="viewer",
            password_hash=hash_password("Viewer-Password-1"),
        )
    )
    await seeded.commit()
    h = await login(client, ("viewer@estara-demo.com", "Viewer-Password-1"))
    for path in (
        "/api/leads",
        "/api/visits",
        "/api/calls",
        "/api/knowledge",
        "/api/admin/integrations/vapi",
    ):
        assert (await client.get(path, headers=h)).status_code == 200, path
    for method, path, body in (
        ("POST", "/api/leads", {"full_name": "x"}),
        ("POST", "/api/knowledge", None),
        ("POST", "/api/admin/integrations/vapi/sync", None),
        ("PUT", "/api/settings/faqs", {"value": []}),
    ):
        r = await client.request(method, path, headers=h, json=body)
        assert r.status_code == 403, (path, r.status_code)
    from app.models import Role

    viewer = await seeded.get(Role, "viewer")
    assert viewer is not None and not any(
        p.endswith((".write", ".manage")) for p in viewer.permissions
    )
