"""Dataset validity, price formatting and amount parsing."""

import json
import subprocess
import sys
from decimal import Decimal

from conftest import DATA, ROOT

from app.money import short_price, spoken_price, to_usd
from app.parsing import parse_amount


def test_shipped_dataset_passes_validation() -> None:
    r = subprocess.run(
        [sys.executable, str(ROOT / "dataset" / "validate.py"), str(DATA)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    report = json.loads((DATA / "validation_report.json").read_text())
    assert report["result"] == "PASS"
    assert report["total_records"] >= 1000
    assert report["duplicate_ids"] == [] and report["duplicate_records"] == 0
    assert report["all_marked_fictional"] is True
    assert len(report["by_country"]) >= 6 and len(report["by_currency"]) >= 6


def test_generator_is_deterministic(tmp_path) -> None:
    sys.path.insert(0, str(ROOT / "dataset"))
    import generate  # noqa: PLC0415

    a, b = generate.build(), generate.build()
    assert [r["property_id"] for r in a] == [r["property_id"] for r in b]
    assert a[10]["price"] == b[10]["price"]


def test_prices_are_formatted_per_currency() -> None:
    assert short_price(12_500_000, "INR") == "₹1.25 Cr"
    assert short_price(8_500_000, "INR") == "₹85 L"
    assert short_price(1_800_000, "AED") == "AED 1.8M"
    assert short_price(640_000, "GBP") == "£640k"
    assert short_price(3200, "USD", "month") == "$3,200/mo"
    assert spoken_price(12_500_000, "INR") == "1.25 crore rupees"
    assert spoken_price(2_000_000, "AED") == "2 million dirhams"
    assert spoken_price(3200, "USD", "month") == "3,200 US dollars a month"
    assert to_usd(84_000, "INR") == Decimal("1000")


def test_spoken_amounts_are_parsed() -> None:
    assert parse_amount("about 80 lakh") == (Decimal("8000000"), "INR")
    assert parse_amount("1.2 crore max") == (Decimal("12000000"), "INR")
    assert parse_amount("AED 2 million") == (Decimal("2000000"), "AED")
    assert parse_amount("2 million dirhams") == (Decimal("2000000"), "AED")
    assert parse_amount("$650k") == (Decimal("650000"), "USD")
    assert parse_amount("£450,000") == (Decimal("450000"), "GBP")
    assert parse_amount("no idea") == (None, None)
