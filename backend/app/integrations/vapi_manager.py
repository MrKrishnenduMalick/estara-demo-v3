"""The Vapi integration manager: everything the dashboard does with Vapi goes through here.

    connect (validate + store the key) -> list/select/create assistant -> sync tools from the
    registry -> attach -> verify -> test, with every step recorded in integration_runs.

Settings saved from the dashboard (integration_configs row "vapi") take precedence over
environment variables, which remain supported for existing deployments and the command line.
The private API key and webhook secret are encrypted at rest and never leave the server."""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import secretbox
from app.integrations import tool_registry
from app.integrations.vapi_api import VapiAPI, VapiError
from app.models import IntegrationConfig, IntegrationRun, VapiTool
from app.settings import get_settings
from app.vapi import sync as vapi_sync
from app.vapi.prompt import PROMPT_VERSION, first_message, system_prompt

NAME = "vapi"
TRANSFER_MODES = ("blind-transfer", "warm-transfer-say-summary", "warm-transfer-say-message")

# What the dashboard may change on the assistant, and where everything else is managed.
EDITABLE_FIELDS = {
    "name": "Assistant name",
    "first_message": "First message (stored by ESTARA, applied on sync)",
    "prompt_addendum": "Extra instructions appended to ESTARA's system prompt (applied on sync)",
    "model_provider": "Language model provider",
    "model": "Language model",
    "temperature": "Model temperature",
    "voice_provider": "Voice provider",
    "voice_id": "Voice",
    "transcriber_language": "Speech recognition language",
}
MANAGED_ELSEWHERE = {
    "system prompt core": "ESTARA (app/vapi/prompt.py): honesty and tool rules, versioned",
    "tools": "ESTARA tool registry, attached by Sync tools",
    "server URL and webhook auth": "ESTARA, set by Sync tools",
    "call recording": "RECORDING_ENABLED environment setting (off by default)",
    "max call length": "MAX_CALL_SECONDS environment setting",
    "phone numbers, billing, voice cloning": "Vapi dashboard",
}


class IntegrationError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


