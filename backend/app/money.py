"""Prices: the original amount and currency are authoritative. USD is an approximation for
sorting and filtering across markets only, from a fixed, dated table (never spoken as a fact).

Spoken and displayed strings come from here, so the AI never formats a number itself."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

RATES_AS_OF = "2026-11-01"
# Approximate units of currency per 1 USD (demo table; update RATES_AS_OF when changed).
USD_RATES: dict[str, Decimal] = {
    "USD": Decimal("1"),
    "INR": Decimal("84.0"),
    "AED": Decimal("3.6725"),
    "GBP": Decimal("0.79"),
    "EUR": Decimal("0.93"),
    "CAD": Decimal("1.38"),
    "SGD": Decimal("1.34"),
    "AUD": Decimal("1.52"),
}
SYMBOLS = {
    "INR": "₹",
    "USD": "$",
    "GBP": "£",
    "EUR": "€",
    "AED": "AED ",
    "CAD": "CA$",
    "SGD": "S$",
    "AUD": "A$",
}
WORDS = {
    "INR": "rupees",
    "USD": "US dollars",
    "GBP": "pounds",
    "EUR": "euros",
    "AED": "dirhams",
    "CAD": "Canadian dollars",
    "SGD": "Singapore dollars",
    "AUD": "Australian dollars",
}


def to_usd(amount: Decimal | float | int, currency: str) -> Decimal:
    rate = USD_RATES.get(currency.upper())
    if rate is None:
        raise ValueError(f"unknown currency {currency}")
    return (Decimal(str(amount)) / rate).quantize(Decimal("1"), ROUND_HALF_UP)


def from_usd(usd: Decimal, currency: str) -> Decimal:
    return (usd * USD_RATES[currency.upper()]).quantize(Decimal("1"), ROUND_HALF_UP)


def _trim(d: Decimal, places: int = 2) -> str:
    q = d.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    s = f"{q:f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def short_price(amount: Decimal | float | int, currency: str, period: str = "total") -> str:
    """Display form: ₹1.25 Cr, ₹85 L, AED 1.8M, £640k, $3,200/mo."""
    a, cur = Decimal(str(amount)), currency.upper()
    sym = SYMBOLS.get(cur, cur + " ")
    suffix = "/mo" if period == "month" else ""
    if cur == "INR":
        if a >= 10_000_000:
            text = f"{sym}{_trim(a / 10_000_000)} Cr"
        elif a >= 100_000:
            text = f"{sym}{_trim(a / 100_000)} L"
        else:
            text = f"{sym}{int(a):,}"
    elif a >= 1_000_000:
        text = f"{sym}{_trim(a / 1_000_000)}M"
    elif a >= 10_000 and period != "month":
        text = f"{sym}{_trim(a / 1_000, 0)}k"
    else:
        text = f"{sym}{int(a):,}"
    return text + suffix


def spoken_price(amount: Decimal | float | int, currency: str, period: str = "total") -> str:
    """Words for the voice: '1.25 crore rupees', '1.8 million dirhams', '3,200 ... a month'."""
    a, cur = Decimal(str(amount)), currency.upper()
    word = WORDS.get(cur, cur)
    tail = " a month" if period == "month" else ""
    if cur == "INR":
        if a >= 10_000_000:
            return f"{_trim(a / 10_000_000)} crore rupees{tail}"
        if a >= 100_000:
            return f"{_trim(a / 100_000)} lakh rupees{tail}"
        return f"{int(a):,} rupees{tail}"
    if a >= 1_000_000:
        return f"{_trim(a / 1_000_000)} million {word}{tail}"
    if a >= 10_000 and period != "month":
        return f"{_trim(a / 1_000, 0)} thousand {word}{tail}"
    return f"{int(a):,} {word}{tail}"


def approx_usd_text(usd: Decimal | float | int) -> str:
    return "about " + short_price(usd, "USD")
