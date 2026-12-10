"""Validate the demo dataset and write dataset_report.md + validation_report.json.

    python dataset/validate.py [folder]     # default: dataset/ESTARA_DEMO_DATA

Exit code 1 when anything is invalid, duplicated, or there are fewer than 1,000 records.
Counts in the report come from the files themselves, not from the generator."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "ESTARA_DEMO_DATA"
DEMO_STATUS = "FICTIONAL DEMO PROPERTY — NOT A REAL LISTING"
CURRENCIES = {"INR", "USD", "AED", "GBP", "EUR", "CAD", "SGD", "AUD"}
TYPES = {"apartment", "flat", "luxury_apartment", "penthouse", "villa", "independent_house",
         "duplex", "studio", "townhouse", "plot", "office", "retail", "investment_unit",
         "mixed_use"}
CATEGORIES = {"residential", "commercial", "land", "investment", "mixed_use"}
REQUIRED = ["property_id", "property_name", "project_name", "developer", "country", "city",
            "locality", "address", "property_type", "property_category", "listing_type", "price",
            "currency", "price_period", "area", "area_unit", "construction_status",
            "availability_status", "amenities", "connectivity", "description", "demo_status"]
ALL_FIELDS = REQUIRED + ["price_usd_approx", "bedrooms", "bathrooms", "carpet_area",
                         "built_up_area", "furnishing", "floor", "total_floors", "parking",
                         "possession_date", "nearby_landmarks", "lifestyle", "investment",
                         "buyer_profile", "main_features", "unique_selling_points",
                         "advantages", "disadvantages", "sales_talking_points", "tags",
                         "image_references", "data_source_type"]
BANDS = [(0, 50_000, "under $50k"), (50_000, 150_000, "$50k–150k"),
         (150_000, 400_000, "$150k–400k"), (400_000, 1_000_000, "$400k–1M"),
         (1_000_000, 3_000_000, "$1M–3M"), (3_000_000, 10**12, "over $3M")]


def check(r: dict) -> list[str]:
    errs = []
    for f in REQUIRED:
        if r.get(f) in (None, "", []):
            errs.append(f"missing {f}")
    if r.get("currency") not in CURRENCIES:
        errs.append(f"unknown currency {r.get('currency')}")
    if r.get("property_type") not in TYPES:
        errs.append(f"unknown property_type {r.get('property_type')}")
    if r.get("property_category") not in CATEGORIES:
        errs.append("unknown property_category")
    if r.get("listing_type") not in ("sale", "rent"):
        errs.append("listing_type must be sale or rent")
    if not isinstance(r.get("price"), (int, float)) or r["price"] <= 0:
        errs.append("price must be a positive number")
    if r.get("listing_type") == "rent" and r.get("price_period") != "month":
        errs.append("rent listings must have price_period month")
    if r.get("area_unit") not in ("sqft", "sqm") or not (r.get("area") or 0) > 0:
        errs.append("area and area_unit invalid")
    beds = r.get("bedrooms")
    if beds is not None and not (0 <= beds <= 10):
        errs.append("bedrooms out of range")
    if r.get("property_type") in ("plot", "office", "retail") and beds:
        errs.append("bedrooms on a non-residential type")
    status = r.get("construction_status")
    if status not in ("ready", "under_construction", "new_launch"):
        errs.append("unknown construction_status")
    pd = r.get("possession_date")
    if status != "ready" and not pd:
        errs.append("possession_date missing for an unfinished project")
    if pd:
        try:
            date.fromisoformat(pd)
        except ValueError:
            errs.append("possession_date is not a date")
    if r.get("availability_status") not in ("available", "limited", "sold_out", "on_hold"):
        errs.append("unknown availability_status")
    if r.get("demo_status") != DEMO_STATUS:
        errs.append("not marked as a fictional demo property")
    for f in ("amenities", "connectivity", "nearby_landmarks", "tags"):
        if f in r and not isinstance(r[f], list):
            errs.append(f"{f} must be a list")
    return errs


def main() -> int:
    records, files, parse_errors = [], {}, []
    for path in sorted(FOLDER.glob("properties_*/*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data["properties"]
            if data.get("count") != len(items):
                parse_errors.append(f"{path.name}: count field {data.get('count')} != {len(items)}")
        except (ValueError, KeyError) as exc:
            parse_errors.append(f"{path.name}: {exc}")
            continue
        files[str(path.relative_to(FOLDER))] = len(items)
        records += items
    csv_counts = {}
    for path in sorted((FOLDER / "csv").glob("*.csv")):
        with path.open(encoding="utf-8") as fh:
            csv_counts[path.name] = sum(1 for _ in csv.DictReader(fh))
    json_by_market = {Path(k).stem: v for k, v in files.items()}
    csv_mismatch = [k for k, v in csv_counts.items() if json_by_market.get(Path(k).stem) != v]

    invalid = {}
    for r in records:
        errs = check(r)
        if errs:
            invalid[r.get("property_id", "?")] = errs
    ids = Counter(r.get("property_id") for r in records)
    dup_ids = [i for i, n in ids.items() if n > 1]
    signature = Counter((r.get("city"), r.get("locality"), r.get("project_name"),
                         r.get("property_type"), r.get("bedrooms"), r.get("area"), r.get("price"))
                        for r in records)
    dup_records = sum(n - 1 for n in signature.values() if n > 1)
    descriptions = Counter(r.get("description") for r in records)
    dup_desc = sum(n - 1 for n in descriptions.values() if n > 1)
    names = Counter(r.get("property_name") for r in records)
    dup_names = sum(n - 1 for n in names.values() if n > 1)
    missing = Counter(f for r in records for f in ALL_FIELDS if f not in r)

    def band(r: dict) -> str:
        usd = r.get("price_usd_approx") or 0
        if r.get("price_period") == "month":
            return "rentals (monthly)"
        return next(lbl for lo, hi, lbl in BANDS if lo <= usd < hi)

    stats = {
        "total_records": len(records),
        "files": files, "csv_files": csv_counts, "csv_count_mismatches": csv_mismatch,
        "parse_errors": parse_errors,
        "by_country": dict(Counter(r["country"] for r in records).most_common()),
        "by_city": dict(Counter(r["city"] for r in records).most_common()),
        "by_property_type": dict(Counter(r["property_type"] for r in records).most_common()),
        "by_listing_type": dict(Counter(r["listing_type"] for r in records).most_common()),
        "by_currency": dict(Counter(r["currency"] for r in records).most_common()),
        "by_construction_status": dict(Counter(r["construction_status"] for r in records)
                                       .most_common()),
        "by_availability": dict(Counter(r["availability_status"] for r in records).most_common()),
        "by_price_band_usd": dict(Counter(band(r) for r in records).most_common()),
        "duplicate_ids": dup_ids, "duplicate_records": dup_records,
        "duplicate_descriptions": dup_desc, "duplicate_names": dup_names,
        "invalid_records": len(invalid), "invalid_examples": dict(list(invalid.items())[:20]),
        "missing_fields": dict(missing),
        "all_marked_fictional": all(r.get("demo_status") == DEMO_STATUS for r in records),
    }
    ok = (len(records) >= 1000 and not invalid and not dup_ids and dup_records == 0
          and dup_desc == 0 and not parse_errors and not csv_mismatch
          and stats["all_marked_fictional"])
    stats["result"] = "PASS" if ok else "FAIL"
    (FOLDER / "validation_report.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False)
                                                  + "\n", encoding="utf-8")

    def table(title: str, d: dict) -> str:
        rows = "\n".join(f"| {k} | {v} |" for k, v in d.items())
        return f"### {title}\n\n| Value | Records |\n| --- | --- |\n{rows}\n"

    md = [f"# ESTARA demo dataset: validation report\n",
          f"**Result: {stats['result']}**. {len(records)} records, every one marked "
          f"\"{DEMO_STATUS}\".\n",
          "| Check | Result |\n| --- | --- |",
          f"| Total records (≥ 1,000) | {len(records)} |",
          f"| Invalid records | {len(invalid)} |",
          f"| Duplicate ids | {len(dup_ids)} |",
          f"| Duplicate records (same city, project, type, bedrooms, area, price) | {dup_records} |",
          f"| Duplicate descriptions | {dup_desc} |",
          f"| Duplicate property names | {dup_names} |",
          f"| JSON parse errors | {len(parse_errors)} |",
          f"| CSV files whose row count differs from JSON | {len(csv_mismatch)} |",
          f"| Records missing an optional field | {sum(missing.values())} |\n",
          table("By country", stats["by_country"]), table("By city", stats["by_city"]),
          table("By property type", stats["by_property_type"]),
          table("By listing type", stats["by_listing_type"]),
          table("By currency", stats["by_currency"]),
          table("By price band (approximate USD, sale listings)", stats["by_price_band_usd"]),
          table("By construction status", stats["by_construction_status"]),
          table("By availability", stats["by_availability"]),
          table("Files (JSON)", files)]
    (FOLDER / "dataset_report.md").write_text("\n".join(md), encoding="utf-8")
    print(f"{stats['result']}: {len(records)} records, {len(invalid)} invalid, "
          f"{len(dup_ids)} duplicate ids, {dup_records} duplicate records, "
          f"{dup_desc} duplicate descriptions")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
