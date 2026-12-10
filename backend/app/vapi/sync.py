"""Vapi tool management: sync (create, update, delete, attach), verify (read Vapi back), test
(a real tool call for every tool through the gateway, rolled back).

    python -m app.vapi.sync sync | verify | test | all

Tools are Vapi *Function* tools created through POST /tool and attached to the assistant by
id (model.toolIds), so they appear in Vapi's Tools page. Their definitions come only from the
central registry (app/integrations/tool_registry.py).

Settings come from a VapiConfig: the dashboard's saved integration (app/integrations/
vapi_manager.py) or, for the command line and older deployments, the environment."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import sessionmaker
from app.integrations import tool_registry
from app.integrations.vapi_api import VapiAPI, VapiError
from app.models import Property, VapiTool
from app.settings import get_settings
from app.vapi.prompt import PROMPT_VERSION, first_message, system_prompt

# Kept for code that imports these names from here.
VapiClient = VapiAPI

TOOLS_PATH, EVENTS_PATH = "/api/vapi/tools", "/api/vapi/events"
SERVER_MESSAGES = ["end-of-call-report", "status-update", "transfer-update"]
SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "customer_name": {"type": "string"},
        "budget": {"type": "string"},
        "locations": {"type": "string"},
        "property_type": {"type": "string"},
        "bedrooms": {"type": "string"},
        "purpose": {"type": "string"},
        "timeline": {"type": "string"},
        "objections": {"type": "array", "items": {"type": "string"}},
        "unresolved_questions": {"type": "array", "items": {"type": "string"}},
        "buying_signals": {"type": "array", "items": {"type": "string"}},
        "next_step": {"type": "string"},
    },
}
# Optional parts of the assistant update: if Vapi refuses one, the rest still applies and the
# result says which part was refused.
OPTIONAL_PATCH_KEYS = ("analysisPlan", "artifactPlan", "serverMessages")


@dataclass
class VapiConfig:
    assistant_id: str = ""
    public_base_url: str = ""
    credential_id: str = ""
    webhook_secret: str = ""
    transfer_number: str = ""
    transfer_mode: str = "blind-transfer"
    recording_enabled: bool = False
    manage_prompt: bool = True
    # "manage": ESTARA owns the assistant (prompt, events, recording setting).
    # "adopt": an assistant you already had; only its tool list is changed, plus the events
    # address if manage_events is turned on. Everything else stays exactly as it is.
    mode: str = "manage"
    manage_events: bool = True
    prompt_addendum: str = ""
    first_message: str = ""
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> VapiConfig:
        s = get_settings()
        return cls(
            assistant_id=s.vapi_assistant_id,
            public_base_url=s.public_base_url,
            credential_id=s.vapi_credential_id,
            webhook_secret=s.vapi_webhook_secret.get_secret_value()
            if s.vapi_webhook_secret
            else "",
            transfer_number=s.human_transfer_number,
            recording_enabled=s.recording_enabled,
        )

    def base_url(self) -> str:
        if not self.public_base_url:
            raise VapiError(
                "PUBLIC_BASE_URL is not set: the public https address of this API, which Vapi "
                "calls (Render sets it from RENDER_EXTERNAL_URL)"
            )
        return self.public_base_url.rstrip("/")

    def server_block(self, path: str) -> dict[str, Any]:
        """Where Vapi sends requests and how it proves who it is. A Vapi Bearer credential is
        preferred; otherwise the shared secret travels in the Authorization header."""
        block: dict[str, Any] = {"url": self.base_url() + path, "timeoutSeconds": 20}
        if self.credential_id:
            return block | {"credentialId": self.credential_id}
        if self.webhook_secret:
            return block | {"headers": {"Authorization": f"Bearer {self.webhook_secret}"}}
        raise VapiError(
            "No webhook authentication: set VAPI_CREDENTIAL_ID (a Bearer credential in Vapi) "
            "or let the dashboard generate a webhook secret"
        )

    @property
    def transfer_enabled(self) -> bool:
        return bool(self.transfer_number) and not get_settings().demo_mode


def _cfg(config: VapiConfig | None) -> VapiConfig:
    return config or VapiConfig.from_env()


def base_url(config: VapiConfig | None = None) -> str:
    return _cfg(config).base_url()


def tool_bodies(
    config: VapiConfig | None = None, vapi_names: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """Tool bodies from the registry, each with the ownership marker. `vapi_names` maps an
    internal name to the name used in Vapi (estara_<name> when there was a clash)."""
    server = _cfg(config).server_block(TOOLS_PATH)
    names = vapi_names or {}
    return [
        {
            "type": "function",
            "function": tool_registry.marked(d, names.get(d["name"])),
            "server": server,
            "messages": tool_registry.messages(d["name"]),
            "_internal": d["name"],
        }
        for d in tool_registry.definitions()
    ]


def _body(b: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in b.items() if not k.startswith("_")}


def _auth_mode(server: dict[str, Any]) -> str:
    if server.get("credentialId"):
        return "credential:" + str(server["credentialId"])
    headers = {str(k).lower() for k in (server.get("headers") or {})}
    return "header" if "authorization" in headers else "none"


def fingerprint(body: dict[str, Any]) -> str:
    server = body.get("server") or {}
    keep = {
        "function": body.get("function"),
        # Vapi may add its own fields to each message; compare only what ESTARA sets.
        "messages": [
            {"type": m.get("type"), "content": m.get("content", "")}
            for m in body.get("messages") or []
        ],
        "url": server.get("url"),
        # Header values may come back masked, so only the kind of authentication is compared.
        "auth": _auth_mode(server),
    }
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()


def _name(t: dict[str, Any]) -> str:
    return (t.get("function") or {}).get("name") or t.get("type") or ""


async def _rows(db: AsyncSession) -> dict[str, VapiTool]:
    rows = {r.name: r for r in await db.scalars(select(VapiTool))}
    for name in tool_registry.names():
        if name not in rows:
            rows[name] = VapiTool(name=name)
            db.add(rows[name])
    return rows


def _ours(t: dict[str, Any], ours_url: str) -> bool:
    """A tool ESTARA may change: it carries the marker and points here, or (created before
    markers existed) is a function pointing at this server."""
    if t.get("type") != "function":
        return False
    return (t.get("server") or {}).get("url") == ours_url


def _foreign_names(
    assistant: dict[str, Any], remote: dict[str, dict[str, Any]], ours_url: str
) -> set[str]:
    """Function names the assistant already uses for tools that are not ESTARA's."""
    model = assistant.get("model") or {}
    out = set()
    for tid in model.get("toolIds") or []:
        t = remote.get(tid)
        if t and not _ours(t, ours_url) and _name(t):
            out.add(_name(t))
    for t in model.get("tools") or []:
        if _name(t):
            out.add(_name(t))
    return out


