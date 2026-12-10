"""Vapi's door into ESTARA: the tool gateway (every Function tool calls it) and the events
endpoint (end-of-call report, status updates). Both check the shared secret.

Shapes follow docs.vapi.ai (tool-calls message with toolCallList; response
{"results": [{"toolCallId", "result"}]}; end-of-call-report with analysis and artifact)."""

from __future__ import annotations

import hmac
import json
import logging
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.crm import summary as summaries
from app.db import get_db
from app.integrations import tool_registry
from app.models import Call, CallSummary, ToolCall, VapiTool
from app.settings import get_settings
from app.vapi.tools import ToolContext

log = logging.getLogger("estara.vapi")
router = APIRouter(prefix="/api/vapi", tags=["vapi"])
CHECK_PREFIX = "estara-check-"
MAX_RESULT_CHARS = 3200


async def authorised(request: Request, db: Annotated[AsyncSession, Depends(get_db)]) -> None:
    """Vapi proves itself with the shared secret: from VAPI_WEBHOOK_SECRET, or the one the
    dashboard generated (sent by Vapi through the tool's credential or Authorization header)."""
    from app.integrations.vapi_manager import gateway_secret

    expected = await gateway_secret(db)
    if not expected:
        raise HTTPException(503, "Vapi is not configured on this server")
    got = request.headers.get("authorization", "")
    got = got[7:] if got.lower().startswith("bearer ") else request.headers.get("x-vapi-secret", "")
    if not hmac.compare_digest(got.encode(), expected.encode()):
        raise HTTPException(401, "Bad Vapi secret")


_rate: dict[str, deque[float]] = defaultdict(deque)


def too_many(call_id: str) -> bool:
    """A looping model must not hammer the database: cap tool calls per call per minute."""
    q, t = _rate[call_id], time.monotonic()
    while q and t - q[0] > 60:
        q.popleft()
    if len(q) >= get_settings().vapi_tool_calls_per_minute:
        return True
    q.append(t)
    if len(_rate) > 5000:  # forget idle calls
        for k in [k for k, v in _rate.items() if not v or t - v[-1] > 600]:
            _rate.pop(k, None)
    return False


