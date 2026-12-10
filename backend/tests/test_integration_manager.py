"""The dashboard-driven Vapi integration (connect, assistants, sync, verify, test, history)
against a stand-in Vapi API (httpx.MockTransport). These are mocked integration tests: they
prove ESTARA's side of the contract, not that a live Vapi account accepts it."""

import json

import httpx
import pytest
from conftest import ADMIN, AGENT, login

from app.integrations import tool_registry
from app.integrations.vapi_api import VapiAPI, VapiError
from app.integrations.vapi_manager import VapiManager
from app.models import IntegrationConfig, IntegrationRun
from app.settings import get_settings

KEY = "sk-live-private-key-1234"
N = len(tool_registry.names())


class FakeVapi:
    """Enough of api.vapi.ai for ESTARA: assistants and tools, with a valid key check."""

    def __init__(self) -> None:
        self.tools: dict[str, dict] = {}
        self.assistants = {
            "asst-1": {
                "id": "asst-1",
                "name": "Priya",
                "model": {"provider": "openai", "model": "gpt-4o", "toolIds": ["foreign-1"]},
                "voice": {"provider": "11labs", "voiceId": "rachel"},
                "artifactPlan": {"transcriptPlan": {"enabled": True}},
            }
        }
        self.tools["foreign-1"] = {
            "id": "foreign-1",
            "type": "function",
            "function": {"name": "crm_lookup"},
            "server": {"url": "https://other.example/hook"},
        }
        self.n = 0
        self.ignore_voice = False
        self.calls: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(
                401,
                json={
                    "message": "Invalid Key. Hot tip, you may be using the private key instead of the public key, or vice versa."  # noqa: E501
                },
            )
        path, method = request.url.path, request.method
        self.calls.append((method, path))
        body = json.loads(request.content or b"{}")
        if path == "/assistant" and method == "GET":
            return httpx.Response(200, json=list(self.assistants.values()))
        if path == "/assistant" and method == "POST":
            self.n += 1
            a = body | {"id": f"asst-new-{self.n}"}
            self.assistants[a["id"]] = a
            return httpx.Response(201, json=a)
        if path.startswith("/assistant/"):
            aid = path.split("/")[-1]
            if aid not in self.assistants:
                return httpx.Response(404, json={"message": "Couldn't Get Assistant."})
            if method == "GET":
                return httpx.Response(200, json=self.assistants[aid])
            if method == "PATCH":
                if self.ignore_voice:
                    body.pop("voice", None)
                self.assistants[aid] |= body
                return httpx.Response(200, json=self.assistants[aid])
        if path == "/tool" and method == "GET":
            return httpx.Response(200, json=list(self.tools.values()))
        if path == "/tool" and method == "POST":
            self.n += 1
            t = body | {"id": f"tool-{self.n}"}
            self.tools[t["id"]] = t
            return httpx.Response(201, json=t)
        if path.startswith("/tool/"):
            tid = path.split("/")[-1]
            if method == "PATCH":
                self.tools[tid] |= body
                return httpx.Response(200, json=self.tools[tid])
            if method == "DELETE":
                self.tools.pop(tid)
                return httpx.Response(200, json={})
        return httpx.Response(404, json={"message": f"unexpected {method} {path}"})


@pytest.fixture
def public_url(monkeypatch):  # noqa: ANN001, ANN201
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://estara.example.com")
    monkeypatch.delenv("VAPI_WEBHOOK_SECRET", raising=False)
    get_settings.cache_clear()
    yield
    import os

    os.environ["PUBLIC_BASE_URL"] = ""
    os.environ["VAPI_WEBHOOK_SECRET"] = "test-vapi-secret"
    get_settings.cache_clear()


