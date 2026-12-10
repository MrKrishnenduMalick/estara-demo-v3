"""AI agent status, Vapi tools management, settings, audit log and demo reset."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record
from app.auth import CurrentUser, client_ip, require
from app.db import get_db
from app.integrations import tool_registry
from app.models import AuditLog, Call, Setting, ToolCall, VapiTool
from app.settings import get_settings
from app.vapi import sync as vapi_sync
from app.vapi.prompt import PROMPT_VERSION, first_message, system_prompt

router = APIRouter(prefix="/api", tags=["admin"])
Db = Annotated[AsyncSession, Depends(get_db)]


@router.get("/agent")
async def agent(db: Db, _: Annotated[CurrentUser, Depends(require("agent.read"))]) -> dict:
    s = get_settings()
    usage = (
        await db.execute(
            select(
                ToolCall.tool_name,
                func.count(),
                func.avg(ToolCall.duration_ms),
                func.sum(func.cast(~ToolCall.ok, type_=_int())),
            ).group_by(ToolCall.tool_name)
        )
    ).all()
    return {
        "name": s.agent_name,
        "company": s.company_name,
        "prompt_version": PROMPT_VERSION,
        "first_message": first_message(),
        "system_prompt": system_prompt(),
        "voice": {
            "configured_in": "Vapi dashboard (model, voice, transcriber)",
            "assistant_id": s.vapi_assistant_id or None,
            "public_key_set": bool(s.vapi_public_key),
            "private_key_set": s.vapi_api_key is not None,
            "webhook_secret_set": s.vapi_webhook_secret is not None,
            "credential_id_set": bool(s.vapi_credential_id),
            "public_base_url": s.public_base_url or None,
            "live_voice_enabled": s.live_voice_enabled,
        },
        "limits": {
            "max_call_seconds": s.max_call_seconds,
            "voice_calls_per_day": s.voice_calls_per_day,
            "voice_calls_per_ip_hour": s.voice_calls_per_ip_hour,
            "demo_mode": s.demo_mode,
        },
        "tools": tool_registry.definitions(),
        "tool_usage": [
            {"tool": n, "calls": c, "avg_ms": int(a or 0), "errors": int(e or 0)}
            for n, c, a, e in usage
        ],
    }


def _int() -> Any:
    from sqlalchemy import Integer

    return Integer()


def tool_status(r: VapiTool | None, name: str) -> dict[str, Any]:
    return {
        "name": name,
        "vapi_tool_id": r.vapi_tool_id if r else None,
        "status": r.status if r else "not_synced",
        "attached": bool(r and r.attached),
        "last_synced_at": _iso(r.last_synced_at if r else None),
        "last_verified_at": _iso(r.last_verified_at if r else None),
        "problems": r.verify_detail if r else [],
        "last_test_at": _iso(r.last_test_at if r else None),
        "last_test_ok": r.last_test_ok if r else None,
        "live_verified_at": _iso(r.live_verified_at if r else None),
    }


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


@router.get("/tools")
async def tools(db: Db, _: Annotated[CurrentUser, Depends(require("agent.read"))]) -> dict:
    from app.integrations.vapi_manager import VapiManager

    rows = {r.name: r for r in await db.scalars(select(VapiTool))}
    status = await VapiManager(db).status()
    return {
        "ready": not status["missing"],
        "missing": status["missing"],
        "tools": [
            tool_status(rows.get(d["name"]), d["name"])
            | {"description": d["description"], "parameters": list(d["parameters"]["properties"])}
            for d in tool_registry.definitions()
        ]
        + [
            {
                "name": "endCall",
                "status": "vapi_native",
                "description": "Vapi's own hang-up tool, attached by the sync",
                "parameters": [],
            }
        ],
    }


@router.post("/tools/{action}")
async def tools_action(
    action: str,
    request: Request,
    db: Db,
    user: Annotated[CurrentUser, Depends(require("tools.manage"))],
) -> dict:
    """Kept for existing scripts; the Vapi integration page uses /api/admin/integrations/vapi."""
    from app.integrations.vapi_manager import IntegrationError, VapiManager

    if action not in ("sync", "verify", "test"):
        raise HTTPException(404, "Unknown action")
    manager = VapiManager(db)
    actor = user.member.email
    try:
        if action == "test":
            from httpx import ASGITransport

            cfg = await manager.config()
            transport = None if cfg.public_base_url else ASGITransport(app=request.app)
            url = None if cfg.public_base_url else "http://estara.local/api/vapi/tools"
            out = await manager.test_tools(actor, transport=transport, url=url)
        elif action == "sync":
            out = await manager.sync(actor)
        else:
            out = await manager.verify(actor)
    except (vapi_sync.VapiError, IntegrationError) as exc:
        raise HTTPException(409, str(exc)) from None
    await record(
        db, user.member, f"tools.{action}", ip=client_ip(request), detail={"ok": out.get("ok")}
    )
    await db.commit()
    return out


class SettingIn(BaseModel):
    value: Any


EDITABLE = {"faqs", "visit_rules", "business_hours", "company_profile"}


@router.get("/settings")
async def get_settings_route(
    db: Db, _: Annotated[CurrentUser, Depends(require("agent.read"))]
) -> dict:
    rows = {r.key: r.value for r in await db.scalars(select(Setting))}
    s = get_settings()
    return {
        "values": rows,
        "editable": sorted(EDITABLE),
        "environment": {
            "company_name": s.company_name,
            "agent_name": s.agent_name,
            "demo_mode": s.demo_mode,
            "cors_origins": s.origins,
        },
    }


@router.put("/settings/{key}")
async def put_setting(
    key: str,
    body: SettingIn,
    db: Db,
    user: Annotated[CurrentUser, Depends(require("settings.manage"))],
) -> dict:
    if key not in EDITABLE:
        raise HTTPException(404, "This setting cannot be edited here")
    if key == "faqs" and not (
        isinstance(body.value, list)
        and all(isinstance(f, dict) and f.get("q") and f.get("a") for f in body.value)
    ):
        raise HTTPException(422, "FAQs must be a list of {q, a}")
    row = await db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=body.value))
    else:
        row.value = body.value
    await record(db, user.member, "settings.update", entity="setting", entity_id=key)
    await db.commit()
    return {"ok": True}


@router.get("/audit")
async def audit(
    db: Db, _: Annotated[CurrentUser, Depends(require("audit.read"))], limit: int = 100
) -> list[dict]:
    rows = await db.scalars(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 500))
    )
    return [
        {
            "at": a.created_at.isoformat(),
            "actor": a.actor_label,
            "action": a.action,
            "entity": a.entity,
            "entity_id": a.entity_id,
            "detail": a.detail,
        }
        for a in rows
    ]


@router.post("/demo/reset")
async def demo_reset(
    request: Request, db: Db, user: Annotated[CurrentUser, Depends(require("demo.reset"))]
) -> dict:
    if not get_settings().demo_mode:
        raise HTTPException(409, "Demo reset is only available in demo mode")
    from app.demo import seed

    await record(db, user.member, "demo.reset", ip=client_ip(request))
    await db.commit()
    return await seed.reset_demo()


# ---------------------------------------------------------------- health and scheduler


health = APIRouter(prefix="/api", tags=["health"])


@health.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@health.get("/health")
async def health_route(db: Db) -> dict[str, Any]:
    try:
        rev = await db.scalar(text("select version_num from alembic_version"))
        db_ok = "ok"
    except Exception:
        rev, db_ok = None, "error"
    s = get_settings()
    return {
        "status": "ok" if db_ok == "ok" else "degraded",
        "database": db_ok,
        "migration": rev,
        "demo_mode": s.demo_mode,
        "vapi_configured": s.vapi_ready,
    }


def _internal(request: Request) -> None:
    secret = get_settings().internal_secret
    got = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if secret is None or not hmac.compare_digest(got.encode(), secret.get_secret_value().encode()):
        raise HTTPException(401, "Bad internal secret")


@health.post("/internal/ping", dependencies=[Depends(_internal)])
async def ping(db: Db) -> dict[str, Any]:
    """Called by Supabase pg_cron every 10 minutes: keeps the API and database awake, and
    applies the transcript retention setting."""
    from sqlalchemy import update

    n = await db.scalar(
        select(func.count())
        .select_from(Call)
        .where(Call.started_at >= datetime.now(UTC) - timedelta(days=1))
    )
    purged = 0
    days = get_settings().transcript_retention_days
    if days:
        res = await db.execute(
            update(Call)
            .where(
                Call.transcript.is_not(None),
                Call.started_at < datetime.now(UTC) - timedelta(days=days),
            )
            .values(transcript=None)
        )
        purged = res.rowcount or 0
        await db.commit()
    return {"ok": True, "calls_24h": n, "transcripts_purged": purged}


@health.post("/internal/demo-reset", dependencies=[Depends(_internal)])
async def internal_reset() -> dict[str, Any]:
    if not get_settings().demo_mode:
        raise HTTPException(409, "Demo reset is only available in demo mode")
    from app.demo import seed

    return await seed.reset_demo()
