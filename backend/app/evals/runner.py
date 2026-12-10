# ruff: noqa: E501  (regex patterns and multilingual phrase tables read better unwrapped)
"""ESTARA evaluation runner (used by tests/test_evaluation.py and scripts/run_evaluation.py).

Plays each conversation in evals/estara_eval.json through the real Vapi tool gateway (the
`consult_buyer` tool), then checks:

- decisions: the expectations written for each turn (action, resolved property, budget cap,
  must-have compliance, remembered requirements, visit and handoff status, language);
- facts: every answer is validated again with evidence rebuilt from the database (property rows,
  approved FAQs, the buyer's own profile, visit times) independent of the evidence the engine
  used, so an answer only passes if the records support every claim in it;
- tools: every tool call made through the gateway, and the fault-injection cases.

No language model is involved: this measures the backend's decisions and the answers it hands to
Vapi, not how Vapi's model phrases them."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crm import service as crm
from app.engine import context as C
from app.engine import validate as V
from app.memory import service as memory
from app.models import (
    Call,
    Lead,
    LeadProperty,
    Property,
    Setting,
    SiteVisit,
    TransferEvent,
)
from app.properties import engine

DATA = Path(__file__).resolve().parents[2] / "evals" / "estara_eval.json"
AUTH = {"Authorization": "Bearer test-vapi-secret"}


def load() -> dict[str, Any]:
    return json.loads(DATA.read_text(encoding="utf-8"))


@dataclass
class TurnResult:
    conversation: str
    category: str
    turn: int
    said: str
    result: dict[str, Any]
    checks: dict[str, bool] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)  # failed checks, in words
    factual_ok: bool = True
    factual_problems: list[str] = field(default_factory=list)
    tool_ok: bool = True

    @property
    def passed(self) -> bool:
        return all(self.checks.values()) and self.factual_ok and self.tool_ok


async def _gateway(
    client: Any, call_id: str, name: str, args: dict[str, Any], number: str | None, seq: int
) -> dict[str, Any]:
    call: dict[str, Any] = {"id": call_id, "type": "inboundPhoneCall" if number else "webCall"}
    if number:
        call["customer"] = {"number": number}
    body = {
        "message": {
            "type": "tool-calls",
            "call": call,
            "toolCallList": [
                {
                    "id": f"{call_id}-{seq}",
                    "type": "function",
                    "function": {"name": name, "arguments": args},
                }
            ],
        }
    }
    r = await client.post("/api/vapi/tools", json=body, headers=AUTH)
    if r.status_code != 200:
        return {"status": f"HTTP {r.status_code}"}
    return json.loads(r.json()["results"][0]["result"])


async def _lead(db: AsyncSession, call_id: str) -> Lead | None:
    call = await db.scalar(select(Call).where(Call.vapi_call_id == call_id))
    if call is None or call.lead_id is None:
        return None
    return await memory.resolve(db, await db.get(Lead, call.lead_id))


async def _evidence(
    db: AsyncSession,
    result: dict[str, Any],
    lead: Lead | None,
    all_props: list[Property],
    faqs: list[str],
) -> V.Evidence:
    """Fresh evidence from the database, built without the engine's own evidence."""
    ev = V.Evidence()
    say = (result.get("say") or "").lower()
    codes = set(result.get("properties") or [])
    for p in all_props:
        if p.property_code in codes or C.short_name(p.name).lower() in say:
            comp = None
            if lead is not None:
                comp = engine.compliance(p, await crm.buyer_for(db, lead))
            ev.add_property(p, comp)
    ev.texts.extend(faqs)
    ev.texts.extend(s["time"] for s in result.get("slots") or [])
    if lead is not None:
        ev.texts.extend(str(v) for v in crm.profile_text(lead).values())
        b = await crm.buyer_for(db, lead)
        if b.budget_type in ("maximum", "fixed") and b.cap() is not None:
            ev.cap, ev.cap_currency = b.cap(), b.currency
        visit = await db.scalar(
            select(SiteVisit)
            .where(SiteVisit.lead_id == lead.id)
            .order_by(SiteVisit.created_at.desc())
            .limit(1)
        )
        if visit is not None:
            ev.visit_status = visit.status
            if visit.scheduled_at is not None:
                from app.visits import service as visits

                prop = await db.get(Property, visit.property_id) if visit.property_id else None
                ev.texts.append(visits.label(visit.scheduled_at, prop.city if prop else None))
    return ev


