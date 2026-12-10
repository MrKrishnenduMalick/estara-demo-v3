"""Team notifications: stored for the dashboard and, when NOTIFY_WEBHOOK_URL is set, posted as
JSON (for Slack, Teams, an email relay or a CRM). Delivery is best effort and never blocks or
breaks a call: the result is recorded on the notification. No phone numbers are sent."""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Lead, Notification
from app.settings import get_settings

log = logging.getLogger("estara.notify")
_pending: set[asyncio.Task[None]] = set()


async def notify(
    db: AsyncSession,
    kind: str,
    title: str,
    body: str = "",
    *,
    lead: Lead | None = None,
) -> Notification:
    n = Notification(
        kind=kind,
        title=title[:200],
        body=body[:4000],
        lead_id=lead.id if lead else None,
        assigned_to=lead.assigned_to if lead else None,
    )
    db.add(n)
    await db.flush()
    url = get_settings().notify_webhook_url
    if url:
        payload = {
            "kind": kind,
            "title": n.title,
            "body": n.body,
            "lead_id": str(lead.id) if lead else None,
            "lead_name": lead.full_name if lead else None,
            "notification_id": str(n.id),
        }
        n.delivered = "queued"
        task = asyncio.create_task(_post(url, payload, n.id))
        _pending.add(task)
        task.add_done_callback(_pending.discard)
    return n


async def _post(url: str, payload: dict[str, Any], notification_id: uuid.UUID) -> None:
    from app.db import sessionmaker

    try:
        async with httpx.AsyncClient(timeout=8) as http:
            r = await http.post(url, json=payload)
        result = "ok" if r.status_code < 300 else f"HTTP {r.status_code}"
    except httpx.HTTPError as exc:
        result = f"failed ({type(exc).__name__})"
    if result != "ok":
        log.warning("notification webhook: %s", result)
    try:
        async with sessionmaker()() as db:
            n = await db.get(Notification, notification_id)
            if n is not None:
                n.delivered = result
                await db.commit()
    except Exception:  # the notification row may belong to a rolled-back check call
        log.debug("could not record delivery result", exc_info=True)
