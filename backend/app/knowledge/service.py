"""Company and project knowledge: documents, chunks, verification and evidence retrieval.

Retrieval is fail-closed:

1. Only documents a staff member has *verified* are searched (never unverified uploads, never
   AI-generated summaries or call transcripts).
2. The question is rewritten with real-estate synonyms (possession/handover, RERA/
   registration...) and, on a call, the property being discussed is used as a filter.
3. Candidates are scored with BM25 (keyword relevance) blended with character-trigram
   similarity (tolerates speech-to-text spelling errors), plus metadata boosts for the
   property, project and city in question.
4. A reranker keeps a passage only if it covers enough of the question's content words.
5. If nothing passes, the answer is "not_found": the agent says it has no confirmed answer.

Prices, availability, offers, possession and construction status change often; they are
answered from the property tables, never from documents, and the result says so.

No neural embedding model is used: none is configured for this project, and adding one would
mean an external API or a heavy dependency. The search interface allows adding one later."""

from __future__ import annotations

import hashlib
import io
import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeVerification,
    Property,
    TeamMember,
)

STOP = set(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "of",
        "to",
        "in",
        "on",
        "at",
        "by",
        "for",
        "with",
        "from",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "do",
        "does",
        "did",
        "can",
        "could",
        "should",
        "would",
        "will",
        "shall",
        "may",
        "might",
        "must",
        "i",
        "you",
        "he",
        "she",
        "it",
        "we",
        "they",
        "me",
        "my",
        "your",
        "our",
        "their",
        "this",
        "that",
        "these",
        "those",
        "there",
        "here",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "when",
        "where",
        "why",
        "how",
        "about",
        "into",
        "than",
        "then",
        "so",
        "not",
        "no",
        "yes",
        "any",
        "all",
        "some",
        "much",
        "many",
        "more",
        "most",
        "very",
        "just",
        "also",
        "please",
        "tell",
        "know",
        "want",
        "like",
        "get",
        "got",
        "give",
        "us",
        "let",
        "ok",
        "okay",
        "hi",
        "hello",
        "sir",
        "madam",
    ]
)
# Question filler: words that shape a question but are not what the answer must contain.
FILLER = {
    "long",
    "take",
    "takes",
    "need",
    "needs",
    "kind",
    "sort",
    "thing",
    "things",
    "exactly",
    "actually",
    "possible",
    "able",
    "much",
    "many",
    "happen",
    "happens",
}
SYNONYMS = {
    "possession": ["handover", "delivery", "completion"],
    "handover": ["possession"],
    "rera": ["registration", "regulatory"],
    "registration": ["rera", "stamp"],
    "price": ["cost", "rate"],
    "cost": ["price", "charges"],
    "emi": ["loan", "instalment"],
    "loan": ["emi", "bank", "finance", "mortgage"],
    "mortgage": ["loan"],
    "parking": ["car", "garage"],
    "maintenance": ["charges", "upkeep"],
    "booking": ["book", "token", "reserve"],
    "documents": ["document", "kyc", "papers"],
    "papers": ["documents"],
    "school": ["schools", "education"],
    "hospital": ["hospitals", "medical", "healthcare"],
    "amenities": ["facilities", "clubhouse"],
    "facilities": ["amenities"],
    "warranty": ["defect", "liability"],
    "refund": ["cancellation", "cancel"],
    "cancellation": ["refund"],
    "nri": ["overseas", "abroad"],
}
DYNAMIC_WORDS = {
    "price": "price",
    "cost": "price",
    "rate": "price",
    "available": "availability",
    "availability": "availability",
    "sold": "availability",
    "discount": "discount",
    "offer": "offer",
    "offers": "offer",
    "possession": "possession",
    "handover": "possession",
    "construction": "construction",
    "ready": "construction",
}
CHUNK_WORDS, OVERLAP = 140, 30
MIN_COVERAGE = 0.5
K1, B = 1.4, 0.75


class KnowledgeError(ValueError):
    pass


def stem(w: str) -> str:
    for suf in ("ing", "ies", "es", "ed", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 1]


def trigrams(text: str) -> Counter[str]:
    t = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    t = re.sub(r"\s+", " ", t).strip()
    return Counter(t[i : i + 3] for i in range(max(0, len(t) - 2)))


