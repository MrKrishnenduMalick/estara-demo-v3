"""Import: parse uploaded files, preview (nothing saved to properties yet), then commit as an
upsert on the stable property id, in chunks, with progress the dashboard can poll."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import sessionmaker
from app.imports.schema import FIELDS, auto_mapping, comparable, normalise
from app.models import Developer, ImportBatch, ImportRow, Project, Property, PropertyMedia

log = logging.getLogger("estara.import")
MAX_FILES, MAX_ROWS, CHUNK = 20, 20_000, 100


class ImportError_(ValueError):
    """A file that cannot be read at all (shown to the user as is)."""


def parse_file(name: str, content: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Records and the source columns seen."""
    text = content.decode("utf-8-sig", errors="strict") if content else ""
    lower = name.lower()
    if lower.endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ImportError_(f"{name}: not valid JSON ({exc.msg}, line {exc.lineno})") from None
        items = data.get("properties") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ImportError_(f'{name}: expected a list of properties or {{"properties": [...]}}')
        records = [i for i in items if isinstance(i, dict)]
        cols = sorted({k for r in records for k in r})
        return records, cols
    if lower.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ImportError_(f"{name}: the CSV has no header row")
        return [dict(r) for r in reader], list(reader.fieldnames)
    raise ImportError_(f"{name}: only .json and .csv files can be imported")


async def preview(
    db: AsyncSession,
    files: list[tuple[str, bytes]],
    *,
    user_id: uuid.UUID | None,
    data_source: str,
    mapping: dict[str, str] | None = None,
) -> ImportBatch:
    if not files:
        raise ImportError_("Choose at least one file")
    if len(files) > MAX_FILES:
        raise ImportError_(f"Up to {MAX_FILES} files at a time")
    parsed: list[tuple[str, list[dict[str, Any]]]] = []
    columns: list[str] = []
    for name, content in files:
        records, cols = parse_file(name, content)
        parsed.append((name, records))
        columns += [c for c in cols if c not in columns]
    total = sum(len(r) for _, r in parsed)
    if total == 0:
        raise ImportError_("The files contain no rows")
    if total > MAX_ROWS:
        raise ImportError_(f"Up to {MAX_ROWS:,} rows per import")

    detected = auto_mapping(columns)
    detected.update({k: v for k, v in (mapping or {}).items() if k in FIELDS and v})
    batch = ImportBatch(
        filenames=[n for n, _ in files],
        uploaded_by=user_id,
        data_source=data_source,
        mapping=detected,
        total=total,
    )
    db.add(batch)
    await db.flush()

    normalised: list[tuple[str, int, dict[str, Any], list[str]]] = []
    for name, records in parsed:
        for i, raw in enumerate(records, start=2 if name.lower().endswith(".csv") else 1):
            data, errs = normalise(raw, detected)
            normalised.append((name, i, data, errs))
    codes = [d["property_code"] for _, _, d, e in normalised if not e and d["property_code"]]
    existing = (
        {
            p.property_code: p
            for p in (
                await db.scalars(select(Property).where(Property.property_code.in_(codes)))
            ).unique()
        }
        if codes
        else {}
    )
    seen: set[str] = set()
    counts = dict(valid=0, invalid=0, duplicates=0, new=0, updates=0, unchanged=0)
    for name, rownum, data, errs in normalised:
        code = data.get("property_code")
        changes: list[str] = []
        if errs:
            action = "invalid"
            counts["invalid"] += 1
        elif code in seen:
            action = "duplicate"
            errs = [f"property_id {code} appears more than once in this import; first kept"]
            counts["duplicates"] += 1
        else:
            seen.add(code)
            counts["valid"] += 1
            current = existing.get(code)
            if current is None:
                action = "create"
                counts["new"] += 1
            else:
                changes = diff(current, data)
                action = "update" if changes else "unchanged"
                counts["updates" if changes else "unchanged"] += 1
        db.add(
            ImportRow(
                batch_id=batch.id,
                file_name=name,
                row_number=rownum,
                property_code=code,
                action=action,
                errors=errs,
                changes=changes,
                data=comparable(data) | {"images": data.get("images", [])},
                status="pending" if action in ("create", "update") else "skipped",
            )
        )
    for k, v in counts.items():
        setattr(batch, k, v)
    await db.commit()
    return batch