def _plan_names(
    remote_list: list[dict[str, Any]], assistant: dict[str, Any], ours_url: str
) -> tuple[dict[str, str], dict[str, dict[str, Any]], list[dict[str, str]]]:
    """For each registry tool: the Vapi name to use and ESTARA's existing copy (if any)."""
    remote = {t["id"]: t for t in remote_list if t.get("id")}
    foreign = _foreign_names(assistant, remote, ours_url)
    ours: dict[str, dict[str, Any]] = {}
    for t in remote_list:
        if _ours(t, ours_url):
            internal = tool_registry.internal_name_for(_name(t))
            if internal and (internal not in ours or tool_registry.is_managed(t)):
                ours[internal] = t
    names, renamed = {}, []
    for internal in tool_registry.names():
        existing = ours.get(internal)
        name = _name(existing) if existing else internal
        if name == internal and internal in foreign:
            name = tool_registry.CONFLICT_PREFIX + internal
            renamed.append(
                {
                    "tool": internal,
                    "as": name,
                    "reason": "the assistant already has an unrelated tool with this name",
                }
            )
        names[internal] = name
    return names, ours, renamed


async def sync(
    db: AsyncSession, client: VapiAPI, config: VapiConfig | None = None
) -> dict[str, Any]:
    cfg = _cfg(config)
    if not cfg.assistant_id:
        raise VapiError("No assistant selected: choose or create one first (VAPI_ASSISTANT_ID)")
    tool_bodies(cfg)  # fails early, before any change, if settings are incomplete
    remote = await client.list_tools()
    ours_url = cfg.base_url() + TOOLS_PATH
    assistant = await client.get_assistant(cfg.assistant_id)
    names, by_internal, renamed = _plan_names(remote, assistant, ours_url)
    bodies = tool_bodies(cfg, names)
    rows = await _rows(db)
    created, updated, unchanged, deleted, failed = [], [], [], [], []
    ids: list[str] = []
    for body in bodies:
        name = body["_internal"]
        found, row = by_internal.get(name), rows[name]
        try:
            if found is None:
                made = await client.create_tool(_body(body))
                row.vapi_tool_id = made["id"]
                created.append(name)
            else:
                row.vapi_tool_id = found["id"]
                if fingerprint(found) != fingerprint(body):
                    await client.update_tool(found["id"], _body(body))
                    updated.append(name)
                else:
                    unchanged.append(name)
        except VapiError as exc:  # one bad tool must not stop the others
            row.status, row.verify_detail = "error", [str(exc)[:300]]
            failed.append({"tool": name, "error": str(exc)[:300]})
            continue
        row.definition_hash = fingerprint(body)
        if not (name in unchanged and row.status == "verified"):  # unchanged stays verified
            row.status, row.verify_detail = "synced", []
        row.last_synced_at = datetime.now(UTC)
        ids.append(row.vapi_tool_id)
    defined = set(tool_registry.names())
    for t in remote:  # ESTARA tools that are no longer defined (only ESTARA's own)
        if _ours(t, ours_url) and tool_registry.internal_name_for(_name(t)) not in defined:
            try:
                await client.delete_tool(t["id"])
                deleted.append(_name(t))
            except VapiError as exc:
                failed.append({"tool": _name(t), "error": f"delete: {exc}"[:300]})
    end = next((t for t in remote if t.get("type") == "endCall"), None) or await client.create_tool(
        {"type": "endCall"}
    )
    ids.append(end["id"])
    transfer_id = None
    if cfg.transfer_enabled:
        transfer_id = await _transfer_tool(client, remote, cfg)
        ids.append(transfer_id)
    note = await attach(client, ids, cfg, managed_ids=_managed_ids(remote, ours_url, cfg))
    assistant = await client.get_assistant(cfg.assistant_id)
    attached_now = set((assistant.get("model") or {}).get("toolIds") or [])
    for name in defined:
        rows[name].attached = bool(rows[name].vapi_tool_id in attached_now)
    await db.commit()
    return {
        "ok": not failed and all(rows[n].attached for n in defined),
        "mode": cfg.mode,
        "renamed": renamed,
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "deleted": deleted,
        "failed": failed,
        "attached": len(ids),
        "transfer_tool": transfer_id,
        "note": note,
    }


