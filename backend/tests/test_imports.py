"""The import system with the real dataset: preview, commit, upsert, errors, mapping, history."""

import asyncio
import csv
import io
import json

from conftest import AGENT, DATA, MANAGER, login
from sqlalchemy import func, select

from app.models import Property

KOLKATA = (DATA / "properties_india" / "properties_kolkata.json").read_bytes()
KOLKATA_CSV = (DATA / "csv" / "properties_kolkata.csv").read_bytes()


async def wait_done(client, h, batch_id) -> dict:  # noqa: ANN001
    for _ in range(100):
        b = (await client.get(f"/api/imports/{batch_id}", headers=h)).json()
        if b["status"] not in ("importing", "previewed"):
            return b
        await asyncio.sleep(0.1)
    raise AssertionError("import did not finish")


async def test_json_preview_commit_and_reimport(client, db) -> None:  # noqa: ANN001
    from app.demo import seed

    await seed.ensure_roles(db)
    await seed.ensure_people(db)
    await db.commit()
    h = await login(client, MANAGER)
    r = await client.post(
        "/api/imports",
        headers=h,
        files=[("files", ("properties_kolkata.json", KOLKATA, "application/json"))],
    )
    assert r.status_code == 200, r.text
    b = r.json()
    n = json.loads(KOLKATA)["count"]
    assert b["status"] == "previewed"
    assert b["counts"]["total"] == n and b["counts"]["valid"] == n and b["counts"]["new"] == n
    assert await db.scalar(select(func.count()).select_from(Property)) == 0  # preview saves none

    r = await client.post(f"/api/imports/{b['id']}/commit", headers=h)
    assert r.status_code == 200
    done = await wait_done(client, h, b["id"])
    assert done["status"] == "completed" and done["counts"]["created"] == n
    assert done["progress"] == 100
    assert await db.scalar(select(func.count()).select_from(Property)) == n

    # same file again: everything unchanged, nothing to import
    b2 = (
        await client.post(
            "/api/imports",
            headers=h,
            files=[("files", ("again.json", KOLKATA, "application/json"))],
        )
    ).json()
    assert b2["counts"]["unchanged"] == n and b2["counts"]["new"] == 0
    assert (await client.post(f"/api/imports/{b2['id']}/commit", headers=h)).status_code == 409

    # one price changed: exactly one update, by stable id
    data = json.loads(KOLKATA)
    data["properties"][0]["price"] += 100000
    b3 = (
        await client.post(
            "/api/imports",
            headers=h,
            files=[("files", ("changed.json", json.dumps(data).encode(), "application/json"))],
        )
    ).json()
    assert b3["counts"]["updates"] == 1 and b3["counts"]["unchanged"] == n - 1
    rows = (await client.get(f"/api/imports/{b3['id']}?action=update", headers=h)).json()
    assert rows["rows"][0]["changes"] == ["price_amount"]
    await client.post(f"/api/imports/{b3['id']}/commit", headers=h)
    assert (await wait_done(client, h, b3["id"]))["counts"]["updated"] == 1
    hist = (await client.get("/api/imports", headers=h)).json()
    assert len(hist) == 3


async def test_csv_with_aliases_invalid_and_duplicate_rows(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, MANAGER)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "ID",
            "Title",
            "Builder",
            "City",
            "Country",
            "Type",
            "For",
            "Price",
            "Currency",
            "Size",
            "Status",
            "Possession",
        ]
    )
    w.writerow(
        [
            "NEW-1",
            "Test flat",
            "Acme Demo",
            "Pune",
            "India",
            "flat",
            "sale",
            "9500000",
            "INR",
            "1100",
            "ready",
            "",
        ]
    )
    w.writerow(
        [
            "NEW-2",
            "Bad currency",
            "Acme Demo",
            "Pune",
            "India",
            "flat",
            "sale",
            "100",
            "XYZ",
            "900",
            "ready",
            "",
        ]
    )
    w.writerow(
        [
            "NEW-3",
            "No price",
            "Acme Demo",
            "Pune",
            "India",
            "flat",
            "sale",
            "",
            "INR",
            "900",
            "ready",
            "",
        ]
    )
    w.writerow(
        [
            "NEW-1",
            "Duplicate",
            "Acme Demo",
            "Pune",
            "India",
            "flat",
            "sale",
            "9500000",
            "INR",
            "1100",
            "ready",
            "",
        ]
    )
    w.writerow(
        [
            "NEW-4",
            "Building",
            "Acme Demo",
            "Pune",
            "India",
            "condo",
            "sale",
            "8000000",
            "INR",
            "900",
            "off-plan",
            "",
        ]
    )
    r = await client.post(
        "/api/imports",
        headers=h,
        files=[("files", ("mine.csv", buf.getvalue().encode(), "text/csv"))],
    )
    b = r.json()
    assert b["counts"] == b["counts"] | {
        "total": 5,
        "valid": 1,
        "invalid": 3,
        "duplicates": 1,
        "new": 1,
    }
    assert b["mapping"]["property_id"] == "ID" and b["mapping"]["developer"] == "Builder"
    rows = (await client.get(f"/api/imports/{b['id']}?action=invalid", headers=h)).json()["rows"]
    errors = " ".join(" ".join(r["errors"]) for r in rows)
    assert "currency 'XYZ'" in errors and "price is required" in errors
    assert "possession_date is required" in errors  # off-plan without a date
    report = await client.get(f"/api/imports/{b['id']}/errors.csv", headers=h)
    assert report.status_code == 200 and "NEW-2" in report.text and "NEW-1" in report.text


async def test_real_csv_export_imports_like_json(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, MANAGER)
    b = (
        await client.post(
            "/api/imports",
            headers=h,
            files=[("files", ("properties_kolkata.csv", KOLKATA_CSV, "text/csv"))],
        )
    ).json()
    assert b["counts"]["invalid"] == 0
    assert b["counts"]["unchanged"] == b["counts"]["total"]  # same data as the seeded JSON


async def test_mapping_rescues_unknown_columns(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, MANAGER)
    body = (
        "Ref,Listing title,Town,Nation,Kind,Deal,Asking,Ccy,SqFt,Stage\n"
        "M-1,Mapped flat,Pune,India,flat,sale,5000000,INR,800,ready\n"
    )
    files = [("files", ("m.csv", body.encode(), "text/csv"))]
    first = (await client.post("/api/imports", headers=h, files=files)).json()
    assert first["counts"]["invalid"] == 1
    mapping = {
        "property_id": "Ref",
        "property_name": "Listing title",
        "city": "Town",
        "country": "Nation",
        "property_type": "Kind",
        "listing_type": "Deal",
        "price": "Asking",
        "currency": "Ccy",
        "area": "SqFt",
        "construction_status": "Stage",
    }
    second = (
        await client.post(
            "/api/imports", headers=h, files=files, data={"mapping": json.dumps(mapping)}
        )
    ).json()
    assert second["counts"]["valid"] == 1


async def test_bad_files_and_permissions(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, MANAGER)
    r = await client.post(
        "/api/imports",
        headers=h,
        files=[("files", ("x.xlsx", b"PK..", "application/octet-stream"))],
    )
    assert r.status_code == 422 and "only .json and .csv" in r.json()["detail"]
    r = await client.post(
        "/api/imports", headers=h, files=[("files", ("x.json", b"{not json", "application/json"))]
    )
    assert r.status_code == 422 and "not valid JSON" in r.json()["detail"]
    agent = await login(client, AGENT)
    r = await client.post(
        "/api/imports", headers=agent, files=[("files", ("x.json", b"[]", "application/json"))]
    )
    assert r.status_code == 403