def _as_dict(v: Any) -> dict[str, Any]:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            d = json.loads(v or "{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}
    return {}


def tool_calls_of(message: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    out = []
    for item in message.get("toolCallList") or []:
        item = _as_dict(item)
        fn = _as_dict(item.get("function"))
        name = fn.get("name") or item.get("name")
        args = _as_dict(fn.get("arguments", item.get("arguments")))
        if isinstance(item.get("id"), str) and isinstance(name, str):
            out.append((item["id"][:200], name, args))
    return out


async def call_for(
    db: AsyncSession,
    vapi_call: dict[str, Any],
    *,
    channel: str | None = None,
    ip: str | None = None,
) -> Call:
    call_id = str(vapi_call.get("id") or "")[:120] or "unknown"
    call = await db.scalar(select(Call).where(Call.vapi_call_id == call_id))
    if call is None:
        kind = str(vapi_call.get("type") or "")
        number = _as_dict(vapi_call.get("customer")).get("number")
        s = get_settings()
        call = Call(
            vapi_call_id=call_id,
            client_ip=ip,
            channel=channel or ("phone" if "Phone" in kind else "web"),
            caller_number=str(number)[:32] if number else None,
            data_source="demo" if s.demo_mode else "client",
        )
        db.add(call)
        await db.flush()
    return call


async def run_tool(
    db: AsyncSession,
    call: Call,
    tool_call_id: str,
    name: str,
    args: dict[str, Any],
    *,
    actor: str = "ai",
) -> dict[str, Any]:
    """Idempotent: the same tool-call id returns the stored answer."""
    stored = await db.scalar(
        select(ToolCall).where(
            ToolCall.vapi_call_id == call.vapi_call_id, ToolCall.tool_call_id == tool_call_id
        )
    )
    if stored is not None:
        return stored.result
    started = time.perf_counter()
    result: dict[str, Any]
    if too_many(call.vapi_call_id):
        result, ok = (
            {
                "status": "error",
                "message": "Too many lookups on this call.",
                "instruction": "Stop calling tools for a moment. Offer a callback.",
            },
            False,
        )
    else:
        try:
            async with db.begin_nested():
                result, ok = await tool_registry.dispatch(
                    ToolContext(db, call, actor),
                    tool_registry.internal_name_for(name) or name,
                    args,
                )
        except Exception:
            log.exception("tool %s failed", name)
            result = {
                "status": "error",
                "message": "Could not complete that just now.",
                "instruction": "Apologise briefly, offer a callback, and say the team "
                "will confirm.",
            }
            ok = False
    result = _jsonable(result)
    db.add(
        ToolCall(
            vapi_call_id=call.vapi_call_id,
            tool_call_id=tool_call_id,
            tool_name=name,
            arguments=_jsonable(args),
            result=result,
            ok=ok,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    return result


def _jsonable(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_jsonable(x) for x in v]
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.isoformat()
    return v


# Dropped first, in this order, when a result is too long for a voice agent to use quickly.
_LESS_IMPORTANT = (
    "compared_to_others",
    "talking_point",
    "budget_rule",
    "cap_text",
    "advantages",
    "amenities",
    "connectivity",
    "landmarks",
    "note",
)


def _without(v: Any, key: str) -> Any:
    if isinstance(v, dict):
        return {k: _without(x, key) for k, x in v.items() if k != key}
    if isinstance(v, list):
        return [_without(x, key) for x in v]
    return v


def _shorter_lists(v: Any, n: int) -> Any:
    if isinstance(v, dict):
        return {k: _shorter_lists(x, n) for k, x in v.items()}
    if isinstance(v, list):
        return [_shorter_lists(x, n) for x in v[:n]]
    return v


def encode(result: dict[str, Any]) -> str:
    """Always valid JSON, at most MAX_RESULT_CHARS: less important fields go first, then lists
    get shorter. (Cutting the text instead would hand the agent broken JSON.)"""

    def dump(v: Any) -> str:
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))

    text = dump(result)
    for key in _LESS_IMPORTANT:
        if len(text) <= MAX_RESULT_CHARS:
            return text
        result = _without(result, key)
        text = dump(result)
    for n in (3, 2, 1):
        if len(text) <= MAX_RESULT_CHARS:
            return text
        result = _shorter_lists(result, n)
        text = dump(result)
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return dump(
        {
            "status": result.get("status", "error"),
            "message": "The answer was too long; ask the caller to narrow it down.",
        }
    )


@router.post("/tools", dependencies=[Depends(authorised)])
async def tools(request: Request, db: Annotated[AsyncSession, Depends(get_db)]) -> dict:
    try:
        body = _as_dict(await request.json())
    except ValueError:
        raise HTTPException(400, "Body must be JSON") from None
    message = _as_dict(body.get("message"))
    if message.get("type") not in (None, "tool-calls"):
        return {"results": []}
    vapi_call = _as_dict(message.get("call"))
    check = str(vapi_call.get("id") or "").startswith(CHECK_PREFIX)
    call = await call_for(db, vapi_call)
    results = []
    names = []
    for tool_call_id, name, args in tool_calls_of(message):
        result = await run_tool(db, call, tool_call_id, name, args)
        names.append(name)
        results.append({"toolCallId": tool_call_id, "result": encode(result)})
    if check:
        await db.rollback()  # the demo check leaves nothing behind
    else:
        if names:  # evidence that these tools worked in a real call
            await db.execute(
                update(VapiTool)
                .where(VapiTool.name.in_([tool_registry.internal_name_for(n) or n for n in names]))
                .values(live_verified_at=datetime.now(UTC))
            )
        await db.commit()
    return {"results": results}


@router.post("/events", dependencies=[Depends(authorised)])
async def events(request: Request, db: Annotated[AsyncSession, Depends(get_db)]) -> dict:
    message = _as_dict(_as_dict(await request.json()).get("message"))
    kind = message.get("type")
    vapi_call = _as_dict(message.get("call"))
    if not vapi_call.get("id") or str(vapi_call["id"]).startswith(CHECK_PREFIX):
        return {"ok": True}
    call = await call_for(db, vapi_call)
    if kind == "status-update":
        if message.get("status") == "ended":
            call.status = "ended"
        elif message.get("status") == "forwarding":
            await transfer_progress(db, call, "forwarding", _destination(message))
    elif kind == "transfer-update":
        await transfer_progress(db, call, "forwarding", _destination(message))
    elif kind == "end-of-call-report":
        await finish_call(db, call, message)
        await settle_transfers(db, call, str(message.get("endedReason") or ""))
    await db.commit()
    return {"ok": True}


def _destination(message: dict[str, Any]) -> str | None:
    d = _as_dict(message.get("destination"))
    raw = d.get("number") or d.get("sipUri") or d.get("assistantName") or d.get("type")
    if not raw:
        return None
    raw = str(raw)
    # Never store a full phone number in the log: keep the last four digits.
    return ("…" + raw[-4:]) if raw.lstrip("+").isdigit() else raw[:64]


async def transfer_progress(db: AsyncSession, call: Call, status: str, dest: str | None) -> None:
    """Vapi reports that it started forwarding the call. That is not yet a confirmed
    connection: Vapi sends this before the transfer is attempted."""
    from app.models import TransferEvent

    event = await db.scalar(
        select(TransferEvent)
        .where(TransferEvent.call_id == call.id, TransferEvent.status == "requested")
        .order_by(TransferEvent.created_at.desc())
        .limit(1)
    )
    if event is None:
        event = TransferEvent(
            call_id=call.id,
            lead_id=call.lead_id,
            reason="transfer started by the assistant",
            status="requested",
        )
        db.add(event)
    event.status = status
    event.destination = dest or event.destination
    event.detail = "Vapi started forwarding the call (not yet confirmed as connected)."


async def settle_transfers(db: AsyncSession, call: Call, ended_reason: str) -> None:
    """At the end of the call: a forwarded call is recorded as transferred; a requested
    transfer that never happened is marked failed and gets a callback, so nobody is lost."""
    from app.crm import service as crm
    from app.models import Lead, TransferEvent
    from app.notify import notify

    events = list(
        await db.scalars(
            select(TransferEvent).where(
                TransferEvent.call_id == call.id,
                TransferEvent.status.in_(["requested", "forwarding"]),
            )
        )
    )
    forwarded = "forward" in ended_reason.lower() or "transfer" in ended_reason.lower()
    for ev in events:
        if forwarded and ev.status == "forwarding":
            ev.status = "transferred"
            ev.detail = f"Call ended with '{ended_reason}' (forwarded by Vapi)."
            continue
        ev.status = "failed"
        ev.detail = f"No completed transfer (call ended: {ended_reason or 'unknown'})."
        lead = await db.get(Lead, ev.lead_id) if ev.lead_id else None
        if lead is not None and ev.follow_up_id is None:
            task = await crm.add_follow_up(
                db,
                lead,
                "callback",
                note=f"Transfer did not complete: {ev.reason}",
                due_at=datetime.now(UTC),
                created_by="system",
            )
            await db.flush()
            ev.follow_up_id = task.id
            await notify(
                db,
                "handoff_failed",
                f"Transfer failed: {lead.full_name or 'buyer'}",
                f"Call back: {ev.reason}",
                lead=lead,
            )


def _parse_time(v: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")) if v else None
    except ValueError:
        return None


async def finish_call(db: AsyncSession, call: Call, message: dict[str, Any]) -> None:
    vapi_call = _as_dict(message.get("call"))
    artifact = _as_dict(message.get("artifact"))
    call.status = "ended"
    call.ended_reason = str(message.get("endedReason") or "")[:80] or None
    started = _parse_time(message.get("startedAt") or vapi_call.get("startedAt"))
    ended = _parse_time(message.get("endedAt") or vapi_call.get("endedAt"))
    call.ended_at = ended or datetime.now(UTC)
    if started:
        call.started_at = started
        call.duration_seconds = max(0, int((call.ended_at - started).total_seconds()))
    elif message.get("durationSeconds") is not None:
        call.duration_seconds = int(float(message["durationSeconds"]))
    cost = message.get("cost", vapi_call.get("cost"))
    if isinstance(cost, int | float):
        call.cost_usd = Decimal(str(round(cost, 4)))
    transcript = artifact.get("transcript") or message.get("transcript")
    if isinstance(transcript, str):
        call.transcript = transcript[:60_000]
        await audit_call(db, call)
    await write_summary(db, call, _as_dict(message.get("analysis") or vapi_call.get("analysis")))


async def audit_call(db: AsyncSession, call: Call) -> list[dict[str, Any]]:
    """Check what the assistant said against this call's records and tool results. Vapi's model
    speaks freely, so this cannot stop a wrong sentence; it flags the call for the team."""
    from app.engine import validate as V
    from app.models import Lead, LeadProperty, Property, SiteVisit
    from app.notify import notify

    ev = V.Evidence()
    for r in await db.scalars(select(ToolCall).where(ToolCall.vapi_call_id == call.vapi_call_id)):
        ev.texts.append(json.dumps(r.result or {}, default=str, ensure_ascii=False))
    codes = {x.get("code") for x in (call.state or {}).get("shortlist", [])}
    ids = []
    if call.lead_id:
        ids = list(
            await db.scalars(
                select(LeadProperty.property_id).where(LeadProperty.lead_id == call.lead_id)
            )
        )
        ev.visit_status = await db.scalar(
            select(SiteVisit.status)
            .where(SiteVisit.lead_id == call.lead_id)
            .order_by(SiteVisit.created_at.desc())
            .limit(1)
        )
    props = await db.scalars(
        select(Property).where(Property.id.in_(ids) | Property.property_code.in_(codes - {None}))
    )
    for p in props:
        ev.add_property(p)
    found = V.audit_transcript(call.transcript or "", ev)
    call.state = {**(call.state or {}), "audit": {"checked": True, "flags": found}}
    if found:
        lead = await db.get(Lead, call.lead_id) if call.lead_id else None
        await notify(
            db,
            "unsupported_claim",
            "A call needs a fact check",
            f"{len(found)} statement(s) had no support in our records, e.g. "
            f'"{found[0]["said"][:160]}"',
            lead=lead,
        )
    return found


async def write_summary(
    db: AsyncSession, call: Call, analysis: dict[str, Any] | None = None
) -> CallSummary:
    analysis = analysis or {}
    text, structured = await summaries.build(db, call)
    if analysis.get("structuredData"):
        structured["vapi_structured_data"] = analysis["structuredData"]
    if analysis.get("summary"):
        structured["vapi_summary"] = str(analysis["summary"])[:4000]
    row = await db.get(CallSummary, call.id)
    if row is None:
        row = CallSummary(call_id=call.id)
        db.add(row)
    row.summary = text
    row.structured = structured
    row.source = "backend+vapi" if analysis else "backend"
    return row