def _transfer_body(cfg: VapiConfig) -> dict[str, Any]:
    return {
        "type": "transferCall",
        "destinations": [
            {
                "type": "number",
                "number": cfg.transfer_number,
                "description": "The ESTARA sales team",
                "message": "Connecting you to a member of our sales team now.",
                "transferPlan": {"mode": cfg.transfer_mode},
            }
        ],
    }


async def _transfer_tool(client: VapiAPI, remote: list[dict[str, Any]], cfg: VapiConfig) -> str:
    """One transferCall tool for the configured number: reused, never duplicated."""
    body = _transfer_body(cfg)
    for t in remote:
        if t.get("type") != "transferCall":
            continue
        numbers = {d.get("number") for d in t.get("destinations") or []}
        if cfg.transfer_number in numbers:
            current = (t.get("destinations") or [{}])[0].get("transferPlan", {}).get("mode")
            if current != cfg.transfer_mode:
                await client.update_tool(t["id"], body)
            return t["id"]
    made = await client.create_tool(body)
    return made["id"]


def _managed_ids(remote: list[dict[str, Any]], ours_url: str, cfg: VapiConfig) -> set[str]:
    """Tool ids ESTARA owns on the assistant (replaced on every sync). Anything else the
    administrator attached in Vapi is left in place."""
    out = {t["id"] for t in remote if _ours(t, ours_url) or t.get("type") == "endCall"}
    for t in remote:
        if t.get("type") == "transferCall" and cfg.transfer_number in {
            d.get("number") for d in t.get("destinations") or []
        }:
            out.add(t["id"])
    return out


