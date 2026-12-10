"""Conversation context for one call: what "the second one", "it" or "the other one" refers to,
which questions were already asked, and what carried over from the buyer's previous call.

Kept on calls.state (JSON) so it survives restarts and is visible to staff. Deterministic:
references resolve only against properties ESTARA itself presented on this call (or, for "the
one you told me last time", on the buyer's previous call); anything ambiguous returns a short
clarifying question instead of a guess."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

PROPERTY_INTENTS = {
    "details",
    "price",
    "availability",
    "possession",
    "construction",
    "amenities",
    "nearby",
    "visit",
    "offers",
    "investment",
    "objection_price",
    "objection_value",
    "objection_location",
    "objection_possession",
    "objection_trust",
}
MAX_SHORTLIST = 6


def fresh() -> dict[str, Any]:
    return {
        "language": "en",
        "turns": 0,
        "shortlist": [],  # [{"code", "name"}] in the order presented
        "active": None,  # code of the property being discussed
        "asked": {},  # slot -> times asked
        "confirmed": [],  # inferred requirement keys already asked about
        "decisions": [],  # last turns: intent -> action
        "previous": None,  # {"shortlist", "active"} from the buyer's previous call
    }


def short_name(name: str) -> str:
    return re.split(r",| unit | tower ", name, maxsplit=1)[0].strip()


def project_name(name: str) -> str:
    """'Skylark Gardens A-0606, 3 BHK flat' -> 'skylark gardens' (what buyers actually say)."""
    base = short_name(name)
    return re.sub(r"\s+(unit\s+)?[A-Za-z]?-?\s?\d{2,}\w*$", "", base).strip().lower()


def present(state: dict[str, Any], props: list[Any]) -> None:
    """Record the properties just presented, in order (they become 'the first one', ...)."""
    state["shortlist"] = [{"code": p.property_code, "name": p.name} for p in props][:MAX_SHORTLIST]
    if props:
        state["active"] = props[0].property_code


def focus(state: dict[str, Any], code: str, name: str | None = None) -> None:
    state["active"] = code
    if name and code not in [x["code"] for x in state.get("shortlist", [])]:
        state.setdefault("shortlist", []).append({"code": code, "name": name})
        state["shortlist"] = state["shortlist"][-MAX_SHORTLIST:]


def drop(state: dict[str, Any], code: str) -> None:
    state["shortlist"] = [x for x in state.get("shortlist", []) if x["code"] != code]
    if state.get("active") == code:
        state["active"] = state["shortlist"][0]["code"] if state["shortlist"] else None


@dataclass
class Resolution:
    code: str | None = None
    source: str = ""  # code | named | ordinal | other | pronoun | active | previous_call
    clarify: list[str] | None = None  # names to choose between


def resolve(state: dict[str, Any], text: str, f: dict[str, Any], intents: list[str]) -> Resolution:
    ref = f.get("ref") or {}
    past = bool(ref.get("past"))
    prev = state.get("previous") or {}
    pool = (prev.get("shortlist") if past and prev else None) or state.get("shortlist") or []
    if ref.get("kind") == "code":
        return Resolution(ref["code"], "code")
    low = text.lower()
    named = [
        x for x in pool if len(project_name(x["name"])) >= 4 and project_name(x["name"]) in low
    ]
    if len(named) > 1:  # two units in one project: the unit number decides, else ask
        digits = set(re.findall(r"\d{2,}", low))
        exact = [
            x
            for x in named
            if set(re.findall(r"\d{2,}", x["name"])) & digits
            or any(d.lstrip("0") in re.findall(r"\d+", x["name"].replace("-", " ")) for d in digits)
        ]
        if len(exact) == 1:
            return Resolution(exact[0]["code"], "named")
        return Resolution(clarify=[x["name"] for x in named])
    if len(named) == 1:
        return Resolution(named[0]["code"], "named")
    if ref.get("kind") == "ordinal":
        idx = ref["index"]
        if pool and -len(pool) <= idx < len(pool):
            return Resolution(pool[idx]["code"], "previous_call" if past else "ordinal")
        return Resolution(clarify=[x["name"] for x in pool] or [])
    if ref.get("kind") == "other":
        others = [x for x in pool if x["code"] != state.get("active")]
        if len(others) == 1:
            return Resolution(others[0]["code"], "other")
        return Resolution(clarify=[x["name"] for x in others])
    if ref.get("kind") == "pronoun" and (set(intents) & PROPERTY_INTENTS):
        code = (prev.get("active") if past else None) or state.get("active")
        if code:
            return Resolution(code, "previous_call" if past and prev.get("active") else "pronoun")
        return Resolution(clarify=[x["name"] for x in pool])
    if set(intents) & PROPERTY_INTENTS and state.get("active"):
        return Resolution(state["active"], "active")
    return Resolution()


def asked(state: dict[str, Any], slot: str) -> int:
    return int((state.get("asked") or {}).get(slot, 0))


def mark_asked(state: dict[str, Any], slot: str) -> None:
    state.setdefault("asked", {})[slot] = asked(state, slot) + 1


def log(state: dict[str, Any], intent: str, action: str, note: str = "") -> None:
    d = state.setdefault("decisions", [])
    d.append(
        {
            "turn": state.get("turns", 0),
            "intent": intent,
            "action": action,
            **({"note": note} if note else {}),
        }
    )
    state["decisions"] = d[-30:]