def _as_list(x: Any) -> list[Any]:
    return x if isinstance(x, list) else [x]


async def _check(
    db: AsyncSession,
    exp: dict[str, Any],
    out: dict[str, Any],
    lead: Lead | None,
    tr: TurnResult,
    asked: Counter[str],
) -> None:
    def check(name: str, ok: bool, detail: str) -> None:
        tr.checks[name] = ok
        if not ok:
            tr.problems.append(f"{name}: {detail}")

    say = (out.get("say") or "").lower()
    q = (out.get("next_question") or "").lower()
    props = list(out.get("properties") or [])
    if "action" in exp:
        check(
            "action",
            out.get("next_action") in _as_list(exp["action"]),
            f"expected {exp['action']}, got {out.get('next_action')}",
        )
    if "language" in exp:
        check(
            "language",
            out.get("language") == exp["language"],
            f"expected {exp['language']}, got {out.get('language')}",
        )
    if "resolved" in exp:
        got = (out.get("resolved") or {}).get("property_id")
        check("resolved", got == exp["resolved"], f"expected {exp['resolved']}, got {got}")
    if "resolved_by" in exp:
        got = (out.get("resolved") or {}).get("by")
        check("resolved_by", got in exp["resolved_by"], f"expected {exp['resolved_by']}, got {got}")
    for code in exp.get("include", []):
        check(f"include {code}", code in props, f"{code} not in {props}")
    for code in exp.get("exclude", []):
        check(f"exclude {code}", code not in props, f"{code} was presented")
    if "properties_exact" in exp:
        check("properties_exact", props == exp["properties_exact"], f"got {props}")
    rows = (
        list(await db.scalars(select(Property).where(Property.property_code.in_(props))))
        if props
        else []
    )
    if "max_price" in exp:
        over = [p.property_code for p in rows if p.price_amount > Decimal(exp["max_price"])]
        check("budget", not over, f"above {exp['max_price']}: {over}")
    if exp.get("exclude_unless_ceiling") and lead is not None:
        pr = crm.prefs(lead)
        over = [
            p.property_code
            for p in rows
            if pr.budget_amount and p.price_amount > pr.budget_amount and not pr.stretch_pct
        ]
        check("ceiling_first", not over, f"above the budget before a ceiling was given: {over}")
    if (
        exp.get("compliant")
        and lead is not None
        and out.get("next_action") in ("recommend", "property_facts")
    ):
        b = await crm.buyer_for(db, lead)
        bad = [p.property_code for p in rows if not engine.compliance(p, b)["compliant"]]
        check("mandatory", not bad, f"non-compliant presented: {bad}")
    if exp.get("exclude_rejected") and lead is not None:
        rej = set(
            await db.scalars(
                select(LeadProperty.property_id).where(
                    LeadProperty.lead_id == lead.id, LeadProperty.relation == "rejected"
                )
            )
        )
        bad = [p.property_code for p in rows if p.id in rej]
        check("rejected_excluded", not bad, f"rejected presented again: {bad}")
    for s in exp.get("say_has", []):
        check(f"says '{s}'", s.lower() in say, f"missing in: {out.get('say')!r}")
    for s in exp.get("say_not", []):
        check(f"never says '{s}'", s.lower() not in say, f"found in: {out.get('say')!r}")
    for s in exp.get("q_has", []):
        check(f"asks '{s}'", s.lower() in q, f"question was {out.get('next_question')!r}")
    if "no_question_for" in exp:
        check(
            "no_repeat_question",
            out.get("asking") not in exp["no_question_for"],
            f"asked again for {out.get('asking')}",
        )
    if exp.get("has_slots"):
        check("slots", bool(out.get("slots")), "no slots returned")
    if "identity" in exp:
        check(
            "identity",
            out.get("identity") == exp["identity"]
            or (exp["identity"] == "not_verified" and out.get("identity") == "not_verified"),
            f"got {out.get('identity')}",
        )
    if "tool_status" in exp:
        check("tool_status", out.get("status") == exp["tool_status"], f"got {out.get('status')}")
    if lead is not None:
        if "requirement" in exp:
            r = exp["requirement"]
            rows_r = [x for x in await memory.active(db, lead.id) if x.key == r["key"]]
            ok = any(all(getattr(x, k) == v for k, v in r.items() if k != "key") for x in rows_r)
            check(
                "requirement", ok, f"{r} not in {[(x.key, x.priority, x.source) for x in rows_r]}"
            )
        if "profile_budget" in exp:
            got = crm.profile_text(lead).get("budget") or ""
            check("profile_budget", exp["profile_budget"] in got, f"budget is {got!r}")
        if "profile_budget_type" in exp:
            got = crm.prefs(lead).budget_type
            check("profile_budget_type", got == exp["profile_budget_type"], f"got {got}")
        if "visit_status" in exp:
            got = await db.scalar(
                select(SiteVisit.status)
                .where(SiteVisit.lead_id == lead.id)
                .order_by(SiteVisit.updated_at.desc())
                .limit(1)
            )
            check("visit_status", got == exp["visit_status"], f"got {got}")
        if "transfer_status" in exp:
            got = await db.scalar(
                select(TransferEvent.status)
                .where(TransferEvent.lead_id == lead.id)
                .order_by(TransferEvent.created_at.desc())
                .limit(1)
            )
            check("transfer_status", got == exp["transfer_status"], f"got {got}")
    if q:
        asked[q] += 1