def assistant_patch(assistant: dict[str, Any], ids: list[str], cfg: VapiConfig) -> dict[str, Any]:
    if cfg.mode == "adopt":
        # Only the tool list changes; the model object is sent back exactly as Vapi returned
        # it. Vapi's API reference doesn't say whether a PATCHed `model` is merged or replaced,
        # so it is always sent complete. The prompt is written only if the admin opted in.
        model = dict(assistant.get("model") or {})
        if not model.get("provider"):
            raise VapiError("The assistant has no model yet: choose one in the Vapi dashboard")
        model["toolIds"] = ids
        if cfg.manage_prompt:
            model["messages"] = [
                {"role": "system", "content": system_prompt(addendum=cfg.prompt_addendum)}
            ] + [m for m in model.get("messages") or [] if m.get("role") != "system"]
        patch: dict[str, Any] = {"model": model}
        if cfg.manage_events:
            patch["server"] = cfg.server_block(EVENTS_PATH)
            patch["serverMessages"] = SERVER_MESSAGES
        return patch
    model = {
        k: v
        for k, v in (assistant.get("model") or {}).items()
        if k not in ("toolIds", "tools") and (cfg.manage_prompt is False or k != "messages")
    }
    # Inline tools: ESTARA's old inline copies (or nameless leftovers) are replaced by the
    # attached ones; anyone else's inline tools are kept.
    inline = [
        t
        for t in (assistant.get("model") or {}).get("tools") or []
        if _name(t)
        and _name(t) not in ("function",)
        and tool_registry.internal_name_for(_name(t)) is None
    ]
    if inline:
        model["tools"] = inline
    if not model.get("provider"):
        raise VapiError("The assistant has no model yet: choose one in the Vapi dashboard")
    model["toolIds"] = ids
    if cfg.manage_prompt:
        model["messages"] = [
            {"role": "system", "content": system_prompt(addendum=cfg.prompt_addendum)}
        ]
    artifact = dict(assistant.get("artifactPlan") or {}) | {
        "recordingEnabled": cfg.recording_enabled
    }
    patch: dict[str, Any] = {
        "model": model,
        "server": cfg.server_block(EVENTS_PATH),
        "serverMessages": SERVER_MESSAGES,
        "maxDurationSeconds": get_settings().max_call_seconds,
        "artifactPlan": artifact,
        "analysisPlan": {
            "summaryPlan": {"enabled": True},
            "structuredDataPlan": {"enabled": True, "schema": SUMMARY_SCHEMA},
        },
    }
    if cfg.manage_prompt:
        patch["firstMessage"] = cfg.first_message or first_message()
    return patch


async def attach(
    client: VapiAPI,
    ids: list[str],
    config: VapiConfig | None = None,
    *,
    managed_ids: set[str] | None = None,
) -> str | None:
    cfg = _cfg(config)
    assistant = await client.get_assistant(cfg.assistant_id)
    current = list((assistant.get("model") or {}).get("toolIds") or [])
    keep = [i for i in current if managed_ids is not None and i not in managed_ids]
    patch = assistant_patch(assistant, ids + [i for i in keep if i not in ids], cfg)
    refused: list[str] = []
    while True:
        try:
            await client.update_assistant(cfg.assistant_id, patch)
            break
        except VapiError as exc:
            bad = next((k for k in OPTIONAL_PATCH_KEYS if k in str(exc) and k in patch), None)
            if bad is None:
                raise
            patch.pop(bad)  # keep everything else; report what was refused
            refused.append(bad)
    if not refused:
        return None
    return (
        f"Vapi refused {', '.join(refused)}; the rest was applied. "
        + ("Summaries come from ESTARA's own records. " if "analysisPlan" in refused else "")
        + ("Check call recording in the Vapi dashboard. " if "artifactPlan" in refused else "")
    ).strip()