def _cos(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    return dot / (
        math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    )


def _match(term: str, terms: dict[str, Any]) -> str | None:
    """The chunk term matching a query term: exact, or sharing a stem of 5+ letters
    (cancel ~ cancellation, possess ~ possession)."""
    if term in terms:
        return term
    if len(term) >= 5:
        for t in terms:
            if len(t) >= 5 and (t.startswith(term) or term.startswith(t)):
                return t
    return None


def rewrite(question: str) -> tuple[list[str], list[str]]:
    """(content terms, expanded terms). Content terms are what a passage must cover."""
    base = [t for t in tokens(question) if t not in FILLER]
    expanded = list(base)
    for w in re.findall(r"[a-z0-9]+", question.lower()):
        for syn in SYNONYMS.get(w, []):
            expanded.append(stem(syn))
    return list(dict.fromkeys(base)), list(dict.fromkeys(expanded))


def dynamic_topics(question: str) -> list[str]:
    words = set(re.findall(r"[a-z]+", question.lower()))
    return sorted({t for w, t in DYNAMIC_WORDS.items() if w in words})


# ---------------------------------------------------------------- documents


def extract_text(file_name: str, data: bytes) -> list[tuple[int | None, str]]:
    """[(page, text)] from an upload. PDF pages keep their numbers for citations."""
    name = file_name.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [(i + 1, (pg.extract_text() or "")) for i, pg in enumerate(reader.pages)]
        except (PdfReadError, ValueError) as exc:
            raise KnowledgeError(f"Could not read this PDF ({exc})") from None
        if not any(t.strip() for _, t in pages):
            raise KnowledgeError(
                "No text found in this PDF (it may be scanned images). Upload a text PDF or "
                "paste the text instead."
            )
        return pages
    if name.endswith((".txt", ".md", ".markdown", ".csv")):
        for enc in ("utf-8", "utf-16", "latin-1"):
            try:
                return [(None, data.decode(enc))]
            except UnicodeDecodeError:
                continue
    raise KnowledgeError("Upload a PDF, .txt, .md or .csv file, or paste the text")


@dataclass
class Piece:
    ordinal: int
    section: str | None
    page: int | None
    text: str


def _windows(words: list[str]) -> list[str]:
    out, start = [], 0
    while start < len(words):
        out.append(" ".join(words[start : start + CHUNK_WORDS]))
        if start + CHUNK_WORDS >= len(words):
            break
        start += CHUNK_WORDS - OVERLAP
    return [w for w in out if w.strip()]


def _is_heading(line: str) -> str | None:
    m = re.match(r"^#{1,6}\s+(.+)$", line)
    if m:
        return m[1]
    if line and len(line.split()) <= 8 and not line.endswith("."):
        m = re.match(r"^([A-Z][A-Za-z0-9 &/,'()-]{2,80}):?$", line)
        if m:
            return m[1]
    return None


def chunk(pages: list[tuple[int | None, str]]) -> list[Piece]:
    """Split by headings and paragraphs, then into overlapping windows of ~140 words, keeping
    each window's section heading and page for the citation."""
    out: list[Piece] = []
    for page, text in pages:
        section: str | None = None
        buf: list[str] = []
        blocks: list[tuple[str | None, list[str]]] = []
        for line in text.splitlines():
            stripped = line.strip()
            heading = _is_heading(stripped)
            if heading:
                blocks.append((section, buf))
                section, buf = heading.strip().rstrip(":")[:200], []
            elif not stripped:
                if len(" ".join(buf).split()) >= CHUNK_WORDS // 2:
                    blocks.append((section, buf))
                    buf = []
            else:
                buf.append(stripped)
        blocks.append((section, buf))
        for sec, lines in blocks:
            for piece in _windows(" ".join(lines).split()):
                out.append(Piece(len(out), sec, page, piece))
    return out


def stored_pages(doc: KnowledgeDocument) -> list[tuple[int | None, str]]:
    return [(p[0], p[1]) for p in doc.pages or [] if isinstance(p, list) and len(p) == 2]


async def index(
    db: AsyncSession, doc: KnowledgeDocument, pages: list[tuple[int | None, str]]
) -> int:
    pieces = chunk(pages)
    if not pieces:
        raise KnowledgeError("The document has no text to index")
    await db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id))
    for p in pieces:
        terms = Counter(tokens(((p.section or "") + " ") * 2 + p.text))
        db.add(
            KnowledgeChunk(
                document_id=doc.id,
                ordinal=p.ordinal,
                section=p.section,
                page=p.page,
                text=p.text,
                terms=dict(terms),
                length=sum(terms.values()),
            )
        )
    doc.chunk_count, doc.indexed_at = len(pieces), datetime.now(UTC)
    doc.pages = [[pg, text] for pg, text in pages]
    await db.flush()
    return len(pieces)


