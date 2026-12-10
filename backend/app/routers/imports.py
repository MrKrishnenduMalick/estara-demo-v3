"""Import routes: upload and preview, mapping, commit with progress, history, error report."""

from __future__ import annotations

import csv
import io
import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record
from app.auth import CurrentUser, require
from app.db import get_db
from app.imports import service
from app.imports.schema import FIELDS, REQUIRED
from app.models import ImportBatch, ImportRow
from app.properties.engine import reset_medians
from app.settings import get_settings

router = APIRouter(prefix="/api/imports", tags=["imports"])
Db = Annotated[AsyncSession, Depends(get_db)]
Manager = Annotated[CurrentUser, Depends(require("imports.manage"))]


def batch_out(b: ImportBatch) -> dict[str, Any]:
    pending = b.new + b.updates
    return {
        "id": str(b.id),
        "filenames": b.filenames,
        "status": b.status,
        "data_source": b.data_source,
        "mapping": b.mapping,
        "counts": {
            k: getattr(b, k)
            for k in (
                "total",
                "valid",
                "invalid",
                "duplicates",
                "new",
                "updates",
                "unchanged",
                "processed",
                "created",
                "updated",
                "failed",
            )
        },
        "progress": round(100 * b.processed / pending) if pending else 100,
        "message": b.message,
        "created_at": b.created_at.isoformat(),
        "started_at": b.started_at.isoformat() if b.started_at else None,
        "finished_at": b.finished_at.isoformat() if b.finished_at else None,
    }


@router.get("/fields")
async def fields(_: Manager) -> dict[str, Any]:
    return {
        "fields": [{"name": f, "required": f in REQUIRED, "aliases": a} for f, a in FIELDS.items()]
    }


@router.post("")
async def upload(
    db: Db,
    user: Manager,
    files: Annotated[list[UploadFile], File()],
    data_source: Annotated[str, Form()] = "client",
    mapping: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    if data_source not in ("client", "demo"):
        raise HTTPException(422, "data_source must be client or demo")
    limit = get_settings().upload_max_mb * 1024 * 1024
    contents = []
    for f in files:
        data = await f.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(
                413, f"{f.filename} is larger than {get_settings().upload_max_mb} MB"
            )
        contents.append((f.filename or "upload", data))
    try:
        user_map = json.loads(mapping) if mapping else None
        if user_map is not None and not isinstance(user_map, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "mapping must be a JSON object of field -> column") from None
    try:
        batch = await service.preview(
            db, contents, user_id=user.member.id, data_source=data_source, mapping=user_map
        )
    except (service.ImportError_, UnicodeDecodeError) as exc:
        raise HTTPException(
            422, str(exc) if isinstance(exc, service.ImportError_) else "Files must be UTF-8 text"
        ) from None
    await record(
        db,
        user.member,
        "import.preview",
        entity="import",
        entity_id=batch.id,
        detail={"files": batch.filenames, "rows": batch.total},
    )
    await db.commit()
    return batch_out(batch)


@router.get("")
async def history(db: Db, _: Manager) -> list[dict[str, Any]]:
    rows = await db.scalars(select(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(100))
    return [batch_out(b) for b in rows]


@router.get("/{batch_id}")
async def detail(
    batch_id: uuid.UUID, db: Db, _: Manager, action: str | None = None, page: int = 1
) -> dict[str, Any]:
    b = await db.get(ImportBatch, batch_id)
    if b is None:
        raise HTTPException(404, "Import not found")
    q = select(ImportRow).where(ImportRow.batch_id == batch_id)
    if action:
        q = q.where(ImportRow.action == action)
    total = await db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = await db.scalars(
        q.order_by(ImportRow.file_name, ImportRow.row_number).offset((page - 1) * 50).limit(50)
    )
    return batch_out(b) | {
        "rows_total": total,
        "rows": [
            {
                "file": r.file_name,
                "row": r.row_number,
                "property_id": r.property_code,
                "action": r.action,
                "status": r.status,
                "errors": r.errors,
                "changes": r.changes,
                "name": r.data.get("name"),
                "city": r.data.get("city"),
                "price": r.data.get("price_amount"),
                "currency": r.data.get("currency"),
            }
            for r in rows
        ],
    }


@router.post("/{batch_id}/commit")
async def commit(
    batch_id: uuid.UUID, db: Db, user: Manager, background: BackgroundTasks
) -> dict[str, Any]:
    b = await db.get(ImportBatch, batch_id)
    if b is None:
        raise HTTPException(404, "Import not found")
    try:
        await service.start_commit(db, b)
    except service.ImportError_ as exc:
        raise HTTPException(409, str(exc)) from None
    await record(db, user.member, "import.commit", entity="import", entity_id=b.id)
    await db.commit()
    background.add_task(_run, b.id)
    return batch_out(b)


async def _run(batch_id: uuid.UUID) -> None:
    await service.commit(batch_id)
    reset_medians()


@router.post("/{batch_id}/cancel")
async def cancel(batch_id: uuid.UUID, db: Db, user: Manager) -> dict[str, Any]:
    b = await db.get(ImportBatch, batch_id)
    if b is None:
        raise HTTPException(404, "Import not found")
    if b.status != "previewed":
        raise HTTPException(409, f"This import is already {b.status}")
    b.status = "cancelled"
    await record(db, user.member, "import.cancel", entity="import", entity_id=b.id)
    await db.commit()
    return batch_out(b)


@router.get("/{batch_id}/errors.csv")
async def errors_csv(batch_id: uuid.UUID, db: Db, _: Manager) -> StreamingResponse:
    rows = await db.scalars(
        select(ImportRow)
        .where(
            ImportRow.batch_id == batch_id,
            ImportRow.action.in_(["invalid", "duplicate"]) | (ImportRow.status == "failed"),
        )
        .order_by(ImportRow.file_name, ImportRow.row_number)
    )
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["file", "row", "property_id", "action", "status", "errors"])
    for r in rows:
        w.writerow(
            [r.file_name, r.row_number, r.property_code, r.action, r.status, " | ".join(r.errors)]
        )
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="import-{batch_id}-errors.csv"'},
    )
