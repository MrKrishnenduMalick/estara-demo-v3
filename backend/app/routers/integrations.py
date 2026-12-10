"""Dashboard API for the Vapi integration (administrators only: tools.manage).

GET  /api/admin/integrations/vapi                 status (never includes secrets)
POST /api/admin/integrations/vapi/connect         save + validate the private API key
POST /api/admin/integrations/vapi/disconnect      forget the saved key
POST /api/admin/integrations/vapi/test-connection
PUT  /api/admin/integrations/vapi/settings        public URL, credential, transfer, ...
GET  /api/admin/integrations/vapi/assistants      list assistants in the Vapi account
POST /api/admin/integrations/vapi/assistant/select
POST /api/admin/integrations/vapi/assistant/create
GET  /api/admin/integrations/vapi/assistant       inspect the selected assistant
PATCH /api/admin/integrations/vapi/assistant      update editable settings (read back)
GET  /api/admin/integrations/vapi/tools           the registry and each tool's sync state
POST /api/admin/integrations/vapi/sync            create/update/attach tools from the registry
POST /api/admin/integrations/vapi/verify          read Vapi back and compare
POST /api/admin/integrations/vapi/test            every tool through the gateway (rolled back)
POST /api/admin/integrations/vapi/tools/{name}/test   one tool, with optional arguments
GET  /api/admin/integrations/vapi/history         every step, with errors
GET  /api/admin/integrations/vapi/logs            recent tool executions from real calls
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from httpx import ASGITransport
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record
from app.auth import CurrentUser, client_ip, require
from app.db import get_db
from app.integrations import tool_registry
from app.integrations.vapi_api import VapiError
from app.integrations.vapi_manager import IntegrationError, VapiManager
from app.models import ToolCall, VapiTool
from app.routers.admin import tool_status
from app.secretbox import SecretError

router = APIRouter(prefix="/api/admin/integrations/vapi", tags=["integrations"])
Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[CurrentUser, Depends(require("tools.manage"))]
Reader = Annotated[CurrentUser, Depends(require("agent.read"))]


def _fail(exc: Exception) -> HTTPException:
    status = 409
    if isinstance(exc, VapiError) and exc.status in (401, 403):
        status = 400  # the key itself was refused
    return HTTPException(status, str(exc))


async def _do(request: Request, db: AsyncSession, user: CurrentUser, action: str, coro: Any) -> Any:
    try:
        out = await coro
    except (VapiError, IntegrationError, SecretError) as exc:
        await record(db, user.member, f"vapi.{action}", ip=client_ip(request), detail={"ok": False})
        await db.commit()
        raise _fail(exc) from None
    await record(
        db,
        user.member,
        f"vapi.{action}",
        ip=client_ip(request),
        detail={"ok": out.get("ok") if isinstance(out, dict) else True},
    )
    await db.commit()
    return out


@router.get("")
async def status(db: Db, _: Reader) -> dict[str, Any]:
    return await VapiManager(db).status()


class ConnectIn(BaseModel):
    api_key: str = Field(min_length=8, max_length=200)


@router.post("/connect")
async def connect(body: ConnectIn, request: Request, db: Db, user: Admin) -> dict[str, Any]:
    m = VapiManager(db)
    out = await _do(request, db, user, "connect", m.connect(body.api_key, user.member.email))
    return out | {"status": await m.status()}


@router.post("/disconnect")
async def disconnect(request: Request, db: Db, user: Admin) -> dict[str, Any]:
    return await _do(request, db, user, "disconnect", VapiManager(db).disconnect(user.member.email))


@router.post("/test-connection")
async def test_connection(request: Request, db: Db, user: Admin) -> dict[str, Any]:
    return await _do(
        request, db, user, "test_connection", VapiManager(db).test_connection(user.member.email)
    )


class SettingsIn(BaseModel):
    public_base_url: str | None = Field(None, max_length=300)
    credential_id: str | None = Field(None, max_length=80)
    transfer_number: str | None = Field(None, max_length=20)
    transfer_mode: str | None = None
    manage_prompt: bool | None = None
    manage_events: bool | None = None
    public_key: str | None = Field(None, max_length=200)


@router.put("/settings")
async def save_settings(body: SettingsIn, request: Request, db: Db, user: Admin) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    m = VapiManager(db)
    await _do(request, db, user, "settings", m.save_settings(values, user.member.email))
    return await m.status()


@router.get("/assistants")
async def assistants(db: Db, _: Admin) -> list[dict[str, Any]]:
    try:
        return await VapiManager(db).list_assistants()
    except (VapiError, SecretError) as exc:
        raise _fail(exc) from None


class SelectIn(BaseModel):
    assistant_id: str = Field(min_length=3, max_length=80)
    mode: str = Field("adopt", pattern="^(adopt|manage)$")
    manage_events: bool = False
    manage_prompt: bool = False


@router.post("/assistant/select")
async def select_assistant(body: SelectIn, request: Request, db: Db, user: Admin) -> dict[str, Any]:
    return await _do(
        request,
        db,
        user,
        "select_assistant",
        VapiManager(db).select_assistant(body.assistant_id, user.member.email),
    )


class CreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    model_provider: str = Field("openai", max_length=40)
    model: str = Field("gpt-4o", max_length=80)


@router.post("/assistant/create")
async def create_assistant(body: CreateIn, request: Request, db: Db, user: Admin) -> dict[str, Any]:
    return await _do(
        request,
        db,
        user,
        "create_assistant",
        VapiManager(db).create_assistant(
            body.name, body.model_provider, body.model, user.member.email
        ),
    )


@router.get("/assistant")
async def assistant(db: Db, _: Admin) -> dict[str, Any]:
    try:
        return await VapiManager(db).assistant_config()
    except (VapiError, IntegrationError, SecretError) as exc:
        raise _fail(exc) from None


class AssistantPatch(BaseModel):
    name: str | None = Field(None, max_length=40)
    first_message: str | None = Field(None, max_length=1000)
    prompt_addendum: str | None = Field(None, max_length=4000)
    model_provider: str | None = Field(None, max_length=40)
    model: str | None = Field(None, max_length=80)
    temperature: float | None = Field(None, ge=0, le=2)
    voice_provider: str | None = Field(None, max_length=40)
    voice_id: str | None = Field(None, max_length=120)
    transcriber_language: str | None = Field(None, max_length=16)


@router.patch("/assistant")
async def update_assistant(
    body: AssistantPatch, request: Request, db: Db, user: Admin
) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(422, "Nothing to change")
    return await _do(
        request,
        db,
        user,
        "update_assistant",
        VapiManager(db).update_assistant(values, user.member.email),
    )


@router.get("/tools")
async def tools(db: Db, _: Reader) -> list[dict[str, Any]]:
    rows = {r.name: r for r in await db.scalars(select(VapiTool))}
    return [
        tool_status(rows.get(s.name), s.name)
        | {
            "description": s.description,
            "parameters": s.parameters,
            "start_message": s.start_message,
        }
        for s in tool_registry.specs()
    ]


@router.post("/sync")
async def sync(request: Request, db: Db, user: Admin) -> dict[str, Any]:
    return await _do(request, db, user, "sync", VapiManager(db).sync(user.member.email))


@router.post("/verify")
async def verify(request: Request, db: Db, user: Admin) -> dict[str, Any]:
    return await _do(request, db, user, "verify", VapiManager(db).verify(user.member.email))


def _target(request: Request, cfg_url: str) -> tuple[Any, str | None]:
    """Through the public address when one is set (proves Vapi could reach it), otherwise
    in-process."""
    if cfg_url:
        return None, None
    return ASGITransport(app=request.app), "http://estara.local/api/vapi/tools"


@router.post("/test")
async def test_all(request: Request, db: Db, user: Admin) -> dict[str, Any]:
    m = VapiManager(db)
    transport, url = _target(request, (await m.config()).public_base_url)
    return await _do(
        request, db, user, "test", m.test_tools(user.member.email, transport=transport, url=url)
    )


class ToolTestIn(BaseModel):
    arguments: dict[str, Any] | None = None


@router.post("/tools/{name}/test")
async def test_one(
    name: str, body: ToolTestIn, request: Request, db: Db, user: Admin
) -> dict[str, Any]:
    if tool_registry.get(name) is None:
        raise HTTPException(404, "Unknown tool")
    m = VapiManager(db)
    transport, url = _target(request, (await m.config()).public_base_url)
    return await _do(
        request,
        db,
        user,
        "test_tool",
        m.test_tools(
            user.member.email, transport=transport, url=url, only=[name], args=body.arguments
        ),
    )


@router.get("/history")
async def history(db: Db, _: Reader, limit: int = 30) -> list[dict[str, Any]]:
    return await VapiManager(db).history(limit)


@router.get("/logs")
async def logs(db: Db, _: Reader, limit: int = 50, tool: str | None = None) -> list[dict[str, Any]]:
    """Recent tool executions from calls (arguments are shown; results are summarised)."""
    q = select(ToolCall).order_by(ToolCall.created_at.desc()).limit(min(limit, 200))
    if tool:
        q = q.where(ToolCall.tool_name == tool)
    return [
        {
            "at": t.created_at.isoformat(),
            "call": t.vapi_call_id[:12] + "…",
            "tool": t.tool_name,
            "ok": t.ok,
            "status": (t.result or {}).get("status"),
            "ms": t.duration_ms,
            "arguments": {k: v for k, v in (t.arguments or {}).items() if k not in ("phone",)},
        }
        for t in await db.scalars(q)
    ]