def content_hash(pages: list[tuple[int | None, str]]) -> str:
    return hashlib.sha256("\n".join(t for _, t in pages).encode()).hexdigest()


async def create(
    db: AsyncSession,
    *,
    title: str,
    pages: list[tuple[int | None, str]],
    doc_type: str,
    user: TeamMember | None,
    source: str = "upload",
    file_name: str | None = None,
    category: str | None = None,
    property_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    city: str | None = None,
    locality: str | None = None,
    review_by: date | None = None,
) -> KnowledgeDocument:
    if doc_type not in vocab.KNOWLEDGE_TYPES:
        raise KnowledgeError(f"Document type must be one of: {', '.join(vocab.KNOWLEDGE_TYPES)}")
    doc = KnowledgeDocument(
        title=title.strip()[:200] or (file_name or "Untitled"),
        doc_type=doc_type,
        category=category,
        source=source[:300],
        file_name=file_name,
        content_hash=content_hash(pages),
        status="pending",  # never authoritative until a person verifies it
        property_id=property_id,
        project_id=project_id,
        city=city,
        locality=locality,
        review_by=review_by,
        uploaded_by=user.id if user else None,
    )
    db.add(doc)
    await db.flush()
    await index(db, doc, pages)
    return doc


async def replace_content(
    db: AsyncSession,
    doc: KnowledgeDocument,
    pages: list[tuple[int | None, str]],
    *,
    user: TeamMember,
    file_name: str | None = None,
) -> bool:
    """A new version goes back to pending: changed content must be verified again."""
    new_hash = content_hash(pages)
    if new_hash == doc.content_hash:
        return False
    doc.version += 1
    doc.content_hash, doc.status = new_hash, "pending"
    doc.verified_by = doc.verified_at = None
    doc.file_name = file_name or doc.file_name
    await index(db, doc, pages)
    db.add(
        KnowledgeVerification(
            document_id=doc.id,
            version=doc.version,
            status="pending",
            note="New version uploaded; needs verification",
            actor_id=user.id,
            actor_label=user.email,
        )
    )
    return True


async def set_status(
    db: AsyncSession, doc: KnowledgeDocument, status: str, *, user: TeamMember, note: str | None
) -> None:
    if status not in vocab.KNOWLEDGE_STATUSES or status == "pending":
        raise KnowledgeError("Status must be verified, rejected or outdated")
    if doc.archived:
        raise KnowledgeError("Archived documents cannot be verified")
    doc.status = status
    doc.verification_note = note
    if status == "verified":
        doc.verified_by, doc.verified_at = user.id, datetime.now(UTC)
    db.add(
        KnowledgeVerification(
            document_id=doc.id,
            version=doc.version,
            status=status,
            note=note,
            actor_id=user.id,
            actor_label=user.email,
        )
    )


def freshness(
    doc: KnowledgeDocument, prop: Property | None = None, today: date | None = None
) -> list[str]:
    """Reasons a verified document may be out of date."""
    today = today or date.today()
    out = []
    if doc.review_by and doc.review_by < today:
        out.append(f"review was due {doc.review_by.isoformat()}")
    if prop and doc.verified_at and prop.updated_at and prop.updated_at > doc.verified_at:
        out.append("the property's data changed after this document was verified")
    return out


# ---------------------------------------------------------------- retrieval