def current_values(p: Property) -> dict[str, Any]:
    return comparable(
        {
            "name": p.name,
            "developer_name": p.developer.name if p.developer else None,
            "project_name": p.project.name if p.project else None,
            "country": p.country,
            "city": p.city,
            "locality": p.locality,
            "address": p.address,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "location_source": p.location_source,
            "location_verified": p.location_verified,
            "property_type": p.property_type,
            "category": p.category,
            "listing_type": p.listing_type,
            "price_amount": p.price_amount,
            "currency": p.currency,
            "price_period": p.price_period,
            "bedrooms": p.bedrooms,
            "bathrooms": p.bathrooms,
            "area": p.area,
            "area_unit": p.area_unit,
            "carpet_area": p.carpet_area,
            "built_up_area": p.built_up_area,
            "furnishing": p.furnishing,
            "floor": p.floor,
            "total_floors": p.total_floors,
            "parking": p.parking,
            "construction_status": p.construction_status,
            "possession_date": p.possession_date,
            "availability": p.availability,
            "amenities": p.amenities,
            "connectivity": p.connectivity,
            "landmarks": p.landmarks,
            "lifestyle": p.lifestyle,
            "investment": p.investment,
            "buyer_profiles": p.buyer_profiles,
            "description": p.description,
            "features": p.features,
            "usps": p.usps,
            "advantages": p.advantages,
            "disadvantages": p.disadvantages,
            "talking_points": p.talking_points,
            "tags": p.tags,
            "demo_status": p.demo_status,
        }
    )


def diff(p: Property, data: dict[str, Any]) -> list[str]:
    now_v, new_v = current_values(p), comparable(data)
    return sorted(k for k in now_v if k in new_v and now_v[k] != new_v[k])


async def _developer(
    db: AsyncSession, name: str | None, source: str, cache: dict[str, Developer]
) -> Developer | None:
    if not name:
        return None
    if name not in cache:
        dev = await db.scalar(select(Developer).where(Developer.name == name))
        if dev is None:
            dev = Developer(name=name, data_source=source)
            db.add(dev)
            await db.flush()
        cache[name] = dev
    return cache[name]


async def _project(
    db: AsyncSession,
    dev: Developer | None,
    data: dict[str, Any],
    source: str,
    cache: dict[tuple, Project],
) -> Project | None:
    if not data.get("project_name") or dev is None:
        return None
    k = (dev.id, data["project_name"], data["city"])
    if k not in cache:
        proj = await db.scalar(
            select(Project).where(
                Project.developer_id == dev.id,
                Project.name == data["project_name"],
                Project.city == data["city"],
            )
        )
        if proj is None:
            proj = Project(
                developer_id=dev.id,
                name=data["project_name"],
                city=data["city"],
                country=data["country"],
                locality=data.get("locality"),
                data_source=source,
            )
            db.add(proj)
            await db.flush()
        cache[k] = proj
    return cache[k]


PROPERTY_FIELDS = [
    "name",
    "country",
    "city",
    "locality",
    "address",
    "latitude",
    "longitude",
    "location_source",
    "location_verified",
    "property_type",
    "category",
    "listing_type",
    "price_amount",
    "currency",
    "price_period",
    "price_usd",
    "bedrooms",
    "bathrooms",
    "area",
    "area_unit",
    "carpet_area",
    "built_up_area",
    "furnishing",
    "floor",
    "total_floors",
    "parking",
    "construction_status",
    "possession_date",
    "availability",
    "amenities",
    "connectivity",
    "landmarks",
    "lifestyle",
    "investment",
    "buyer_profiles",
    "description",
    "features",
    "usps",
    "advantages",
    "disadvantages",
    "talking_points",
    "tags",
    "demo_status",
]


def _from_row(row: ImportRow) -> dict[str, Any]:
    """Re-validate the stored preview data (types restored from JSON)."""
    data, _ = normalise(
        {
            "property_id": row.data["property_code"],
            "property_name": row.data["name"],
            "developer": row.data["developer_name"],
            "project_name": row.data["project_name"],
            "country": row.data["country"],
            "city": row.data["city"],
            "locality": row.data["locality"],
            "address": row.data["address"],
            "latitude": row.data.get("latitude"),
            "longitude": row.data.get("longitude"),
            "location_source": row.data.get("location_source"),
            "location_verified": row.data.get("location_verified", False),
            "property_type": row.data["property_type"],
            "property_category": row.data["category"],
            "listing_type": row.data["listing_type"],
            "price": row.data["price_amount"],
            "currency": row.data["currency"],
            "price_period": row.data["price_period"],
            "bedrooms": row.data["bedrooms"],
            "bathrooms": row.data["bathrooms"],
            "area": row.data["area"],
            "area_unit": row.data["area_unit"],
            "carpet_area": row.data["carpet_area"],
            "built_up_area": row.data["built_up_area"],
            "furnishing": row.data["furnishing"],
            "floor": row.data["floor"],
            "total_floors": row.data["total_floors"],
            "parking": row.data["parking"],
            "construction_status": row.data["construction_status"],
            "possession_date": row.data["possession_date"],
            "availability_status": row.data["availability"],
            "amenities": row.data["amenities"],
            "connectivity": row.data["connectivity"],
            "nearby_landmarks": row.data["landmarks"],
            "lifestyle": row.data["lifestyle"],
            "investment": row.data["investment"],
            "buyer_profile": row.data["buyer_profiles"],
            "description": row.data["description"],
            "main_features": row.data["features"],
            "unique_selling_points": row.data["usps"],
            "advantages": row.data["advantages"],
            "disadvantages": row.data["disadvantages"],
            "sales_talking_points": row.data["talking_points"],
            "tags": row.data["tags"],
            "image_references": row.data.get("images", []),
            "demo_status": row.data["demo_status"],
        }
    )
    return data