async def test_connect_select_sync_verify(seeded, public_url) -> None:  # noqa: ANN001
    fake = FakeVapi()
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))

    with pytest.raises(VapiError, match="401"):
        await m.connect("wrong-key-000000", "admin@x")
    row = await seeded.get(IntegrationConfig, "vapi")
    assert row is None or row.api_key_enc is None  # a refused key is never saved

    out = await m.connect(KEY, "admin@x")
    assert out["ok"] and out["assistants"] == 1
    row = await seeded.get(IntegrationConfig, "vapi")
    assert row.api_key_enc and KEY not in row.api_key_enc  # encrypted at rest
    assert row.key_hint == "…1234" and row.webhook_secret_enc  # secret generated

    listed = await m.list_assistants()
    assert listed[0]["id"] == "asst-1" and listed[0]["selected"] is False
    before = json.loads(json.dumps(fake.assistants["asst-1"]))
    sel = await m.select_assistant("asst-1", "admin@x")  # default: adopt
    assert sel["assistant"]["name"] == "Priya" and sel["mode"] == "adopt"

    result = await m.sync("admin@x")
    assert result["ok"] is True, result
    assert len(result["created"]) == N and not result["failed"]
    a = fake.assistants["asst-1"]
    ids = a["model"]["toolIds"]
    assert "foreign-1" in ids  # the administrator's own tool is left attached
    assert len(ids) == N + 2  # ESTARA functions + endCall + foreign
    # Adopted: everything except the tool list is exactly as it was.
    assert {k: v for k, v in a.items() if k != "model"} == {
        k: v for k, v in before.items() if k != "model"
    }
    assert {k: v for k, v in a["model"].items() if k != "toolIds"} == {
        k: v for k, v in before["model"].items() if k != "toolIds"
    }
    fn = next(
        t for t in fake.tools.values() if t.get("function", {}).get("name") == "search_properties"
    )
    assert fn["server"]["url"] == "https://estara.example.com/api/vapi/tools"
    assert fn["server"]["headers"]["Authorization"].startswith("Bearer ")  # no credential id
    assert fn["function"] == tool_registry.marked(
        tool_registry.get("search_properties").definition()
    )
    assert tool_registry.is_managed(fn)

    v = await m.verify("admin@x")
    assert v["ok"] is True, v
    assert any("recording is ON" in w for w in v["warnings"])  # warned, not changed
    assert any("Call events" in w for w in v["warnings"])

    # Manage mode: ESTARA may now set prompt, events and recording (off).
    theirs = {"type": "function", "function": {"name": "their_inline_tool"}}
    fake.assistants["asst-1"]["model"]["tools"] = [theirs]
    await m.select_assistant("asst-1", "admin@x", mode="manage")
    await m.sync("admin@x")
    a = fake.assistants["asst-1"]
    assert a["artifactPlan"] == {"transcriptPlan": {"enabled": True}, "recordingEnabled": False}
    assert a["voice"] == {"provider": "11labs", "voiceId": "rachel"}
    assert a["server"]["url"].endswith("/api/vapi/events")
    assert "estara-prompt" in a["model"]["messages"][0]["content"]
    assert a["model"]["tools"] == [theirs]  # someone else's inline tool is kept
    v = await m.verify("admin@x")
    assert v["ok"] is True, v

    again = await m.sync("admin@x")
    assert again["created"] == [] and len(again["unchanged"]) == N
    assert sum(1 for t in fake.tools.values() if t.get("type") == "endCall") == 1

    status = await m.status()
    assert status["state"] == "verified" and status["key"]["source"] == "dashboard"
    assert KEY not in json.dumps(status)
    from sqlalchemy import select

    runs = [r.action for r in await seeded.scalars(select(IntegrationRun))]
    assert {"connect", "select_assistant", "sync", "verify"} <= set(runs)


async def test_adopt_with_prompt_opt_in_writes_only_tools_and_prompt(seeded, public_url) -> None:  # noqa: ANN001
    fake = FakeVapi()
    fake.assistants["asst-1"]["model"]["messages"] = [
        {"role": "system", "content": "their old prompt"},
        {"role": "assistant", "content": "kept example turn"},
    ]
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    before = json.loads(json.dumps(fake.assistants["asst-1"]))
    await m.select_assistant("asst-1", "admin@x", mode="adopt", manage_prompt=True)
    assert (await m.sync("admin@x"))["ok"]
    a = fake.assistants["asst-1"]
    msgs = a["model"]["messages"]
    assert "estara-prompt" in msgs[0]["content"] and msgs[1]["content"] == "kept example turn"
    assert len([x for x in msgs if x["role"] == "system"]) == 1
    # Everything outside the model (voice, recording, server…) is untouched.
    assert {k: v for k, v in a.items() if k != "model"} == {
        k: v for k, v in before.items() if k != "model"
    }
    v = await m.verify("admin@x")
    assert v["ok"] is True, v
    assert not any("prompt is not ESTARA" in w for w in v["warnings"])