async def search(
    db: AsyncSession,
    question: str,
    *,
    prop: Property | None = None,
    city: str | None = None,
    doc_types: list[str] | None = None,
    limit: int = 3,
    include_unverified: bool = False,
) -> dict[str, Any]:
    content, expanded = rewrite(question)
    topics = dynamic_topics(question)
    base: dict[str, Any] = {"question": question, "dynamic_topics": topics}
    if prop is not None:
        base["authoritative_property_facts"] = _property_facts(prop)
    if not content:
        return base | {"status": "not_found", "reason": "no searchable words in the question"}
    q = (
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeDocument.archived.is_(False))
    )
    statuses = ["verified", "pending"] if include_unverified else ["verified"]
    q = q.where(KnowledgeDocument.status.in_(statuses))
    if doc_types:
        q = q.where(KnowledgeDocument.doc_type.in_(doc_types))
    # Metadata filter: company-wide documents, plus those about this property/project/city.
    if prop is not None:
        q = q.where(
            (KnowledgeDocument.property_id.is_(None)) | (KnowledgeDocument.property_id == prop.id)
        ).where(
            (KnowledgeDocument.project_id.is_(None))
            | (KnowledgeDocument.project_id == prop.project_id)
        )
    rows = (await db.execute(q.limit(5000))).all()
    if not rows:
        return base | {"status": "not_found", "reason": "no verified documents to search"}

    n = len(rows)
    avg_len = sum(c.length for c, _ in rows) / n or 1
    df: Counter[str] = Counter()
    for c, _ in rows:
        df.update(set(c.terms))
    qgrams = trigrams(" ".join(content))
    city = city or (prop.city if prop else None)
    scored = []
    for c, d in rows:
        tf = c.terms
        bm25 = 0.0
        for q in expanded:
            t = _match(q, tf)
            if t is None:
                continue
            f = tf[t]
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            weight = 1.0 if q in content else 0.6  # synonyms count, a little less
            bm25 += weight * idf * f * (K1 + 1) / (f + K1 * (1 - B + B * c.length / avg_len))
        fuzzy = _cos(qgrams, trigrams(c.text[:1500]))
        covered = sum(1 for t in content if _match(t, tf) or any(_match(x, tf) for x in _syns(t)))
        coverage = covered / len(content)
        boost = 0.0
        if prop is not None and d.property_id == prop.id:
            boost += 0.6
        if prop is not None and prop.project_id and d.project_id == prop.project_id:
            boost += 0.4
        if city and d.city and d.city.lower() == city.lower():
            boost += 0.2
        scored.append((bm25, fuzzy, coverage, boost, c, d))
    top_bm25 = max((s[0] for s in scored), default=0) or 1
    ranked = sorted(
        (
            ((0.7 * bm / top_bm25 + 0.3 * fz + bo) * (0.5 + cov), bm, cov, c, d)
            for bm, fz, cov, bo, c, d in scored
        ),
        key=lambda x: -x[0],
    )
    # Evidence validation: enough of the question must be in the passage itself.
    passed = [r for r in ranked if r[1] > 0 and r[2] >= MIN_COVERAGE]
    if not passed:
        best = ranked[0] if ranked else None
        return base | {
            "status": "not_found",
            "reason": "no verified passage covers the question"
            + (f" (best covered {round(best[2] * 100)}% of it)" if best else ""),
        }
    passages, seen_docs = [], Counter()
    for score, _bm, cov, c, d in passed:
        if seen_docs[d.id] >= 2:  # spread evidence over documents
            continue
        seen_docs[d.id] += 1
        passages.append(
            {
                "text": c.text[:700],
                "document": d.title,
                "document_id": str(d.id),
                "doc_type": d.doc_type,
                "version": d.version,
                "section": c.section,
                "page": c.page,
                "verification": d.status,
                "verified_at": d.verified_at.isoformat() if d.verified_at else None,
                "relevance": round(score, 3),
                "coverage": round(cov, 2),
                "freshness_warnings": freshness(d, prop),
            }
        )
        if len(passages) >= limit:
            break
    return base | {
        "status": "verified" if not include_unverified else "preview",
        "passages": passages,
    }


def _syns(t: str) -> list[str]:
    return [stem(s) for k, v in SYNONYMS.items() if stem(k) == t for s in v]


def _property_facts(p: Property) -> dict[str, Any]:
    from app.money import short_price

    return {
        "property": p.name,
        "price": short_price(p.price_amount, p.currency)
        + (" a month" if p.price_period == "month" else ""),
        "availability": vocab.AVAILABILITY.get(p.availability, p.availability),
        "construction_status": vocab.CONSTRUCTION.get(p.construction_status, p.construction_status),
        "possession": p.possession_date.strftime("%B %Y") if p.possession_date else None,
        "as_of": p.updated_at.date().isoformat() if p.updated_at else None,
        "source": "property database (authoritative for price, availability and possession)",
    }


def doc_row(d: KnowledgeDocument, prop_code: str | None = None) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "title": d.title,
        "doc_type": d.doc_type,
        "category": d.category,
        "source": d.source,
        "file_name": d.file_name,
        "version": d.version,
        "status": d.status,
        "property_code": prop_code,
        "project_id": str(d.project_id) if d.project_id else None,
        "city": d.city,
        "locality": d.locality,
        "review_by": d.review_by.isoformat() if d.review_by else None,
        "verified_at": d.verified_at.isoformat() if d.verified_at else None,
        "verification_note": d.verification_note,
        "archived": d.archived,
        "chunks": d.chunk_count,
        "indexed_at": d.indexed_at.isoformat() if d.indexed_at else None,
        "updated_at": d.updated_at.isoformat(),
        "created_at": d.created_at.isoformat(),
        "warnings": freshness(d),
    }