async def apply_rows(
    db: AsyncSession, batch: ImportBatch, rows: list[ImportRow], devs: dict, projs: dict
) -> None:
    codes = [r.property_code for r in rows]
    existing = {
        p.property_code: p
        for p in (
            await db.scalars(select(Property).where(Property.property_code.in_(codes)))
        ).unique()
    }
    for row in rows:
        try:
            async with db.begin_nested():
                data = _from_row(row)
                dev = await _developer(db, data["developer_name"], batch.data_source, devs)
                proj = await _project(db, dev, data, batch.data_source, projs)
                prop = existing.get(row.property_code)
                created = prop is None
                if created:
                    prop = Property(property_code=row.property_code)
                    db.add(prop)
                for f in PROPERTY_FIELDS:
                    value = data.get(f)
                    if f == "investment":  # JSONB: numbers as floats
                        value = {k: float(v) for k, v in (value or {}).items()}
                    setattr(prop, f, value)
                prop.developer_id = dev.id if dev else None
                prop.project_id = proj.id if proj else None
                prop.data_source = batch.data_source
                prop.import_batch_id = batch.id
                await db.flush()
                await db.execute(delete(PropertyMedia).where(PropertyMedia.property_id == prop.id))
                for i, ref in enumerate(data.get("images") or []):
                    db.add(
                        PropertyMedia(
                            property_id=prop.id,
                            ref=ref[:500],
                            sort=i,
                            kind="illustration" if ref.startswith("illustration:") else "photo",
                        )
                    )
                row.property_id = prop.id
                row.status = "done"
                if created:
                    batch.created += 1
                else:
                    batch.updated += 1
        except Exception as exc:  # one bad row must not stop the import
            log.warning("import row %s failed: %s", row.row_number, type(exc).__name__)
            row.status = "failed"
            row.errors = [*row.errors, f"could not be saved: {type(exc).__name__}"]
            batch.failed += 1
        batch.processed += 1


async def commit(batch_id: uuid.UUID) -> None:
    """Runs after the request returns; progress is visible on the batch."""
    async with sessionmaker()() as db:
        batch = await db.get(ImportBatch, batch_id)
        if batch is None or batch.status != "importing":
            return
        try:
            rows = list(
                await db.scalars(
                    select(ImportRow)
                    .where(ImportRow.batch_id == batch_id, ImportRow.status == "pending")
                    .order_by(ImportRow.file_name, ImportRow.row_number)
                )
            )
            devs: dict = {}
            projs: dict = {}
            for start in range(0, len(rows), CHUNK):
                await apply_rows(db, batch, rows[start : start + CHUNK], devs, projs)
                await db.commit()
                await asyncio.sleep(0)
            batch.status = "completed" if batch.failed == 0 else "completed_with_errors"
            batch.message = (
                f"{batch.created} created, {batch.updated} updated, "
                f"{batch.failed} failed, {batch.unchanged} unchanged, "
                f"{batch.invalid + batch.duplicates} skipped"
            )
        except Exception as exc:
            log.exception("import failed")
            await db.rollback()
            batch = await db.get(ImportBatch, batch_id)
            batch.status = "failed"
            batch.message = f"Import stopped: {type(exc).__name__}. Rows saved so far are kept."
        batch.finished_at = datetime.now(UTC)
        await db.commit()


async def start_commit(db: AsyncSession, batch: ImportBatch) -> None:
    if batch.status != "previewed":
        raise ImportError_(f"This import is already {batch.status}")
    if batch.new + batch.updates == 0:
        raise ImportError_("Nothing to import: every valid row is already up to date")
    batch.status = "importing"
    batch.started_at = datetime.now(UTC)
    await db.commit()
