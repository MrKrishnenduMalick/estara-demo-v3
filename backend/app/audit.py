"""Audit log: who did what. Never stores phone numbers, transcripts or secrets."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, TeamMember


async def record(
    db: AsyncSession,
    actor: TeamMember | str | None,
    action: str,
    *,
    entity: str | None = None,
    entity_id: object = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    if isinstance(actor, TeamMember):
        actor_id, label = actor.id, actor.email
    else:
        actor_id, label = None, actor or "system"
    db.add(
        AuditLog(
            actor_id=actor_id,
            actor_label=label,
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail=detail or {},
            ip=ip,
        )
    )
