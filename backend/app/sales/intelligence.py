"""ESTARA real-estate sales decision library.

The library is backend business logic, not another model/API. It creates 550 scenario
records from 110 objection/question/situation archetypes and five buyer contexts. The
scenario resolver is deterministic and returns safe next-action guidance plus a resumable
tree-stack contract for Vapi to carry between calls.
"""

from __future__ import annotations

from typing import Any

BUYER_CONTEXTS = (
    "first_time_buyer",
    "family_home",
    "young_professional",
    "investor",
    "relocating_buyer",
)

ARCHETYPES: dict[str, list[dict[str, Any]]] = {
    "price_value": [
        (
            "too_expensive",
            ["too expensive", "price is too high", "overpriced", "not worth the price"],
            "Clarify whether the concern is affordability, value, or negotiation. Use verified price breakdown and comparison; never invent discounts.",  # noqa: E501
        ),
        (
            "budget_limit",
            ["over my budget", "beyond my budget", "cannot afford", "can't afford"],
            "Respect the stated ceiling. Search within the limit and do not pressure the buyer to stretch.",  # noqa: E501
        ),
        (
            "discount_request",
            ["discount", "reduce the price", "lower the price", "negotiate"],
            "Check whether a recorded offer or negotiation policy exists. If absent, arrange staff confirmation.",  # noqa: E501
        ),
        (
            "value_doubt",
            ["justify the price", "why so costly", "why is it expensive"],
            "Explain only verified differentiators and compare price per area with available comparable data",  # noqa: E501
        ),
        (
            "hidden_costs",
            ["hidden charges", "additional charges", "extra costs", "total cost"],
            "Retrieve stored charges. If incomplete, identify unknown costs and request an itemised quote from staff",  # noqa: E501
        ),
        (
            "cheaper_competitor",
            ["cheaper elsewhere", "other broker cheaper", "less expensive property"],
            "Ask what the alternative includes, then compare equivalent unit, area, charges, status and location",  # noqa: E501
        ),
        (
            "emi_concern",
            ["emi too high", "monthly payment", "monthly instalment", "loan payment"],
            "Use an affordability calculator only with stated assumptions; recommend lender confirmation",  # noqa: E501
        ),
        (
            "down_payment",
            ["down payment", "booking amount", "initial payment"],
            "Retrieve verified booking/payment information; do not invent payment plans",
        ),
        (
            "price_per_area",
            ["price per square", "price per sqft", "rate per square"],
            "Calculate from stored price and area with units clearly stated",
        ),
        (
            "budget_stretch",
            ["stretch my budget", "increase my budget", "slightly higher"],
            "Confirm buyer permission and whether budget is flexible before searching above it",
        ),
    ],
    "trust_verification": [
        (
            "builder_trust",
            ["trust the builder", "builder reputation", "developer reputation"],
            "Share verified developer/project facts and unknowns; offer documentation review",
        ),
        (
            "listing_authenticity",
            ["is this genuine", "real listing", "fake listing", "is it real"],
            "State demo/source status and verification date; never present synthetic records as real listings",  # noqa: E501
        ),
        (
            "legal_status",
            ["legal approval", "legally approved", "title clear", "legal dispute"],
            "Retrieve verified documents/status; if unavailable, escalate to qualified staff",
        ),
        (
            "rera",
            ["rera", "registration number", "registered project"],
            "Provide only verified registration details; otherwise say verification is pending",
        ),
        (
            "documents",
            ["documents", "paperwork", "agreement", "sale deed"],
            "List verified available documents and arrange a document review; no legal advice",
        ),
        (
            "construction_quality",
            ["construction quality", "quality of construction", "materials"],
            "Use verified specs, inspection reports or media; never infer hidden quality",
        ),
        (
            "promises",
            ["you promised", "salesperson promised", "guarantee"],
            "Check recorded notes and call history; acknowledge discrepancies and arrange correction",  # noqa: E501
        ),
        (
            "privacy",
            ["my data", "privacy", "personal information"],
            "Explain only configured privacy practices and record consent/preferences",
        ),
        (
            "complaint",
            ["complaint", "angry", "wrong information", "misleading"],
            "Apologise, capture the issue, avoid defensiveness and escalate",
        ),
        (
            "human_request",
            ["human", "real person", "sales manager", "agent call me"],
            "Create callback/escalation via configured workflow; do not claim a transfer unless completed",  # noqa: E501
        ),
    ],
    "location_connectivity": [
        (
            "commute",
            ["commute", "office distance", "workplace", "my office"],
            "Ask destination if needed; use route/distance data if available, otherwise label stored estimates",  # noqa: E501
        ),
        (
            "metro",
            ["metro", "station", "train station"],
            "Retrieve nearby transit data and clearly distinguish straight-line from road distance",
        ),
        (
            "school",
            ["school", "children school", "education"],
            "Retrieve nearby school records and data confidence",
        ),
        (
            "hospital",
            ["hospital", "healthcare", "clinic"],
            "Retrieve nearby healthcare records and data confidence",
        ),
        (
            "airport",
            ["airport", "flight", "airport distance"],
            "Retrieve airport connectivity data and indicate whether distance is synthetic/verified",  # noqa: E501
        ),
        (
            "shopping",
            ["shopping", "mall", "supermarket", "groceries"],
            "Retrieve nearby shopping places from stored location data",
        ),
        (
            "neighbourhood",
            ["locality", "neighbourhood", "area like", "surroundings"],
            "Summarise stored locality facts; avoid unsupported safety/crime claims",
        ),
        (
            "map_pin",
            ["map", "gps", "coordinates", "pin location"],
            "Return coordinates and source/verification status when available",
        ),
        (
            "road_access",
            ["road", "highway", "traffic", "connectivity"],
            "Use recorded road/connectivity data; don't assert live traffic without a live source",
        ),
        (
            "compare_location",
            ["which location", "better connected", "compare location"],
            "Compare available connectivity fields across selected properties",
        ),
    ],
    "property_features": [
        (
            "area_definition",
            ["carpet area", "built up", "super built up", "area difference"],
            "Explain area definitions and report each field separately; never substitute one for another",  # noqa: E501
        ),
        (
            "floor",
            ["which floor", "floor number", "high floor", "low floor"],
            "Retrieve actual floor and total floors; explain preference trade-offs",
        ),
        (
            "facing",
            ["facing", "orientation", "east facing", "west facing"],
            "Answer only if orientation is recorded",
        ),
        (
            "balcony",
            ["balcony", "balconies", "terrace"],
            "Retrieve recorded count/details; if missing, confirm with staff",
        ),
        (
            "parking",
            ["parking", "car park", "vehicle"],
            "Retrieve included parking count/type and any charges if stored",
        ),
        (
            "furnishing",
            ["furnished", "furniture", "interiors"],
            "Retrieve furnishing status; don't assume appliances or furniture",
        ),
        (
            "layout",
            ["layout", "floor plan", "plan"],
            "Retrieve floor-plan media if available; offer a link or site visit",
        ),
        (
            "light_ventilation",
            ["sunlight", "natural light", "ventilation", "airy"],
            "Discuss only supported by floor-plan/media or verified description",
        ),
        (
            "lift_access",
            ["lift", "elevator", "accessibility"],
            "Retrieve recorded facilities; clarify suitability with staff if accessibility-critical",  # noqa: E501
        ),
        (
            "amenity",
            ["amenities", "clubhouse", "pool", "gym", "play area"],
            "List relevant recorded amenities and whether availability/status is verified",
        ),
    ],
    "availability_possession": [
        (
            "available_unit",
            ["available", "availability", "vacant", "unit available"],
            "Check current inventory status via tool before confirming",
        ),
        (
            "specific_unit",
            ["unit number", "specific unit", "this unit"],
            "Resolve exact unit identifier and check its status",
        ),
        (
            "sold_or_hold",
            ["sold", "reserved", "on hold"],
            "Report stored status without implying it can be released",
        ),
        (
            "ready_to_move",
            ["ready to move", "immediate possession", "move in"],
            "Check construction and possession records",
        ),
        (
            "possession_delay",
            ["possession delay", "delayed", "handover"],
            "Use stored possession date/status; do not guarantee completion",
        ),
        (
            "construction_progress",
            ["construction progress", "construction stage"],
            "Only report verified progress/date records",
        ),
        (
            "visit_today",
            ["visit today", "today site visit", "see it today"],
            "Check actual visit slots and booking workflow",
        ),
        (
            "visit_weekend",
            ["weekend visit", "saturday", "sunday"],
            "Check offered slots and policies",
        ),
        (
            "reserve",
            ["reserve", "hold this property", "block unit"],
            "Only claim reservation if backend supports and confirms it; otherwise explain request process",  # noqa: E501
        ),
        (
            "alternative_units",
            ["another unit", "other unit", "similar unit"],
            "Search inventory and check status for alternatives",
        ),
    ],
    "family_lifestyle": [
        (
            "parents",
            ["parents", "elderly", "senior", "old age"],
            "Prioritise lift, accessibility, healthcare, quietness and layout facts; ask the most relevant missing detail",  # noqa: E501
        ),
        (
            "children",
            ["children", "kids", "child", "family"],
            "Prioritise bedroom/layout, schools, play amenities and practical daily needs",
        ),
        (
            "family_disagreement",
            ["family disagrees", "parents don't like", "wife doesn't like", "husband doesn't like"],
            "Explore each decision-maker's concern without taking sides; offer comparison",
        ),
        (
            "future_family",
            ["future family", "planning children", "grow family"],
            "Consider flexible room/layout requirements and avoid assuming",
        ),
        (
            "security",
            ["security", "safe for family", "gated community"],
            "Report recorded security features; never make unverified safety guarantees",
        ),
        (
            "pets",
            ["pet", "dog", "cat"],
            "Check recorded pet policies/amenities; confirm project rules",
        ),
        (
            "accessibility",
            ["wheelchair", "accessible", "mobility", "disability"],
            "Retrieve accessibility facts; flag missing specifics for staff verification",
        ),
        (
            "noise",
            ["noise", "quiet", "peaceful"],
            "Use only verified environment data or invite a site visit at relevant times",
        ),
        (
            "space",
            ["space", "too small", "room size"],
            "Clarify required room/usable space, retrieve layout, and search alternatives",
        ),
        (
            "lifestyle",
            ["lifestyle", "community", "amenities for us"],
            "Map recorded amenities to stated priorities; don't recite irrelevant features",
        ),
    ],
    "investment": [
        (
            "rental_income",
            ["rental income", "rent income", "rent it out"],
            "Use stored rent estimates and label them estimates; do not guarantee tenant or yield",
        ),
        (
            "roi",
            ["roi", "return", "returns", "profit"],
            "Calculate only from supplied/verified assumptions; state risks and no guaranteed appreciation",  # noqa: E501
        ),
        (
            "appreciation",
            ["appreciation", "price increase", "grow in value"],
            "Do not forecast as certainty; explain available market data and unknowns",
        ),
        (
            "resale",
            ["resale", "sell later", "exit"],
            "Discuss liquidity only with evidence; identify uncertainty",
        ),
        (
            "rental_demand",
            ["rental demand", "tenant demand"],
            "Use verified local market data if present; otherwise mark unknown",
        ),
        (
            "vacancy",
            ["vacancy", "empty", "no tenant"],
            "Explain risk and use evidence if available; never promise occupancy",
        ),
        (
            "yield",
            ["yield", "rental yield"],
            "Return stored estimate and calculation basis; label gross/net and data source",
        ),
        (
            "investment_risk",
            ["risk", "risky investment", "risk factors"],
            "Provide balanced risks: costs, vacancy, liquidity, delivery, market uncertainty",
        ),
        (
            "compare_investment",
            ["investment comparison", "better investment", "compare roi"],
            "Compare only same-basis figures and flag missing data",
        ),
        (
            "buy_vs_rent",
            ["buy or rent", "renting instead", "should i rent"],
            "Compare total-cost assumptions and personal horizon; avoid definitive financial advice",  # noqa: E501
        ),
    ],
    "financing_process": [
        (
            "loan_eligibility",
            ["eligible for loan", "loan eligibility", "home loan"],
            "Explain lender assessment is required; offer document checklist",
        ),
        (
            "interest_rate",
            ["interest rate", "rate of interest"],
            "Use only current verified lender offers or label assumptions",
        ),
        (
            "emi_calculation",
            ["emi", "monthly installment", "monthly instalment"],
            "Calculate with explicit principal, rate and term; state estimate",
        ),
        (
            "credit_score",
            ["credit score", "cibil"],
            "Suggest lender assessment; never guarantee approval",
        ),
        (
            "self_employed",
            ["self employed", "business income", "freelancer"],
            "Offer typical documentation checklist, subject to lender rules",
        ),
        (
            "joint_loan",
            ["joint loan", "jointly", "spouse loan"],
            "Explain general process; lender confirms eligibility",
        ),
        (
            "loan_rejection",
            ["loan rejected", "loan declined"],
            "Respond empathetically and suggest lender/staff review; do not encourage risky borrowing",  # noqa: E501
        ),
        (
            "down_payment_affordability",
            ["savings", "down payment too much", "not enough down payment"],
            "Respect financial limit and search lower-cost options",
        ),
        (
            "payment_schedule",
            ["payment schedule", "installment plan", "payment plan"],
            "Retrieve verified plan; if missing, staff confirmation",
        ),
        (
            "booking_process",
            ["booking process", "how to book", "book property"],
            "Explain verified steps and required confirmations",
        ),
    ],
    "comparison_decision": [
        (
            "compare_two",
            ["compare", "versus", "vs", "which is better"],
            "Call comparison tool for two or three known properties and align winners to buyer priorities",  # noqa: E501
        ),
        (
            "pros_cons",
            ["pros and cons", "advantages disadvantages"],
            "Give balanced verified strengths and limitations",
        ),
        (
            "shortlist",
            ["shortlist", "short list", "top options"],
            "Limit to a small useful shortlist and explain differences",
        ),
        (
            "rejected_property",
            ["don't like this", "not interested in this", "reject this"],
            "Ask what failed the requirement, record rejection reason and refine",
        ),
        (
            "alternative_area",
            ["other area", "different locality", "another location"],
            "Confirm which constraints remain hard and search alternatives",
        ),
        (
            "competing_listing",
            ["competitor", "other property", "another project"],
            "Ask for comparable details and evaluate apples-to-apples",
        ),
        (
            "tradeoff",
            ["trade off", "tradeoff", "compromise"],
            "Ask which priority is flexible and present transparent trade-offs",
        ),
        (
            "best_fit",
            ["best fit", "best property for me"],
            "Use buyer profile and criteria; explain evidence and limitations",
        ),
        (
            "decision_matrix",
            ["criteria", "priority", "rank"],
            "Rank only against buyer-stated priorities; explain weights",
        ),
        (
            "final_choice",
            ["choose", "decide", "which should i choose"],
            "Summarise fit, risks and unresolved checks; never pressure",
        ),
    ],
    "readiness_followup": [
        (
            "just_browsing",
            ["just browsing", "just looking", "exploring"],
            "Provide a light helpful shortlist; ask permission before follow-up",
        ),
        (
            "think_about",
            ["think about it", "need to think", "not sure"],
            "Explore the one unresolved concern, then offer space and permission-based follow-up",
        ),
        (
            "family_discussion",
            ["discuss with family", "talk to family", "ask my parents"],
            "Offer a concise shareable summary and optionally a family visit",
        ),
        (
            "not_now",
            ["not now", "later", "not ready"],
            "Respect timing; ask if they want a callback at a time they choose",
        ),
        (
            "callback",
            ["call me", "callback", "call back"],
            "Collect preferred time and create callback request",
        ),
        (
            "send_details",
            ["send details", "whatsapp", "email details"],
            "Use configured messaging/follow-up tool; don't claim sent unless successful",
        ),
        (
            "urgency",
            ["urgent", "need soon", "quickly", "this month"],
            "Clarify deadline and filter possession/availability accordingly",
        ),
        (
            "buying_signal",
            ["ready to book", "book now", "want to visit"],
            "Record signal and execute supported next step",
        ),
        (
            "followup_permission",
            ["follow up", "contact me", "keep me updated"],
            "Capture channel/time preference and consent",
        ),
        (
            "no_contact",
            ["don't call", "stop calling", "no follow up"],
            "Record suppression/preference and respect it",
        ),
    ],
    "conversation_recovery": [
        (
            "repeat",
            ["repeat", "say again", "didn't hear"],
            "Repeat the last concise answer, not the entire sales pitch",
        ),
        (
            "unclear",
            ["unclear", "what do you mean", "confused"],
            "Rephrase simply and check understanding",
        ),
        (
            "interruption",
            ["actually", "wait", "one more thing", "but what about"],
            "Treat the new intent as an interruption; preserve current tree/node",
        ),
        (
            "change_requirement",
            ["change my budget", "instead", "actually i want", "change location"],
            "Update buyer profile and recompute matches; supersede outdated criteria",
        ),
        (
            "multiple_questions",
            ["and also", "plus", "also tell me"],
            "Extract all answerable intents; prioritise safety/explicit question, avoid repeated tool calls",  # noqa: E501
        ),
        (
            "tool_failure",
            ["system error", "couldn't check", "not available"],
            "Use tool failure response; never fabricate; offer staff confirmation",
        ),
        (
            "unknown_fact",
            ["unknown", "not in information", "missing information"],
            "State clearly that the data is missing and offer verification",
        ),
        (
            "angry_buyer",
            ["angry", "frustrated", "waste of time"],
            "Acknowledge, apologise briefly, address the cause and offer escalation",
        ),
        (
            "language_switch",
            ["speak hindi", "speak bengali", "in english"],
            "Adapt language if Vapi voice/model supports it; preserve facts and state",
        ),
        (
            "off_topic",
            ["unrelated", "off topic", "anything else"],
            "Briefly answer if appropriate, then politely return to property journey",
        ),
    ],
}

