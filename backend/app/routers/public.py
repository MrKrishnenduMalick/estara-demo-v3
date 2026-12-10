"""Public demo endpoints (no sign-in): site configuration, the live-voice guard and the
simulated call. Rate-limited per visitor."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import client_ip
from app.crm.service import profile_text
from app.db import get_db
from app.integrations.vapi_manager import public_voice
from app.models import Call, Lead, Setting
from app.settings import get_settings
from app.sim import engine as sim
from app.vapi.prompt import first_message

router = APIRouter(prefix="/api/public", tags=["public"])
Db = Annotated[AsyncSession, Depends(get_db)]
_hits: dict[str, deque[float]] = defaultdict(deque)


def limited(key: str, n: int, window: int) -> bool:
    q, t = _hits[key], time.monotonic()
    while q and t - q[0] > window:
        q.popleft()
    if len(q) >= n:
        return True
    q.append(t)
    return False


@router.get("/config")
async def config(db: Db) -> dict[str, Any]:
    s = get_settings()
    accounts = None
    if s.demo_mode:
        accounts = [
            {"role": "Sales manager", "email": "manager@estara-demo.com"},
            {"role": "Sales agent", "email": "agent@estara-demo.com"},
        ]
    voice_paused = await _voice_paused(db)
    public_key, assistant_id = await public_voice(db)
    return {
        "company": s.company_name,
        "agent": s.agent_name,
        "demo_mode": s.demo_mode,
        "demo_accounts": accounts,
        "demo_password": s.demo_password.get_secret_value() if s.demo_mode else None,
        "voice": {
            "available": bool(public_key and assistant_id and s.live_voice_enabled)
            and not voice_paused,
            "reason": voice_paused
            or (
                None
                if public_key and assistant_id
                else "Live voice is not configured on this demo"
            ),
            "max_call_seconds": s.max_call_seconds,
        },
    }


async def _voice_paused(db: AsyncSession) -> str | None:
    s = get_settings()
    if not s.live_voice_enabled:
        return "Live voice is switched off; use the simulated call"
    row = await db.get(Setting, "voice_paused_until")
    if row and row.value and datetime.fromisoformat(row.value) > datetime.now(UTC):
        return "Live voice is paused (credit or daily limit reached); use the simulated call"
    today = await db.scalar(
        select(func.count())
        .select_from(Call)
        .where(
            Call.channel != "simulated", Call.started_at >= datetime.now(UTC) - timedelta(days=1)
        )
    )
    if (today or 0) >= s.voice_calls_per_day:
        return "Today's live-call limit is reached; use the simulated call"
    return None


@router.post("/voice/start")
async def voice_start(request: Request, db: Db) -> dict[str, Any]:
    """Asked by the website right before a live call: returns the public key and assistant
    only within the demo's limits."""
    s = get_settings()
    reason = await _voice_paused(db)
    public_key, assistant_id = await public_voice(db)
    if reason or not (public_key and assistant_id):
        raise HTTPException(409, reason or "Live voice is not configured")
    if limited(f"voice:{client_ip(request)}", s.voice_calls_per_ip_hour, 3600):
        raise HTTPException(429, "You've reached this hour's live calls; try the simulated call")
    return {
        "public_key": public_key,
        "assistant_id": assistant_id,
        "max_call_seconds": s.max_call_seconds,
    }


class VoiceError(BaseModel):
    message: str = Field(max_length=300)


@router.post("/voice/error")
async def voice_error(body: VoiceError, db: Db) -> dict[str, Any]:
    """The website reports a Vapi start error; a credit error pauses live voice for 6 hours."""
    if any(w in body.message.lower() for w in ("credit", "balance", "payment", "insufficient")):
        row = await db.get(Setting, "voice_paused_until")
        until = (datetime.now(UTC) + timedelta(hours=6)).isoformat()
        if row:
            row.value = until
        else:
            db.add(Setting(key="voice_paused_until", value=until))
        await db.commit()
        return {"paused": True}
    return {"paused": False}


class SimMessage(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/sim/start")
async def sim_start(request: Request, db: Db) -> dict[str, Any]:
    if limited(f"sim:{client_ip(request)}", 20, 3600):
        raise HTTPException(429, "Too many demo calls from here; try again in an hour")
    call = await sim.start(db, client_ip(request))
    s = get_settings()
    greeting = first_message()
    call.transcript = f"{s.agent_name}: {greeting}\n"
    await db.commit()
    return {"call_id": str(call.id), "reply": greeting}


@router.post("/sim/{call_id}/message")
async def sim_message(
    call_id: uuid.UUID, body: SimMessage, request: Request, db: Db
) -> dict[str, Any]:
    if limited(f"simmsg:{client_ip(request)}", 120, 3600):
        raise HTTPException(429, "Too many messages; try again later")
    call = await db.get(Call, call_id)
    if call is None or call.channel != "simulated" or call.status != "in_progress":
        raise HTTPException(404, "This simulated call has ended")
    if (call.transcript or "").count("\n") > 120:
        raise HTTPException(409, "This demo call is long enough; start a new one")
    engine_ = sim.Sim(db, call)
    reply, done = await engine_.turn(body.text)
    engine_.save()
    agent = get_settings().agent_name
    call.transcript = (call.transcript or "") + f"Caller: {body.text}\n{agent}: {reply}\n"
    summary = None
    if done:
        summary = await sim.finish(db, call)
    await db.commit()
    lead = await db.get(Lead, call.lead_id) if call.lead_id else None
    return {
        "reply": reply,
        "done": done,
        "tool_calls": engine_.tools,
        "profile": profile_text(lead) if lead else {},
        "temperature": lead.temperature if lead else None,
        "summary": summary,
    }


@router.post("/sim/{call_id}/end")
async def sim_end(call_id: uuid.UUID, db: Db) -> dict[str, Any]:
    call = await db.get(Call, call_id)
    if call is None or call.channel != "simulated":
        raise HTTPException(404, "Simulated call not found")
    if call.status == "ended":
        from app.models import CallSummary

        row = await db.get(CallSummary, call.id)
        return {
            "summary": row.summary if row else None,
            "structured": row.structured if row else {},
        }
    out = await sim.finish(db, call)
    await db.commit()
    return out