async def run_conversations(
    client: Any, db: AsyncSession, data: dict[str, Any] | None = None
) -> tuple[list[TurnResult], dict[str, Any]]:
    data = data or load()
    all_props = list(await db.scalars(select(Property)))
    faq_row = await db.get(Setting, "faqs")
    faqs = [str(x) for x in (faq_row.value if faq_row else [])] if faq_row else []
    results: list[TurnResult] = []
    tool_calls = tool_ok = 0
    repeats: list[str] = []
    for conv in data["conversations"]:
        number = conv.get("number")
        call_index = 0
        call_id = f"eval-{conv['id']}-{call_index}"
        last: dict[str, Any] = {}
        asked: Counter[str] = Counter()
        seq = 0
        for i, turn in enumerate(conv["turns"]):
            if turn.get("new_call"):
                call_index += 1
                call_id = f"eval-{conv['id']}-{call_index}"
                repeats += [
                    f"{conv['id']}: '{q}' asked {n} times" for q, n in asked.items() if n > 2
                ]
                asked = Counter()  # a new call may ask again
            this_number = number
            if turn.get("call") == "setup":
                call_id, this_number = f"eval-{conv['id']}-setup", turn.get("number")
            elif turn.get("call") == "web":
                call_id, this_number = f"eval-{conv['id']}-web", None
            seq += 1  # noqa: SIM113  (tool-call ids must be unique per call, not per turn)
            if "tool" in turn:
                args = {}
                for k, v in turn["args"].items():
                    if v == "$active":
                        v = (last.get("resolved") or {}).get("property_id") or (
                            last.get("properties") or [None]
                        )[0]
                    elif v == "$slot0":
                        v = ((last.get("slots") or [{}])[0]).get("slot_id")
                    args[k] = v
                out = await _gateway(client, call_id, turn["tool"], args, this_number, seq)
                said = f"[{turn['tool']}]"
            else:
                out = await _gateway(
                    client, call_id, "consult_buyer", {"message": turn["say"]}, this_number, seq
                )
                said = turn["say"]
            tool_calls += 1
            ok_tool = not str(out.get("status", "")).startswith(("HTTP", "error", "invalid"))
            tool_ok += ok_tool
            db.expire_all()
            lead = await _lead(db, call_id)
            tr = TurnResult(conv["id"], conv["category"], i + 1, said, out, tool_ok=ok_tool)
            if not ok_tool:
                tr.problems.append(f"tool: {out.get('status')} {out.get('message', '')}")
            await _check(db, turn.get("expect") or {}, out, lead, tr, asked)
            if "tool" not in turn and out.get("say"):
                all_props = list(await db.scalars(select(Property)))
                ev = await _evidence(db, out, lead, all_props, faqs)
                v = V.validate(out["say"], ev)
                tr.factual_ok, tr.factual_problems = v.ok, v.problems
            results.append(tr)
            if "tool" not in turn:
                last = out
        repeats += [f"{conv['id']}: '{q}' asked {n} times" for q, n in asked.items() if n > 2]
    return results, {"tool_calls": tool_calls, "tool_ok": tool_ok, "repeated_questions": repeats}