async def verify(
    db: AsyncSession, client: VapiAPI, config: VapiConfig | None = None
) -> dict[str, Any]:
    cfg = _cfg(config)
    remote_list = await client.list_tools()
    ours_url = cfg.base_url() + TOOLS_PATH
    assistant = await client.get_assistant(cfg.assistant_id)
    names, by_internal, _renamed = _plan_names(remote_list, assistant, ours_url)
    attached = set((assistant.get("model") or {}).get("toolIds") or [])
    rows = await _rows(db)
    report, ok_all = [], True
    for body in tool_bodies(cfg, names):
        name = body["_internal"]
        found, row, problems = by_internal.get(name), rows[name], []
        if found is None:
            problems.append("missing in Vapi")
        else:
            if fingerprint(found) != fingerprint(body):
                problems.append("definition differs from the backend registry (run sync)")
            if not tool_registry.is_managed(found):
                problems.append("no ESTARA ownership marker yet (run sync)")
            if found["id"] not in attached:
                problems.append("not attached to the assistant")
        row.status = "verified" if not problems else ("missing" if found is None else "drift")
        row.attached = bool(found and found["id"] in attached)
        row.verify_detail, row.last_verified_at = problems, datetime.now(UTC)
        ok_all &= not problems
        report.append(
            {"tool": name, "vapi_name": names[name], "ok": not problems, "problems": problems}
        )
    model_text = json.dumps(assistant.get("model") or {})
    recording = (assistant.get("artifactPlan") or {}).get("recordingEnabled", True)
    checks: dict[str, bool] = {
        "end_call_attached": any(
            t.get("type") == "endCall" and t["id"] in attached for t in remote_list
        ),
    }
    warnings: list[str] = []
    if cfg.manage_events:
        checks["assistant_events_url"] = (assistant.get("server") or {}).get("url") == (
            cfg.base_url() + EVENTS_PATH
        )
    else:
        warnings.append(
            "Call events are not sent to ESTARA (adopted assistant): call summaries, "
            "transcript checks and transfer outcomes won't be recorded."
        )
    if cfg.mode == "manage":
        checks["recording_setting_applied"] = recording == cfg.recording_enabled
    elif recording:
        warnings.append(
            "Call recording is ON in this assistant (Vapi's default). ESTARA leaves "
            "an adopted assistant's settings alone: turn it off in Vapi unless you "
            "have callers' consent."
        )
    if cfg.manage_prompt:
        checks["assistant_prompt_current"] = PROMPT_VERSION in model_text
    elif PROMPT_VERSION not in model_text:
        warnings.append(
            "The assistant's prompt is not ESTARA's: add the FACTS AND EVIDENCE and "
            "consult_buyer rules from docs/VAPI_MANUAL_VERIFICATION.md."
        )
    if cfg.transfer_enabled:
        checks["transfer_tool_attached"] = any(
            t.get("type") == "transferCall" and t["id"] in attached for t in remote_list
        )
    await db.commit()
    return {
        "ok": ok_all and all(checks.values()),
        "mode": cfg.mode,
        "tools": report,
        "assistant": checks,
        "warnings": warnings,
    }


SAMPLE_ARGS: dict[str, dict[str, Any]] = {
    "get_buyer_profile": {},
    "qualify_buyer": {},
    "search_properties": {"city": "Kolkata", "bedrooms": 3, "budget": "1.5 crore"},
    "recommend_properties": {"city": "Kolkata", "budget": "1.5 crore"},
    "update_buyer_profile": {"name": "Check Caller", "timeline": "in 3 months"},
    "record_insight": {
        "kind": "buying_signal",
        "category": "visit_interest",
        "detail": "check call",
    },
    "request_callback": {"preferred_time": "tomorrow evening", "phone": "+910000000000"},
    "create_follow_up": {"kind": "send_details", "note": "check call"},
    "transfer_to_human": {"reason": "check call"},
    "get_faq_answer": {"question": "What documents do I need to book?"},
    "change_site_visit": {"action": "details"},
    "sales_intelligence": {"utterance": "The price feels too high"},
    "identify_buyer": {"phone": "+910000000000", "name": "Check Caller"},
    "save_buyer_requirement": {
        "key": "near_hospital",
        "priority": "mandatory",
        "value": "within 5 km",
    },
    "search_verified_knowledge": {"question": "What documents do I need to book?"},
    "record_site_visit_interest": {"response": "offered"},
    "consult_buyer": {"message": "I need a 3 BHK in Kolkata, budget 1.5 crore maximum"},
}


