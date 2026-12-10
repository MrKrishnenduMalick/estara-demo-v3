"""Buyer qualification: fixed, explainable rules (never the AI). Each factor shows its points
so a salesperson can see why a lead is HOT, WARM or COLD."""

from __future__ import annotations

from typing import Any

from app.models import BuyerPreferences

HOT, WARM = 70, 40


def qualify(
    p: BuyerPreferences | None,
    *,
    visit_requested: bool = False,
    buying_signals: int = 0,
    objections: int = 0,
) -> tuple[int, str, list[dict[str, Any]]]:
    factors: list[dict[str, Any]] = []

    def add(name: str, points: int, maximum: int, reason: str) -> None:
        factors.append({"factor": name, "points": points, "max": maximum, "reason": reason})

    p = p or BuyerPreferences()
    t = p.timeline_months
    if t is None:
        add("Timeline", 0, 25, "no timeline yet")
    elif t <= 3:
        add("Timeline", 25, 25, f"wants to buy within {t} month{'s' if t != 1 else ''}")
    elif t <= 6:
        add("Timeline", 18, 25, f"within {t} months")
    elif t <= 12:
        add("Timeline", 10, 25, "within a year")
    else:
        add("Timeline", 3, 25, "more than a year away")

    if p.budget_amount and p.budget_type in ("fixed", "maximum", "preferred", "flexible"):
        add("Budget", 20, 20, f"budget stated ({p.budget_type})")
    elif p.budget_amount:
        add("Budget", 12, 20, "budget mentioned, not confirmed")
    else:
        add("Budget", 0, 20, "no budget yet")

    known = sum(
        bool(x)
        for x in (
            p.cities or p.localities,
            p.property_types,
            p.bedrooms_min is not None or p.area_min,
        )
    )
    add("Requirement clarity", known * 5, 15, f"{known} of 3 known (location, type, size)")

    if visit_requested:
        add("Site visit", 20, 20, "visit requested")
    elif p.site_visit_interest:
        add("Site visit", 12, 20, "open to a visit")
    else:
        add("Site visit", 0, 20, "no visit interest yet")

    fin = {
        "own_funds": (10, "paying from own funds"),
        "loan_approved": (10, "loan approved"),
        "loan_needed": (5, "needs a loan"),
        "undecided": (2, "financing not decided"),
    }
    pts, why = fin.get(p.financing or "", (0, "financing not discussed"))
    add("Financing", pts, 10, why)

    if p.decision_makers_involved:
        add("Decision makers", 10, 10, "all decision makers involved")
    elif p.decision_makers:
        add("Decision makers", 5, 10, f"needs: {p.decision_makers}")
    else:
        add("Decision makers", 0, 10, "not discussed")

    bonus = min(10, buying_signals * 3) - min(6, objections * 2)
    if bonus:
        add(
            "Signals and objections",
            bonus,
            10,
            f"{buying_signals} buying signal(s), {objections} objection(s)",
        )

    score = max(0, min(100, sum(f["points"] for f in factors)))
    temperature = "hot" if score >= HOT else "warm" if score >= WARM else "cold"
    return score, temperature, factors
