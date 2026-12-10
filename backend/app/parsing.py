"""Turn spoken or typed amounts into numbers: '80 lakh', '1.2 crore', 'AED 2 million',
'$650k', '3,500 a month'. Used by the tools (voice models often send words) and the simulator."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

MULT = {
    "crore": Decimal(10_000_000),
    "cr": Decimal(10_000_000),
    "lakh": Decimal(100_000),
    "lakhs": Decimal(100_000),
    "lac": Decimal(100_000),
    "lacs": Decimal(100_000),
    "l": Decimal(100_000),
    "million": Decimal(1_000_000),
    "mn": Decimal(1_000_000),
    "m": Decimal(1_000_000),
    "billion": Decimal(1_000_000_000),
    "k": Decimal(1000),
    "thousand": Decimal(1000),
}
CURRENCY_WORDS = {
    "₹": "INR",
    "rs": "INR",
    "inr": "INR",
    "rupee": "INR",
    "rupees": "INR",
    "$": "USD",
    "usd": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "aed": "AED",
    "dirham": "AED",
    "dirhams": "AED",
    "£": "GBP",
    "gbp": "GBP",
    "pound": "GBP",
    "pounds": "GBP",
    "€": "EUR",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "cad": "CAD",
    "sgd": "SGD",
    "aud": "AUD",
    "s$": "SGD",
    "a$": "AUD",
    "ca$": "CAD",
}
AMOUNT = re.compile(
    r"(?P<cur1>₹|\$|£|€|s\$|a\$|ca\$|rs\.?|inr|usd|aed|gbp|eur|cad|sgd|aud)?\s*"
    r"(?P<num>\d+(?:[.,]\d+)*)\s*"
    r"(?P<mult>crores?|cr|lakhs?|lacs?|lac|l|million|mn|m|billion|k|thousand)?\b\s*"
    r"(?P<cur2>rupees?|dollars?|dirhams?|pounds?|euros?|inr|usd|aed|gbp|eur|cad|sgd|aud)?",
    re.IGNORECASE,
)


def parse_amount(
    text: str | int | float | None, default_currency: str | None = None
) -> tuple[Decimal | None, str | None]:
    if text is None:
        return None, default_currency
    if isinstance(text, int | float):
        return Decimal(str(text)), default_currency
    best = None
    for m in AMOUNT.finditer(str(text)):
        if m.group("mult") or m.group("cur1") or m.group("cur2") or len(m.group("num")) >= 4:
            best = m
            break
    if best is None:
        return None, default_currency
    raw = best.group("num")
    raw = raw.replace(",", "") if raw.count(",") >= 1 and "." not in raw[-3:] else raw
    try:
        value = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None, default_currency
    mult = (best.group("mult") or "").lower()
    mult = mult.rstrip("s") if mult not in ("l",) else mult
    if mult in ("crore",):
        mult = "crore"
    value *= MULT.get(mult, MULT.get(mult + "s", Decimal(1))) if mult else Decimal(1)
    cur_word = (best.group("cur1") or best.group("cur2") or "").lower().rstrip(".")
    currency = CURRENCY_WORDS.get(cur_word) or (
        "INR" if mult in ("crore", "cr", "lakh", "lac", "l") else default_currency
    )
    return value, currency


def parse_int(text: object) -> int | None:
    if text is None:
        return None
    m = re.search(r"\d+", str(text))
    return int(m.group()) if m else None