async def test_transfer_tool_is_reused_not_duplicated(seeded, public_url, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    fake = FakeVapi()
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    await m.select_assistant("asst-1", "admin@x")
    await m.save_settings({"transfer_number": "+919800000000"}, "admin@x")
    await m.sync("admin@x")
    await m.sync("admin@x")
    transfers = [t for t in fake.tools.values() if t.get("type") == "transferCall"]
    assert len(transfers) == 1
    assert transfers[0]["id"] in fake.assistants["asst-1"]["model"]["toolIds"]
    v = await m.verify("admin@x")
    assert v["assistant"]["transfer_tool_attached"] is True
    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()


async def test_assistant_update_reports_what_vapi_did_not_apply(seeded, public_url) -> None:  # noqa: ANN001
    fake = FakeVapi()
    fake.ignore_voice = True
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    await m.select_assistant("asst-1", "admin@x")
    out = await m.update_assistant(
        {"name": "Priya v2", "voice_id": "bella", "first_message": "Hi!"}, "admin@x"
    )
    assert out["applied"] == {"name": "Priya v2"}
    assert out["not_applied"] == {"voice_id": "rachel"}  # never claimed as done
    assert "first_message" in out["stored"] and out["ok"] is False


async def test_create_assistant_starts_with_recording_off(seeded, public_url) -> None:  # noqa: ANN001
    fake = FakeVapi()
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    out = await m.create_assistant("ESTARA", "openai", "gpt-4o", "admin@x")
    made = fake.assistants[out["assistant"]["id"]]
    assert made["artifactPlan"] == {"recordingEnabled": False}
    assert "estara-prompt" in made["model"]["messages"][0]["content"]
    assert (await m.status())["assistant"]["id"] == made["id"]


async def test_gateway_accepts_the_dashboard_secret(client, seeded, public_url) -> None:  # noqa: ANN001
    fake = FakeVapi()
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    secret = await m.webhook_secret()
    await seeded.commit()
    from conftest import vapi_message

    body = vapi_message("g1", ("t1", "get_buyer_profile", {}))
    assert (await client.post("/api/vapi/tools", json=body)).status_code == 401
    ok = await client.post(
        "/api/vapi/tools", json=body, headers={"Authorization": f"Bearer {secret}"}
    )
    assert ok.status_code == 200


async def test_dashboard_api_and_permissions(client, seeded) -> None:  # noqa: ANN001
    agent = await login(client, AGENT)
    assert (
        await client.post("/api/admin/integrations/vapi/sync", headers=agent)
    ).status_code == 403
    assert (
        await client.post(
            "/api/admin/integrations/vapi/connect", headers=agent, json={"api_key": "x" * 20}
        )
    ).status_code == 403
    admin = await login(client, ADMIN)
    st = (await client.get("/api/admin/integrations/vapi", headers=admin)).json()
    assert st["state"] == "incomplete" and st["tools"]["total"] == N
    tools = (await client.get("/api/admin/integrations/vapi/tools", headers=admin)).json()
    assert [t["name"] for t in tools] == tool_registry.names()
    # Without Vapi connected, sync explains what is missing instead of pretending.
    r = await client.post("/api/admin/integrations/vapi/sync", headers=admin)
    assert r.status_code == 409 and "not connected" in r.json()["detail"]
    one = await client.post(
        "/api/admin/integrations/vapi/tools/get_faq_answer/test",
        headers=admin,
        json={"arguments": {"question": "documents to book"}},
    )
    assert one.status_code == 200 and one.json()["tools"][0]["ok"] is True
    hist = (await client.get("/api/admin/integrations/vapi/history", headers=admin)).json()
    assert hist[0]["action"] == "test_tool" and hist[1]["action"] == "sync"
    assert hist[1]["ok"] is False and "not connected" in hist[1]["error"]


async def test_client_retries_rate_limits() -> None:
    hits = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        hits["n"] += 1
        if hits["n"] < 3:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"message": "slow"})
        return httpx.Response(200, json=[{"id": "a"}])

    api = VapiAPI(KEY, transport=httpx.MockTransport(handler))

    async def no_sleep(_: float) -> None:
        return None

    api._sleep = no_sleep
    assert await api.list_assistants() == [{"id": "a"}] and hits["n"] == 3
    await api.close()