async def run_validation(
    db: AsyncSession, data: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    data = data or load()
    props = {p.property_code: p for p in await db.scalars(select(Property))}
    out = []
    for case in data["validation"]:
        ev = V.Evidence(visit_status=case.get("visit"))
        if case.get("cap"):
            ev.cap, ev.cap_currency = Decimal(case["cap"]), "INR"
        answer = case["answer"]
        for code in case["props"]:
            p = props[code]
            ev.add_property(p, {"compliant": code not in case.get("noncompliant", [])})
            answer = answer.replace("{" + code.split("-", 2)[-1].replace("KOL-", "") + "}", p.name)
            answer = answer.replace("{" + code.replace("EST-IN-", "") + "}", p.name)
        v = V.validate(answer, ev)
        ok = v.ok == case["ok"] and (
            case["ok"] or any(case.get("problem", "") in x for x in v.problems)
        )
        out.append(
            {
                "id": case["id"],
                "category": case["category"],
                "expected_ok": case["ok"],
                "got_ok": v.ok,
                "problems": v.problems,
                "passed": ok,
                "answer": answer,
            }
        )
    return out


def summarise(
    turns: list[TurnResult],
    tools: dict[str, Any],
    validation: list[dict[str, Any]],
    failures: list[dict[str, Any]],
) -> dict[str, Any]:
    consult = [t for t in turns if t.result.get("say") is not None and not t.said.startswith("[")]
    factual_turns = sum(t.factual_ok for t in consult)
    checks = [(k, v) for t in turns for k, v in t.checks.items()]
    by_cat: dict[str, list[TurnResult]] = defaultdict(list)
    for t in turns:
        by_cat[t.category].append(t)
    val_ok = sum(v["passed"] for v in validation)
    fail_ok = sum(f["passed"] for f in failures)
    return {
        "conversations": len({t.conversation for t in turns}),
        "turns": len(turns),
        "factual_accuracy_answers": {"ok": factual_turns, "total": len(consult)},
        "validator_accuracy": {"ok": val_ok, "total": len(validation)},
        "decision_accuracy_checks": {"ok": sum(v for _, v in checks), "total": len(checks)},
        "turns_fully_passed": {"ok": sum(t.passed for t in turns), "total": len(turns)},
        "tool_execution": {"ok": tools["tool_ok"], "total": tools["tool_calls"]},
        "tool_failure_handling": {"ok": fail_ok, "total": len(failures)},
        "repeated_questions": tools["repeated_questions"],
        "by_category": {
            c: {"turns": len(ts), "passed": sum(t.passed for t in ts)}
            for c, ts in sorted(by_cat.items())
        },
        "failures": [
            {
                "conversation": t.conversation,
                "turn": t.turn,
                "said": t.said,
                "problems": t.problems + [f"unsupported: {x}" for x in t.factual_problems],
                "answer": t.result.get("say"),
            }
            for t in turns
            if not t.passed
        ]
        + [
            {"validation": v["id"], "problems": v["problems"], "answer": v["answer"]}
            for v in validation
            if not v["passed"]
        ]
        + [{"tool_failure": f["id"], "detail": f["detail"]} for f in failures if not f["passed"]],
    }


def pct(d: dict[str, int]) -> str:
    return f"{d['ok']}/{d['total']} ({100 * d['ok'] / d['total']:.1f}%)" if d["total"] else "n/a"


def markdown(summary: dict[str, Any], failures: list[dict[str, Any]], when: str) -> str:
    s = summary
    lines = [
        "# ESTARA evaluation report",
        "",
        f"Generated {when} by `scripts/run_evaluation.py` (the same code as "
        "`tests/test_evaluation.py`). Real gateway, real database (Kolkata + Howrah slice), no mocks "
        "inside ESTARA. **The language model is not part of this evaluation**: it measures the "
        "decisions and answers ESTARA hands to Vapi, not how Vapi's model phrases them.",
        "",
        "## Headline",
        "",
        "| Metric | Result | What it means |",
        "|---|---|---|",
        f"| Factual accuracy of answers | {pct(s['factual_accuracy_answers'])} | Answers whose every claim is "
        "supported by evidence rebuilt from the database (independent of the engine's own evidence) |",
        f"| Validator accuracy | {pct(s['validator_accuracy'])} | Labelled true/false claims the validator "
        "judged correctly |",
        f"| Decision accuracy | {pct(s['decision_accuracy_checks'])} | Expected decisions met (action, "
        "property, budget, must-haves, memory, visit, handoff, language) |",
        f"| Turns fully passed | {pct(s['turns_fully_passed'])} | Every check and the fact check on the turn |",
        f"| Tool execution success | {pct(s['tool_execution'])} | Gateway tool calls in the conversations "
        "that returned a result |",
        f"| Tool failure handling | {pct(s['tool_failure_handling'])} | Injected failures handled safely |",
        f"| Questions asked more than twice | {len(s['repeated_questions'])} | |",
        "",
        f"{s['conversations']} conversations, {s['turns']} turns.",
        "",
        "**How to read this.** The cases were written by the same developer as the engine, while "
        "building it, so a perfect score here is a regression baseline, not an independent "
        "benchmark. The first full run found 16 failed decisions (114/130) and repeated "
        "questions; each was a real defect and was fixed (see IMPLEMENTATION_REPORT.md). "
        "Add cases from real calls to keep it honest.",
        "",
        "## By category",
        "",
        "| Category | Turns | Fully passed |",
        "|---|---|---|",
    ]
    for c, v in s["by_category"].items():
        lines.append(f"| {c} | {v['turns']} | {v['passed']} |")
    lines += [
        "",
        "## Tool failure cases",
        "",
        "| Case | Handled safely | Detail |",
        "|---|---|---|",
    ]
    for f in failures:
        lines.append(f"| {f['id']} | {'yes' if f['passed'] else '**no**'} | {f['detail']} |")
    lines += ["", "## Failures", ""]
    if not s["failures"]:
        lines.append("None.")
    for f in s["failures"]:
        lines.append(f"- `{json.dumps(f, ensure_ascii=False)[:600]}`")
    lines += [
        "",
        "## Not measured here",
        "",
        "- How Vapi's language model phrases `say`, whether it adds facts, and whether it calls "
        "`consult_buyer` on every turn. These need live calls (docs/VAPI_MANUAL_VERIFICATION.md). "
        "Each call's transcript is audited after the call for claims without evidence.",
        "- Speech recognition of Hindi, Hinglish and Bengali, and Hindi/Bengali text-to-speech.",
        "- Live Vapi API behaviour (the Vapi integration is tested against a stand-in API).",
    ]
    return "\n".join(lines) + "\n"
