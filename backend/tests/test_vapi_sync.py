"""Tool sync and verify against a stand-in Vapi API (httpx MockTransport): tools are created
in Vapi's Tools system, attached by id, stale ESTARA tools removed, drift detected."""

import json
import os

import httpx
import pytest

from app.settings import get_settings
from app.vapi import sync
from app.vapi.prompt import PROMPT_VERSION
from app.vapi.tools import DEFINITIONS

N = len(DEFINITIONS)


class FakeVapi:
    def __init__(self) -> None:
        self.tools: dict[str, dict] = {}
        self.assistant = {
            "id": "asst-1",
            "model": {
                "provider": "openai",
                "model": "gpt-4.1-mini",
                "tools": [{"type": "function"}],
            },
        }
        self.reject_analysis = False
        self.n = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer private-key"
        path, method = request.url.path, request.method
        body = json.loads(request.content or b"{}")
        if path == "/tool" and method == "GET":
            return httpx.Response(200, json=list(self.tools.values()))
        if path == "/tool" and method == "POST":
            self.n += 1
            tool = body | {"id": f"tool-{self.n}"}
            self.tools[tool["id"]] = tool
            return httpx.Response(201, json=tool)
        if path.startswith("/tool/"):
            tid = path.split("/")[-1]
            if method == "PATCH":
                self.tools[tid] |= body
                return httpx.Response(200, json=self.tools[tid])
            if method == "DELETE":
                self.tools.pop(tid)
                return httpx.Response(200, json={})
        if path == "/assistant/asst-1" and method == "GET":
            return httpx.Response(200, json=self.assistant)
        if path == "/assistant/asst-1" and method == "PATCH":
            if self.reject_analysis and "analysisPlan" in body:
                return httpx.Response(
                    400, json={"message": "property analysisPlan should not exist"}
                )
            self.assistant |= body
            return httpx.Response(200, json=self.assistant)
        return httpx.Response(404, json={"message": f"unexpected {method} {path}"})


@pytest.fixture
def vapi_env(monkeypatch):  # noqa: ANN001, ANN201
    monkeypatch.setenv("VAPI_API_KEY", "private-key")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst-1")
    monkeypatch.setenv("VAPI_CREDENTIAL_ID", "cred-1")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://api.example.onrender.com")
    get_settings.cache_clear()
    yield
    for k in ("VAPI_API_KEY", "VAPI_ASSISTANT_ID", "VAPI_CREDENTIAL_ID", "PUBLIC_BASE_URL"):
        os.environ.pop(k, None)
    os.environ.update({"VAPI_ASSISTANT_ID": "", "PUBLIC_BASE_URL": ""})
    get_settings.cache_clear()


async def test_sync_creates_attaches_and_verifies(seeded, vapi_env) -> None:  # noqa: ANN001
    fake = FakeVapi()
    fake.tools["old"] = {
        "id": "old",
        "type": "function",
        "function": {"name": "retired_tool"},
        "server": {"url": "https://api.example.onrender.com/api/vapi/tools"},
    }
    fake.tools["foreign"] = {
        "id": "foreign",
        "type": "function",
        "function": {"name": "someone_elses"},
        "server": {"url": "https://other.example/x"},
    }
    client = sync.VapiClient(transport=httpx.MockTransport(fake.handler))
    out = await sync.sync(seeded, client)
    assert len(out["created"]) == N >= 22
    assert out["deleted"] == ["retired_tool"] and "foreign" in fake.tools  # only ours removed
    model = fake.assistant["model"]
    assert model["provider"] == "openai" and model["model"] == "gpt-4.1-mini"  # kept
    assert "tools" not in model and len(model["toolIds"]) == N + 1  # functions + endCall
    assert PROMPT_VERSION in model["messages"][0]["content"]
    assert fake.assistant["server"]["url"].endswith("/api/vapi/events")
    fn_tool = next(
        t for t in fake.tools.values() if t.get("function", {}).get("name") == "search_properties"
    )
    assert fn_tool["server"]["credentialId"] == "cred-1"
    assert fn_tool["server"]["url"] == "https://api.example.onrender.com/api/vapi/tools"

    v = await sync.verify(seeded, client)
    assert v["ok"] is True, v

    again = await sync.sync(seeded, client)  # second run changes nothing
    assert again["created"] == [] and again["updated"] == [] and len(again["unchanged"]) == N

    first = next(
        t for t in fake.tools.values() if t.get("function", {}).get("name") == "search_properties"
    )
    first["function"] = first["function"] | {"description": "edited by hand"}
    v = await sync.verify(seeded, client)
    assert v["ok"] is False
    bad = next(t for t in v["tools"] if t["tool"] == "search_properties")
    assert "differs" in bad["problems"][0]
    await client.close()


async def test_sync_falls_back_when_vapi_refuses_analysis_plan(seeded, vapi_env) -> None:  # noqa: ANN001
    fake = FakeVapi()
    fake.reject_analysis = True
    client = sync.VapiClient(transport=httpx.MockTransport(fake.handler))
    out = await sync.sync(seeded, client)
    assert "analysisPlan" in out["note"] and fake.assistant["model"]["toolIds"]
    await client.close()


async def test_sync_explains_missing_settings(seeded) -> None:  # noqa: ANN001
    with pytest.raises(sync.VapiError, match="VAPI_API_KEY"):
        sync.VapiClient()


async def test_tool_test_runs_every_tool_through_the_gateway(client, seeded) -> None:  # noqa: ANN001
    out = await sync.test(
        seeded, transport=httpx.ASGITransport(app=client.app), url="http://test/api/vapi/tools"
    )
    assert out["ok"] is True, out
    assert len(out["tools"]) == N


async def test_tools_replace_vapis_hold_on_filler(seeded, vapi_env) -> None:  # noqa: ANN001
    """Without request-start messages Vapi says "Hold on a sec" before every tool. Background
    saves must be silent and lookups must say what Priya is doing."""
    fake = FakeVapi()
    client = sync.VapiClient(transport=httpx.MockTransport(fake.handler))
    await sync.sync(seeded, client)
    by_name = {t["function"]["name"]: t for t in fake.tools.values() if "function" in t}
    start = {
        n: next(m["content"] for m in t["messages"] if m["type"] == "request-start")
        for n, t in by_name.items()
    }
    assert start["update_buyer_profile"] == "" and start["record_insight"] == ""
    assert start["search_properties"] and "hold on" not in start["search_properties"].lower()
    # Vapi adding its own fields to a message is not drift.
    for t in fake.tools.values():
        for m in t.get("messages", []):
            m["blocking"] = False
    v = await sync.verify(seeded, client)
    assert v["ok"], v