# Every archetype is expanded across buyer contexts: 110 x 5 = 550 distinct scenario IDs.
SCENARIOS: list[dict[str, Any]] = []
for category, entries in ARCHETYPES.items():
    for code, phrases, strategy in entries:
        for context in BUYER_CONTEXTS:
            SCENARIOS.append(
                {
                    "scenario_id": f"{category.upper()}_{code.upper()}_{context.upper()}",
                    "category": category,
                    "archetype": code,
                    "buyer_context": context,
                    "triggers": phrases,
                    "strategy": strategy,
                }
            )

ALIASES = {
    "price": "price_value",
    "objection": "price_value",
    "trust": "trust_verification",
    "gps": "location_connectivity",
    "location": "location_connectivity",
    "property": "property_features",
    "availability": "availability_possession",
    "family": "family_lifestyle",
    "invest": "investment",
    "finance": "financing_process",
    "compare": "comparison_decision",
    "followup": "readiness_followup",
    "interrupt": "conversation_recovery",
}


def resolve(
    utterance: str, category: str | None = None, buyer_context: str | None = None
) -> dict[str, Any]:
    text = (utterance or "").lower().strip()
    selected_category = ALIASES.get((category or "").lower(), category)
    ranked: list[tuple[int, dict[str, Any]]] = []
    for scenario in SCENARIOS:
        if selected_category and scenario["category"] != selected_category:
            continue
        score = sum(2 + len(phrase.split()) for phrase in scenario["triggers"] if phrase in text)
        if score:
            ranked.append((score, scenario))
    ranked.sort(key=lambda item: (-item[0], item[1]["scenario_id"]))
    scenario = ranked[0][1] if ranked else None
    if scenario is not None and buyer_context in BUYER_CONTEXTS:
        scenario = next(
            (
                candidate
                for candidate in SCENARIOS
                if candidate["category"] == scenario["category"]
                and candidate["archetype"] == scenario["archetype"]
                and candidate["buyer_context"] == buyer_context
            ),
            scenario,
        )
    if scenario is None and selected_category:
        entries = ARCHETYPES.get(selected_category, [])
        scenario = None
        if entries:
            code, phrases, strategy = entries[0]
            scenario = {
                "scenario_id": f"{selected_category.upper()}_{code.upper()}_{(buyer_context or BUYER_CONTEXTS[0]).upper()}",  # noqa: E501
                "category": selected_category,
                "archetype": code,
                "buyer_context": buyer_context or BUYER_CONTEXTS[0],
                "triggers": phrases,
                "strategy": strategy,
            }
    if scenario is None:
        return {
            "status": "needs_clarification",
            "scenario_count": len(SCENARIOS),
            "message": "No confident scenario match. Clarify the buyer's immediate concern before choosing a sales path.",  # noqa: E501
        }
    context = buyer_context if buyer_context in BUYER_CONTEXTS else scenario["buyer_context"]
    return {
        "status": "ok",
        "scenario_count": len(SCENARIOS),
        "scenario_id": scenario["scenario_id"],
        "category": scenario["category"],
        "archetype": scenario["archetype"],
        "buyer_context": context,
        "matched_triggers": [p for p in scenario["triggers"] if p in text],
        "strategy": scenario["strategy"],
        "sales_principles": [
            "Acknowledge without arguing.",
            "Clarify the real concern if not already known.",
            "Use backend-verified facts only.",
            "Respect hard constraints and consent.",
            "Offer one relevant next step; do not pressure.",
        ],
    }


def transition_state(
    active_tree: str | None,
    active_node: str | None,
    paused_stack: list[dict[str, Any]] | None,
    next_tree: str,
    next_node: str,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pause current path on a topic switch and resume it when the new tree completes."""
    stack = list(paused_stack or [])
    if active_tree and active_tree != next_tree:
        stack.append({"tree": active_tree, "node": active_node or "root", "context": context or {}})
    return {
        "active_tree": next_tree,
        "active_node": next_node,
        "paused_stack": stack[-8:],
        "interrupted": bool(active_tree and active_tree != next_tree),
        "resume_candidate": stack[-1] if stack else None,
    }


def resume_state(paused_stack: list[dict[str, Any]] | None) -> dict[str, Any]:
    stack = list(paused_stack or [])
    resumed = stack.pop() if stack else None
    return {
        "active_tree": resumed.get("tree") if resumed else None,
        "active_node": resumed.get("node") if resumed else None,
        "paused_stack": stack,
        "resumed": resumed,
    }