def sample_args(name: str, codes: list[str]) -> dict[str, Any]:
    if len(codes) >= 2:
        by_code = {
            "compare_properties": {"property_ids": codes},
            "get_property_details": {"property_id": codes[0]},
            "get_visit_slots": {"property_id": codes[0]},
            "property_location_intelligence": {"property_id": codes[0]},
            "property_deep_analysis": {"property_id": codes[0]},
            "book_site_visit": {
                "property_id": codes[0],
                "slot_id": str(uuid.uuid4()),
                "name": "Check",
                "phone": "+910000000000",
            },
        }
        if name in by_code:
            return by_code[name]
    return SAMPLE_ARGS.get(name, {})


async def test(
    db: AsyncSession,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    url: str | None = None,
    config: VapiConfig | None = None,
    only: list[str] | None = None,
    overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send one real tool-calls request per tool to the gateway (public address unless a
    transport is given). The check call id makes the gateway roll everything back."""
    cfg = _cfg(config)
    codes = list(
        await db.scalars(
            select(Property.property_code)
            .where(Property.availability == "available", Property.project_id.is_not(None))
            .limit(2)
        )
    )
    target = url or (cfg.base_url() + TOOLS_PATH)
    rows = await _rows(db)
    report = []
    async with httpx.AsyncClient(timeout=30, transport=transport) as http:
        for name in only or tool_registry.names():
            args = (overrides or {}).get(name) or sample_args(name, codes)
            body = {
                "message": {
                    "type": "tool-calls",
                    "call": {"id": f"estara-check-{uuid.uuid4()}", "type": "webCall"},
                    "toolCallList": [
                        {
                            "id": "check-1",
                            "type": "function",
                            "function": {"name": name, "arguments": args},
                        }
                    ],
                }
            }
            result: dict[str, Any]
            try:
                r = await http.post(
                    target, json=body, headers={"Authorization": f"Bearer {cfg.webhook_secret}"}
                )
                result = (
                    json.loads(r.json()["results"][0]["result"])
                    if r.status_code == 200
                    else {"status": f"HTTP {r.status_code}"}
                )
            except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
                result = {"status": f"unreachable ({type(exc).__name__})"}
            status = str(result.get("status", ""))
            ok = status not in ("error", "invalid_arguments") and not status.startswith(
                ("HTTP", "unreachable")
            )
            if name in rows:
                rows[name].last_test_at, rows[name].last_test_ok = datetime.now(UTC), ok
            report.append({"tool": name, "ok": ok, "status": status, "result": result})
    await db.commit()
    return {"ok": all(x["ok"] for x in report), "target": target, "tools": report}


async def main(argv: list[str]) -> int:
    from app.integrations.vapi_manager import VapiManager

    action = argv[0] if argv else "all"
    async with sessionmaker()() as db:
        manager = VapiManager(db)
        cfg = await manager.config()
        out: dict[str, Any] = {}
        if action in ("sync", "verify", "all"):
            async with await manager.client() as client:
                if action in ("sync", "all"):
                    out["sync"] = await sync(db, client, cfg)
                if action in ("verify", "all"):
                    out["verify"] = await verify(db, client, cfg)
        if action in ("test", "all"):
            out["test"] = await test(db, config=cfg)
    print(json.dumps(out, indent=1, default=str))
    return 0 if all(v.get("ok", True) for v in out.values() if isinstance(v, dict)) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main(sys.argv[1:])))
    except VapiError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
