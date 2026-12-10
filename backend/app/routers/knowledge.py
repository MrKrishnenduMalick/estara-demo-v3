"""Knowledge management: upload, index, verify, update, archive and test-search documents.

Uploaded documents start as *pending* and are never used by the voice agent until a person
with knowledge.verify marks them verified. A new version of a document goes back to pending."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.audit import record
from app.auth import CurrentUser, client_ip, require
from app.db import get_db
from app.knowledge import service as kb
from app.models import KnowledgeChunk, KnowledgeDocument, KnowledgeVerification, Property
from app.settings import get_settings

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
Db = Annotated[AsyncSession, Depends(get_db)]
Reader = Annotated[CurrentUser, Depends(require("knowledge.read"))]
Manager = Annotated[CurrentUser, Depends(require("knowledge.manage"))]
Verifier = Annotated[CurrentUser, Depends(require("knowledge.verify"))]


async def _doc(db: AsyncSession, doc_id: uuid.UUID) -> KnowledgeDocument:
    d = await db.get(KnowledgeDocument, doc_id)
    if d is None:
        raise HTTPException(404, "Document not found")
    return d


async def _code(db: AsyncSession, d: KnowledgeDocument) -> str | None:
    if not d.property_id:
        return None
    return await db.scalar(select(Property.property_code).where(Property.id == d.property_id))


async def _pages(
    file: UploadFile | None, text: str | None
) -> tuple[list[tuple[int | None, str]], str | None]:
    if file is not None and file.filename:
        limit = get_settings().upload_max_mb * 1024 * 1024
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"The file is larger than {get_settings().upload_max_mb} MB")
        try:
            return kb.extract_text(file.filename, data), file.filename
        except kb.KnowledgeError as exc:
            raise HTTPException(422, str(exc)) from None
    if text and text.strip():
        return [(None, text)], None
    raise HTTPException(422, "Attach a file or paste the text")


@router.get("/meta")
async def meta(_: Reader) -> dict[str, Any]:
    return {"types": list(vocab.KNOWLEDGE_TYPES), "statuses": list(vocab.KNOWLEDGE_STATUSES)}


@router.get("")
async def list_docs(
    db: Db,
    _: Reader,
    status: str | None = None,
    doc_type: str | None = None,
    q: str | None = None,
    archived: bool = False,
) -> dict[str, Any]:
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.archived.is_(archived))
    if status:
        stmt = stmt.where(KnowledgeDocument.status == status)
    if doc_type:
        stmt = stmt.where(KnowledgeDocument.doc_type == doc_type)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(KnowledgeDocument.title.ilike(like), KnowledgeDocument.category.ilike(like))
        )
    docs = list(await db.scalars(stmt.order_by(KnowledgeDocument.updated_at.desc()).limit(500)))
    codes = dict(
        (
            await db.execute(
                select(Property.id, Property.property_code).where(
                    Property.id.in_([d.property_id for d in docs if d.property_id])
                )
            )
        ).all()
    )
    counts = dict(
        (
            await db.execute(
                select(KnowledgeDocument.status, func.count())
                .where(KnowledgeDocument.archived.is_(False))
                .group_by(KnowledgeDocument.status)
            )
        ).all()
    )
    return {
        "items": [kb.doc_row(d, codes.get(d.property_id)) for d in docs],
        "counts": counts,
    }


@router.post("")
async def upload(
    request: Request,
    db: Db,
    user: Manager,
    title: Annotated[str, Form(max_length=200)],
    doc_type: Annotated[str, Form()] = "other",
    file: Annotated[UploadFile | None, File()] = None,
    text: Annotated[str | None, Form(max_length=400_000)] = None,
    category: Annotated[str | None, Form(max_length=48)] = None,
    property_code: Annotated[str | None, Form(max_length=40)] = None,
    city: Annotated[str | None, Form(max_length=80)] = None,
    locality: Annotated[str | None, Form(max_length=120)] = None,
    review_by: Annotated[date | None, Form()] = None,
    source: Annotated[str | None, Form(max_length=300)] = None,
) -> dict[str, Any]:
    pages, file_name = await _pages(file, text)
    prop = None
    if property_code:
        prop = await db.scalar(
            select(Property).where(Property.property_code == property_code.strip())
        )
        if prop is None:
            raise HTTPException(422, "No property with that code")
    try:
        doc = await kb.create(
            db,
            title=title,
            pages=pages,
            doc_type=doc_type,
            user=user.member,
            source=source or ("file upload" if file_name else "pasted text"),
            file_name=file_name,
            category=category,
            property_id=prop.id if prop else None,
            project_id=prop.project_id if prop else None,
            city=city or (prop.city if prop else None),
            locality=locality or (prop.locality if prop else None),
            review_by=review_by,
        )
    except kb.KnowledgeError as exc:
        raise HTTPException(422, str(exc)) from None
    await record(
        db,
        user.member,
        "knowledge.upload",
        entity="knowledge",
        entity_id=doc.id,
        detail={"title": doc.title, "chunks": doc.chunk_count},
        ip=client_ip(request),
    )
    await db.commit()
    return kb.doc_row(doc, property_code)


@router.get("/review")
async def needs_review(db: Db, _: Reader) -> list[dict[str, Any]]:
    """Verified documents that may be out of date, and pending ones awaiting review."""
    docs = list(
        await db.scalars(
            select(KnowledgeDocument).where(
                KnowledgeDocument.archived.is_(False),
                KnowledgeDocument.status.in_(["verified", "pending"]),
            )
        )
    )
    props = {
        p.id: p
        for p in await db.scalars(
            select(Property).where(Property.id.in_([d.property_id for d in docs if d.property_id]))
        )
    }
    out = []
    for d in docs:
        reasons = kb.freshness(d, props.get(d.property_id))
        if d.status == "pending":
            reasons = ["awaiting verification", *reasons]
        if reasons:
            out.append(kb.doc_row(d) | {"reasons": reasons})
    return out


@router.get("/{doc_id}")
async def get_doc(doc_id: uuid.UUID, db: Db, _: Reader) -> dict[str, Any]:
    d = await _doc(db, doc_id)
    chunks = await db.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.document_id == d.id)
        .order_by(KnowledgeChunk.ordinal)
        .limit(200)
    )
    reviews = await db.scalars(
        select(KnowledgeVerification)
        .where(KnowledgeVerification.document_id == d.id)
        .order_by(KnowledgeVerification.created_at.desc())
    )
    prop = await db.get(Property, d.property_id) if d.property_id else None
    return kb.doc_row(d, prop.property_code if prop else None) | {
        "warnings": kb.freshness(d, prop),
        "chunks_preview": [
            {"ordinal": c.ordinal, "section": c.section, "page": c.page, "text": c.text[:400]}
            for c in chunks
        ],
        "verifications": [
            {
                "version": v.version,
                "status": v.status,
                "note": v.note,
                "actor": v.actor_label,
                "at": v.created_at.isoformat(),
            }
            for v in reviews
        ],
    }


class DocPatch(BaseModel):
    title: str | None = Field(None, max_length=200)
    doc_type: str | None = None
    category: str | None = Field(None, max_length=48)
    city: str | None = Field(None, max_length=80)
    locality: str | None = Field(None, max_length=120)
    review_by: date | None = None


@router.patch("/{doc_id}")
async def patch_doc(doc_id: uuid.UUID, body: DocPatch, db: Db, user: Manager) -> dict[str, Any]:
    d = await _doc(db, doc_id)
    data = body.model_dump(exclude_unset=True)
    if "doc_type" in data and data["doc_type"] not in vocab.KNOWLEDGE_TYPES:
        raise HTTPException(422, "Unknown document type")
    for k, v in data.items():
        setattr(d, k, v)
    await record(
        db,
        user.member,
        "knowledge.update",
        entity="knowledge",
        entity_id=d.id,
        detail={"fields": sorted(data)},
    )
    await db.commit()
    return kb.doc_row(d, await _code(db, d))


@router.put("/{doc_id}/content")
async def new_version(
    doc_id: uuid.UUID,
    db: Db,
    user: Manager,
    file: Annotated[UploadFile | None, File()] = None,
    text: Annotated[str | None, Form(max_length=400_000)] = None,
) -> dict[str, Any]:
    d = await _doc(db, doc_id)
    pages, file_name = await _pages(file, text)
    try:
        changed = await kb.replace_content(db, d, pages, user=user.member, file_name=file_name)
    except kb.KnowledgeError as exc:
        raise HTTPException(422, str(exc)) from None
    await record(
        db,
        user.member,
        "knowledge.new_version",
        entity="knowledge",
        entity_id=d.id,
        detail={"version": d.version, "changed": changed},
    )
    await db.commit()
    return kb.doc_row(d, await _code(db, d)) | {"changed": changed}


class VerifyIn(BaseModel):
    status: str
    note: str | None = Field(None, max_length=2000)


@router.post("/{doc_id}/verify")
async def verify(doc_id: uuid.UUID, body: VerifyIn, db: Db, user: Verifier) -> dict[str, Any]:
    d = await _doc(db, doc_id)
    try:
        await kb.set_status(db, d, body.status, user=user.member, note=body.note)
    except kb.KnowledgeError as exc:
        raise HTTPException(422, str(exc)) from None
    await record(
        db,
        user.member,
        f"knowledge.{body.status}",
        entity="knowledge",
        entity_id=d.id,
        detail={"version": d.version},
    )
    await db.commit()
    return kb.doc_row(d, await _code(db, d))


@router.post("/{doc_id}/reindex")
async def reindex(doc_id: uuid.UUID, db: Db, user: Manager) -> dict[str, Any]:
    d = await _doc(db, doc_id)
    rebuilt = kb.stored_pages(d)
    try:
        n = await kb.index(db, d, rebuilt)
    except kb.KnowledgeError as exc:
        raise HTTPException(422, str(exc)) from None
    await record(db, user.member, "knowledge.reindex", entity="knowledge", entity_id=d.id)
    await db.commit()
    return kb.doc_row(d, await _code(db, d)) | {"chunks": n}


@router.post("/{doc_id}/archive")
async def archive(doc_id: uuid.UUID, db: Db, user: Manager) -> dict[str, Any]:
    d = await _doc(db, doc_id)
    d.archived = True
    await record(db, user.member, "knowledge.archive", entity="knowledge", entity_id=d.id)
    await db.commit()
    return kb.doc_row(d, await _code(db, d))


@router.post("/{doc_id}/restore")
async def restore(doc_id: uuid.UUID, db: Db, user: Manager) -> dict[str, Any]:
    d = await _doc(db, doc_id)
    d.archived = False
    await record(db, user.member, "knowledge.restore", entity="knowledge", entity_id=d.id)
    await db.commit()
    return kb.doc_row(d, await _code(db, d))


class SearchIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    property_code: str | None = Field(None, max_length=40)
    include_unverified: bool = False


@router.post("/search")
async def search(body: SearchIn, db: Db, _: Reader) -> dict[str, Any]:
    """Test what the voice agent would find. Unverified documents can be previewed here, but
    the agent itself only ever searches verified ones."""
    prop = None
    if body.property_code:
        prop = await db.scalar(select(Property).where(Property.property_code == body.property_code))
    return await kb.search(db, body.question, prop=prop, include_unverified=body.include_unverified)