def test_registry_validation() -> None:
    clean, errors = tool_registry.validate(
        "search_properties",
        {
            "bedrooms": "3",
            "ready_to_move": "yes",
            "amenities": "gym",
            "property_type": "Apartment",
            "nonsense": 1,
        },
    )
    assert errors == []
    assert clean == {
        "bedrooms": 3,
        "ready_to_move": True,
        "amenities": ["gym"],
        "property_type": "apartment",
    }
    _, errors = tool_registry.validate("book_site_visit", {"slot_id": "x"})
    assert errors == ["property_id is required"]
    _, errors = tool_registry.validate("search_properties", {"bedrooms": "three"})
    assert errors and "whole number" in errors[0]
    names = set(tool_registry.names())
    assert not names & {"confirm_site_visit", "delete_lead", "update_lead_stage", "sync_tools"}


async def test_name_clash_creates_a_prefixed_tool(seeded, public_url) -> None:  # noqa: ANN001
    """An unrelated tool already attached with the same function name is never touched."""
    fake = FakeVapi()
    fake.tools["foreign-2"] = {
        "id": "foreign-2",
        "type": "function",
        "function": {"name": "get_faq_answer", "description": "their own"},
        "server": {"url": "https://other.example/faq"},
    }
    fake.assistants["asst-1"]["model"]["toolIds"].append("foreign-2")
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    await m.select_assistant("asst-1", "admin@x")
    out = await m.sync("admin@x")
    assert out["renamed"] == [
        {
            "tool": "get_faq_answer",
            "as": "estara_get_faq_answer",
            "reason": "the assistant already has an unrelated tool with this name",
        }
    ]
    assert fake.tools["foreign-2"]["function"] == {
        "name": "get_faq_answer",
        "description": "their own",
    }
    ids = fake.assistants["asst-1"]["model"]["toolIds"]
    assert "foreign-2" in ids
    ours = next(
        t
        for t in fake.tools.values()
        if t.get("function", {}).get("name") == "estara_get_faq_answer"
    )
    assert ours["id"] in ids
    assert tool_registry.internal_name_for("estara_get_faq_answer") == "get_faq_answer"
    assert (await m.verify("admin@x"))["ok"] is True


async def test_step_by_step_connection_test(client, seeded, public_url) -> None:  # noqa: ANN001
    from app.main import app as asgi

    fake = FakeVapi()
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    await m.select_assistant("asst-1", "admin@x")
    await seeded.commit()
    before = await m.test_connection("admin@x", backend=httpx.ASGITransport(app=asgi))
    steps = {x["step"]: x["status"] for x in before["steps"]}
    assert steps["Vapi account"] == "ok" and steps["Assistant"] == "ok"
    assert steps["ESTARA tools attached"] == "failed"  # nothing synced yet: said, not hidden
    assert steps["Backend receives tool calls"] == "ok"
    assert steps["Call recording"] == "warning"
    await m.sync("admin@x")
    after = await m.test_connection("admin@x", backend=httpx.ASGITransport(app=asgi))
    assert after["ok"] is True
    from sqlalchemy import func, select

    from app.models import Lead

    # The self-test ran a real tool call, and the gateway rolled it back.
    assert await seeded.scalar(select(func.count()).select_from(Lead)) == 0