class VapiManager:
    def __init__(
        self, db: AsyncSession, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.db = db
        self.transport = transport  # tests use a stand-in Vapi

    # ------------------------------------------------------------------ stored settings

    async def row(self) -> IntegrationConfig:
        row = await self.db.get(IntegrationConfig, NAME)
        if row is None:
            row = IntegrationConfig(name=NAME, options={})
            self.db.add(row)
            await self.db.flush()
        return row

    async def api_key(self) -> tuple[str | None, str | None]:
        """(key, where it came from)."""
        row = await self.db.get(IntegrationConfig, NAME)
        if row and row.api_key_enc:
            return secretbox.open_(row.api_key_enc), "dashboard"
        s = get_settings()
        if s.vapi_api_key:
            return s.vapi_api_key.get_secret_value(), "environment"
        return None, None

    async def webhook_secret(self) -> str | None:
        s = get_settings()
        if s.vapi_webhook_secret:
            return s.vapi_webhook_secret.get_secret_value()
        row = await self.db.get(IntegrationConfig, NAME)
        if row and row.webhook_secret_enc:
            try:
                return secretbox.open_(row.webhook_secret_enc)
            except secretbox.SecretError:
                return None
        return None

    async def ensure_webhook_secret(self) -> str:
        existing = await self.webhook_secret()
        if existing:
            return existing
        value = secrets.token_urlsafe(32)
        (await self.row()).webhook_secret_enc = secretbox.seal(value)
        return value

    async def config(self) -> vapi_sync.VapiConfig:
        cfg = vapi_sync.VapiConfig.from_env()
        row = await self.db.get(IntegrationConfig, NAME)
        if row:
            o = row.options or {}
            cfg.assistant_id = row.assistant_id or cfg.assistant_id
            cfg.credential_id = row.credential_id or cfg.credential_id
            cfg.public_base_url = (row.public_base_url or cfg.public_base_url).rstrip("/")
            cfg.transfer_number = o.get("transfer_number") or cfg.transfer_number
            cfg.transfer_mode = o.get("transfer_mode") or cfg.transfer_mode
            cfg.mode = o.get("mode", "manage")
            cfg.manage_prompt = o.get("manage_prompt", cfg.mode == "manage")
            cfg.manage_events = o.get("manage_events", cfg.mode == "manage")
            cfg.prompt_addendum = o.get("prompt_addendum", "")
            cfg.first_message = o.get("first_message", "")
            cfg.options = o
        cfg.webhook_secret = await self.webhook_secret() or ""
        return cfg

    async def client(self, api_key: str | None = None) -> VapiAPI:
        key = api_key
        if key is None:
            key, _ = await self.api_key()
        if not key:
            raise VapiError(
                "Vapi is not connected: enter the private API key on the Vapi integration page "
                "(or set VAPI_API_KEY)"
            )
        return VapiAPI(key, transport=self.transport)

    # ------------------------------------------------------------------ history

    async def _run(
        self,
        action: str,
        actor: str,
        work: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Run one step and record it, whether it worked or not. Failures are reported with
        Vapi's own message; nothing is claimed that did not happen."""
        run = IntegrationRun(integration=NAME, action=action, actor=actor)
        self.db.add(run)
        try:
            out = await work()
            run.ok = bool(out.get("ok", True))
            run.summary = _summarise(out)
            row = await self.row()
            row.last_checked_at, row.last_error = _now(), None
            return out
        except (VapiError, secretbox.SecretError, IntegrationError) as exc:
            run.ok, run.error = False, str(exc)[:1000]
            row = await self.row()
            row.last_error, row.last_checked_at = str(exc)[:1000], _now()
            raise
        finally:
            run.finished_at = _now()
            await self.db.commit()

    async def history(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = await self.db.scalars(
            select(IntegrationRun)
            .where(IntegrationRun.integration == NAME)
            .order_by(IntegrationRun.started_at.desc())
            .limit(min(limit, 200))
        )
        return [
            {
                "id": str(r.id),
                "action": r.action,
                "ok": r.ok,
                "actor": r.actor,
                "summary": r.summary,
                "error": r.error,
                "started_at": r.started_at.isoformat(),
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ connection

    async def connect(self, api_key: str, actor: str) -> dict[str, Any]:
        key = api_key.strip()
        if len(key) < 8:
            raise IntegrationError("That does not look like a Vapi private API key")

        async def work() -> dict[str, Any]:
            async with await self.client(key) as c:
                assistants = await c.list_assistants(limit=100)
            row = await self.row()
            row.api_key_enc, row.key_hint = secretbox.seal(key), secretbox.hint(key)
            row.status, row.connected_at, row.updated_by = "connected", _now(), actor
            await self.ensure_webhook_secret()
            return {"ok": True, "assistants": len(assistants)}

        return await self._run("connect", actor, work)

    async def disconnect(self, actor: str) -> dict[str, Any]:
        async def work() -> dict[str, Any]:
            row = await self.row()
            row.api_key_enc = row.key_hint = None
            row.status, row.updated_by = "not_connected", actor
            return {"ok": True, "note": "The saved key was removed. Vapi itself is unchanged."}

        return await self._run("disconnect", actor, work)

    async def test_connection(
        self, actor: str, *, backend: httpx.AsyncBaseTransport | None = None
    ) -> dict[str, Any]:
        """Step-by-step check (Adamas pattern): key, assistant, ESTARA tools attached, and a real
        tool call to this backend's PUBLIC address with the secret Vapi uses. A step is passed
        only when Vapi or the backend confirmed it."""

        async def work() -> dict[str, Any]:
            steps: list[dict[str, str]] = []

            def step(name: str, status: str, detail: str) -> None:
                steps.append({"step": name, "status": status, "detail": detail})

            key, where = await self.api_key()
            cfg = await self.config()
            async with await self.client() as c:
                try:
                    found = await c.list_assistants(limit=100)
                    step(
                        "Vapi account",
                        "ok",
                        f"The private key ({where}) is valid; "
                        f"{len(found)} assistant(s) in the account.",
                    )
                except VapiError as exc:
                    step("Vapi account", "failed", str(exc))
                    return {"ok": False, "steps": steps}
                if cfg.assistant_id:
                    try:
                        a = await c.get_assistant(cfg.assistant_id)
                        model = a.get("model") or {}
                        step(
                            "Assistant",
                            "ok",
                            f"{a.get('name')} ({cfg.assistant_id}), "
                            f"{model.get('provider')}/{model.get('model')}, mode {cfg.mode}.",
                        )
                        attached = set(model.get("toolIds") or [])
                        rows = [
                            r
                            for r in await self.db.scalars(select(VapiTool))
                            if r.name in tool_registry.names()
                        ]
                        ids = [r.vapi_tool_id for r in rows if r.vapi_tool_id]
                        missing = [r.name for r in rows if r.vapi_tool_id not in attached]
                        if not ids:
                            step(
                                "ESTARA tools attached", "failed", "Not synced yet: run Sync tools."
                            )
                        elif missing:
                            step(
                                "ESTARA tools attached",
                                "failed",
                                f"{len(missing)} not attached ({', '.join(missing[:4])}): "
                                "run Sync tools.",
                            )
                        else:
                            step(
                                "ESTARA tools attached",
                                "ok",
                                f"{len(ids)} of {len(tool_registry.names())}",
                            )
                        if (a.get("artifactPlan") or {}).get("recordingEnabled", True):
                            step("Call recording", "warning", "Recording is on in this assistant.")
                    except VapiError as exc:
                        step("Assistant", "failed", str(exc))
                else:
                    step("Assistant", "skipped", "No assistant selected yet.")
            await self._selftest(cfg, step, backend)
            failed = [x for x in steps if x["status"] == "failed"]
            if where == "dashboard" and not any(x["step"] == "Vapi account" for x in failed):
                (await self.row()).status = "connected"
            return {"ok": not failed, "key_source": where, "key": bool(key), "steps": steps}

        return await self._run("test_connection", actor, work)

    async def _selftest(
        self, cfg: vapi_sync.VapiConfig, step: Any, transport: httpx.AsyncBaseTransport | None
    ) -> None:
        """POST a tool call to the public tools URL exactly as Vapi would. The call id starts
        with estara-check-, so the gateway rolls back everything it did."""
        if not cfg.public_base_url:
            step("Backend receives tool calls", "skipped", "No public address set.")
            return
        if not cfg.webhook_secret:
            step("Backend receives tool calls", "failed", "No webhook secret yet.")
            return
        url = cfg.public_base_url + vapi_sync.TOOLS_PATH
        body = {
            "message": {
                "type": "tool-calls",
                "call": {"id": f"estara-check-selftest-{secrets.token_hex(4)}", "type": "webCall"},
                "toolCallList": [
                    {
                        "id": "selftest",
                        "type": "function",
                        "function": {
                            "name": "get_faq_answer",
                            "arguments": {"question": "What documents do I need to book?"},
                        },
                    }
                ],
            }
        }
        try:
            async with httpx.AsyncClient(timeout=45, transport=transport) as h:
                r = await h.post(
                    url, json=body, headers={"Authorization": f"Bearer {cfg.webhook_secret}"}
                )
        except httpx.HTTPError as exc:
            step(
                "Backend receives tool calls",
                "failed",
                f"Could not reach {url} ({type(exc).__name__}). A sleeping free instance can "
                "take up to a minute to wake; try again, and check the address.",
            )
            return
        if r.status_code == 401:
            step(
                "Backend receives tool calls",
                "failed",
                f"{url} refused the webhook secret (401). Is that address this deployment?",
            )
        elif r.status_code >= 400:
            step("Backend receives tool calls", "failed", f"{url} answered HTTP {r.status_code}.")
        else:
            try:
                result = r.json()["results"][0]["result"]
            except (ValueError, KeyError, IndexError):
                result = ""
            if '"status": "error"' in result or not result:
                step(
                    "Backend receives tool calls",
                    "failed",
                    "The backend answered but the test tool returned no result.",
                )
            else:
                step(
                    "Backend receives tool calls",
                    "ok",
                    f"{url} accepted the secret and ran get_faq_answer (rolled back).",
                )

    async def save_settings(self, values: dict[str, Any], actor: str) -> dict[str, Any]:
        """Server-side settings for the integration (no Vapi call)."""
        row = await self.row()
        options = dict(row.options or {})
        if "public_base_url" in values:
            url = str(values["public_base_url"] or "").strip().rstrip("/")
            if (
                url
                and not url.startswith("https://")
                and get_settings().environment == "production"
            ):
                raise IntegrationError("The public address must start with https://")
            row.public_base_url = url or None
        if "credential_id" in values:
            row.credential_id = str(values["credential_id"] or "").strip() or None
        if "transfer_number" in values:
            number = str(values["transfer_number"] or "").strip()
            if number and not (number.startswith("+") and number[1:].isdigit()):
                raise IntegrationError("The transfer number must be in E.164 form, e.g. +9198...")
            options["transfer_number"] = number
        if "transfer_mode" in values:
            if values["transfer_mode"] not in TRANSFER_MODES:
                raise IntegrationError(f"Transfer mode must be one of {', '.join(TRANSFER_MODES)}")
            options["transfer_mode"] = values["transfer_mode"]
        if "manage_prompt" in values:
            options["manage_prompt"] = bool(values["manage_prompt"])
        if "manage_events" in values:
            options["manage_events"] = bool(values["manage_events"])
        if "public_key" in values:
            options["public_key"] = str(values["public_key"] or "").strip()
        row.options, row.updated_by = options, actor
        self.db.add(
            IntegrationRun(
                integration=NAME,
                action="settings",
                actor=actor,
                ok=True,
                summary={"changed": sorted(values)},
                finished_at=_now(),
            )
        )
        await self.db.commit()
        return {"ok": True}

    # ------------------------------------------------------------------ assistants

    async def list_assistants(self) -> list[dict[str, Any]]:
        cfg = await self.config()
        async with await self.client() as c:
            items = await c.list_assistants(limit=100)
        return [_assistant_card(a, cfg.assistant_id) for a in items]

    async def select_assistant(
        self,
        assistant_id: str,
        actor: str,
        *,
        mode: str = "adopt",
        manage_events: bool = False,
        manage_prompt: bool = False,
    ) -> dict[str, Any]:
        """Use an assistant that already exists in the account.

        mode "adopt" (default, as in the Adamas project): only the assistant's tool list is
        changed on sync; its prompt, model, voice, recording and other settings are left
        exactly as they are. The events address (call summaries, transcript checks, transfer
        outcomes) is set only if manage_events is on. mode "manage" lets ESTARA write the
        prompt, first message, events and recording setting, as for an assistant it created."""
        if mode not in ("adopt", "manage"):
            raise IntegrationError("Mode must be adopt or manage")

        async def work() -> dict[str, Any]:
            async with await self.client() as c:
                a = await c.get_assistant(assistant_id)  # proves it exists in this account
            row = await self.row()
            row.assistant_id, row.assistant_name = a["id"], a.get("name")
            row.options = {
                **(row.options or {}),
                "mode": mode,
                "manage_events": True if mode == "manage" else bool(manage_events),
                "manage_prompt": True if mode == "manage" else bool(manage_prompt),
            }
            row.updated_by = actor
            await self._mark_tools_unattached()
            model = a.get("model") or {}
            return {
                "ok": True,
                "assistant": _assistant_card(a, a["id"]),
                "mode": mode,
                "kept": None
                if mode == "manage"
                else (
                    f"Model {model.get('provider')}/{model.get('model')}, voice "
                    f"{(a.get('voice') or {}).get('provider')}, prompt and other settings will "
                    "not be changed; only ESTARA's tools are added to its tool list."
                ),
            }

        return await self._run("select_assistant", actor, work)

    async def create_assistant(
        self, name: str, model_provider: str, model: str, actor: str
    ) -> dict[str, Any]:
        async def work() -> dict[str, Any]:
            cfg = await self.config()
            body: dict[str, Any] = {
                "name": name[:40],
                "firstMessage": cfg.first_message or first_message(),
                "model": {
                    "provider": model_provider,
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt(addendum=cfg.prompt_addendum)}
                    ],
                },
                "artifactPlan": {"recordingEnabled": cfg.recording_enabled},
            }
            async with await self.client() as c:
                a = await c.create_assistant(body)
            row = await self.row()
            row.assistant_id, row.assistant_name, row.updated_by = a["id"], a.get("name"), actor
            row.options = {
                **(row.options or {}),
                "mode": "manage",
                "manage_events": True,
                "manage_prompt": True,
            }
            await self._mark_tools_unattached()
            return {
                "ok": True,
                "assistant": _assistant_card(a, a["id"]),
                "next": "Run Sync tools to attach ESTARA's tools and webhook.",
            }

        return await self._run("create_assistant", actor, work)

    async def _mark_tools_unattached(self) -> None:
        for r in await self.db.scalars(select(VapiTool)):
            r.attached, r.status = False, "not_synced" if r.status != "error" else r.status

    async def assistant_config(self) -> dict[str, Any]:
        cfg = await self.config()
        if not cfg.assistant_id:
            raise IntegrationError("No assistant selected")
        async with await self.client() as c:
            a = await c.get_assistant(cfg.assistant_id)
        return _assistant_view(a, cfg)

    async def update_assistant(self, values: dict[str, Any], actor: str) -> dict[str, Any]:
        """Change the editable settings. Each requested value is read back from Vapi after the
        update and reported as applied or not applied."""
        unknown = sorted(set(values) - set(EDITABLE_FIELDS))
        if unknown:
            raise IntegrationError(f"These settings are not editable here: {', '.join(unknown)}")

        async def work() -> dict[str, Any]:
            cfg = await self.config()
            if not cfg.assistant_id:
                raise IntegrationError("No assistant selected")
            row = await self.row()
            options = dict(row.options or {})
            stored = {}
            for k in ("first_message", "prompt_addendum"):
                if k in values:
                    options[k] = str(values[k] or "")[:4000]
                    stored[k] = "saved; applied to Vapi on the next Sync tools"
            row.options = options
            async with await self.client() as c:
                current = await c.get_assistant(cfg.assistant_id)
                patch: dict[str, Any] = {}
                if "name" in values:
                    patch["name"] = str(values["name"])[:40]
                model = dict(current.get("model") or {})
                model.pop("tools", None)
                model_changed = False
                for field_, key in (
                    ("model_provider", "provider"),
                    ("model", "model"),
                    ("temperature", "temperature"),
                ):
                    if field_ in values:
                        model[key] = values[field_]
                        model_changed = True
                if model_changed:
                    patch["model"] = model
                voice = dict(current.get("voice") or {})
                if "voice_provider" in values or "voice_id" in values:
                    if "voice_provider" in values:
                        voice["provider"] = values["voice_provider"]
                    if "voice_id" in values:
                        voice["voiceId"] = values["voice_id"]
                    patch["voice"] = voice
                if "transcriber_language" in values:
                    patch["transcriber"] = dict(current.get("transcriber") or {}) | {
                        "language": values["transcriber_language"]
                    }
                after = current
                if patch:
                    await c.update_assistant(cfg.assistant_id, patch)
                    after = await c.get_assistant(cfg.assistant_id)
            view = _flat(after)
            applied, not_applied = {}, {}
            for k, v in values.items():
                if k in stored:
                    continue
                (applied if view.get(k) == v else not_applied)[k] = view.get(k)
            if "name" in values:
                row.assistant_name = after.get("name")
            return {
                "ok": not not_applied,
                "applied": applied,
                "not_applied": not_applied,
                "stored": stored,
            }

        return await self._run("update_assistant", actor, work)

    # ------------------------------------------------------------------ tools

    async def sync(self, actor: str) -> dict[str, Any]:
        async def work() -> dict[str, Any]:
            await self.ensure_webhook_secret()
            await self.db.flush()
            cfg = await self.config()
            async with await self.client() as c:
                return await vapi_sync.sync(self.db, c, cfg)

        return await self._run("sync", actor, work)

    async def verify(self, actor: str) -> dict[str, Any]:
        async def work() -> dict[str, Any]:
            cfg = await self.config()
            if not cfg.assistant_id:
                raise IntegrationError("No assistant selected")
            async with await self.client() as c:
                return await vapi_sync.verify(self.db, c, cfg)

        return await self._run("verify", actor, work)

    async def test_tools(
        self,
        actor: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        url: str | None = None,
        only: list[str] | None = None,
        args: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async def work() -> dict[str, Any]:
            cfg = await self.config()
            if not cfg.webhook_secret:
                raise IntegrationError(
                    "No webhook secret yet: connect Vapi (or set VAPI_WEBHOOK_SECRET) first"
                )
            overrides = {only[0]: args} if only and args else None
            out = await vapi_sync.test(
                self.db, transport=transport, url=url, config=cfg, only=only, overrides=overrides
            )
            out["kind"] = (
                "in-process gateway test (no Vapi involved)"
                if transport
                else "request to the public tools URL (no Vapi involved)"
            )
            return out

        return await self._run("test_tool" if only else "test", actor, work)

    # ------------------------------------------------------------------ status

    async def status(self) -> dict[str, Any]:
        s = get_settings()
        row = await self.db.get(IntegrationConfig, NAME)
        try:
            key, where = await self.api_key()
            key_error = None
        except secretbox.SecretError as exc:
            key, where, key_error = None, "dashboard", str(exc)
        cfg = await self.config()
        tools = {r.name: r for r in await self.db.scalars(select(VapiTool))}
        names = tool_registry.names()
        missing = [
            label
            for label, ok in (
                ("Vapi private API key", bool(key)),
                ("Assistant", bool(cfg.assistant_id)),
                ("Public https address of this API (PUBLIC_BASE_URL)", bool(cfg.public_base_url)),
                ("Webhook authentication", bool(cfg.credential_id or cfg.webhook_secret)),
            )
            if not ok
        ]
        attached = sum(1 for n in names if tools.get(n) and tools[n].attached)
        verified = sum(1 for n in names if tools.get(n) and tools[n].status == "verified")
        last = await self.db.scalar(
            select(IntegrationRun)
            .where(IntegrationRun.integration == NAME, IntegrationRun.action == "sync")
            .order_by(IntegrationRun.started_at.desc())
            .limit(1)
        )
        if missing:
            state = "incomplete"
        elif verified == len(names):
            state = "verified"
        elif attached == len(names):
            state = "synced"
        else:
            state = "needs_sync"
        base = cfg.public_base_url
        return {
            "state": state,
            "missing": missing,
            "key": {
                "set": bool(key),
                "source": where,
                "hint": row.key_hint if row and where == "dashboard" else None,
                "error": key_error,
            },
            "assistant": {
                "id": cfg.assistant_id or None,
                "name": row.assistant_name if row else None,
            },
            "public_base_url": base or None,
            "tools_url": f"{base}{vapi_sync.TOOLS_PATH}" if base else None,
            "events_url": f"{base}{vapi_sync.EVENTS_PATH}" if base else None,
            "auth_mode": "credential"
            if cfg.credential_id
            else ("header" if cfg.webhook_secret else None),
            "credential_id": cfg.credential_id or None,
            "webhook_secret_set": bool(cfg.webhook_secret),
            "transfer": {
                "number_set": bool(cfg.transfer_number),
                "mode": cfg.transfer_mode,
                "enabled": cfg.transfer_enabled,
                "note": "Live transfer is off in demo mode" if s.demo_mode else None,
            },
            "recording_enabled": cfg.recording_enabled,
            "mode": cfg.mode,
            "manage_events": cfg.manage_events,
            "manage_prompt": cfg.manage_prompt,
            "prompt_version": PROMPT_VERSION,
            "public_key_set": bool((cfg.options or {}).get("public_key") or s.vapi_public_key),
            "tools": {"total": len(names), "attached": attached, "verified": verified},
            "last_sync": {
                "at": last.started_at.isoformat(),
                "ok": last.ok,
                "error": last.error,
            }
            if last
            else None,
            "last_error": row.last_error if row else None,
            "connected_at": row.connected_at.isoformat() if row and row.connected_at else None,
            "editable": EDITABLE_FIELDS,
            "managed_elsewhere": MANAGED_ELSEWHERE,
        }


async def public_voice(db: AsyncSession) -> tuple[str, str]:
    """(public key, assistant id) for the website's live-voice button."""
    s = get_settings()
    row = await db.get(IntegrationConfig, NAME)
    public_key = ((row.options or {}).get("public_key") if row else "") or s.vapi_public_key
    assistant = (row.assistant_id if row else "") or s.vapi_assistant_id
    return public_key or "", assistant or ""


async def gateway_secret(db: AsyncSession) -> str | None:
    return await VapiManager(db).webhook_secret()


def _assistant_card(a: dict[str, Any], selected: str | None) -> dict[str, Any]:
    model = a.get("model") or {}
    voice = a.get("voice") or {}
    return {
        "id": a.get("id"),
        "name": a.get("name") or "(unnamed)",
        "model": f"{model.get('provider', '?')} / {model.get('model', '?')}",
        "voice": f"{voice.get('provider', '?')} / {voice.get('voiceId', '?')}",
        "tools": len(model.get("toolIds") or []),
        "updated_at": a.get("updatedAt"),
        "selected": a.get("id") == selected,
    }


def _flat(a: dict[str, Any]) -> dict[str, Any]:
    model, voice = a.get("model") or {}, a.get("voice") or {}
    return {
        "name": a.get("name"),
        "model_provider": model.get("provider"),
        "model": model.get("model"),
        "temperature": model.get("temperature"),
        "voice_provider": voice.get("provider"),
        "voice_id": voice.get("voiceId"),
        "transcriber_language": (a.get("transcriber") or {}).get("language"),
    }


def _assistant_view(a: dict[str, Any], cfg: vapi_sync.VapiConfig) -> dict[str, Any]:
    model = a.get("model") or {}
    prompt = next(
        (m.get("content", "") for m in model.get("messages") or [] if m.get("role") == "system"),
        "",
    )
    server = a.get("server") or {}
    return {
        "id": a.get("id"),
        "settings": _flat(a),
        "first_message": a.get("firstMessage"),
        "system_prompt_preview": prompt[:1200],
        "prompt_is_estara": PROMPT_VERSION in prompt,
        "prompt_addendum": cfg.prompt_addendum,
        "stored_first_message": cfg.first_message,
        "server_url": server.get("url"),
        "server_auth": "credential"
        if server.get("credentialId")
        else ("header" if server.get("headers") else "none"),
        "server_messages": a.get("serverMessages") or [],
        "tool_ids": model.get("toolIds") or [],
        "max_duration_seconds": a.get("maxDurationSeconds"),
        "recording_enabled": (a.get("artifactPlan") or {}).get("recordingEnabled", True),
        "editable": EDITABLE_FIELDS,
        "managed_elsewhere": MANAGED_ELSEWHERE,
    }


def _summarise(out: dict[str, Any]) -> dict[str, Any]:
    keep: dict[str, Any] = {}
    for k, v in out.items():
        if k in ("tools",) and isinstance(v, list):
            keep["tools_ok"] = sum(1 for t in v if t.get("ok"))
            keep["tools_failed"] = [t.get("tool") for t in v if not t.get("ok")][:30]
        elif k == "assistant" and isinstance(v, dict) and "id" in v:
            keep["assistant"] = {"id": v.get("id"), "name": v.get("name")}
        elif isinstance(v, list):
            keep[k] = v[:30]
        elif isinstance(v, str | int | float | bool | type(None)):
            keep[k] = v
        elif isinstance(v, dict):
            keep[k] = {
                kk: vv
                for kk, vv in list(v.items())[:30]
                if isinstance(vv, str | int | float | bool | type(None) | list)
            }
    return keep
