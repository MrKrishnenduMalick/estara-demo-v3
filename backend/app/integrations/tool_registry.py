"""The single source of truth for the tools Vapi may call.

Each tool is declared once, next to its handler, with the @tool decorator in app/vapi/tools.py
(name, description, JSON schema). This registry reads those declarations and provides:

- definitions(): the function definitions sent to Vapi by the sync (no second copy anywhere)
- validate(): checks and normalises the arguments the model sent against the same schema
- dispatch(): validate, then run the handler, returning a structured result

Only conversation tools are registered here. Administrative and destructive operations (staff
confirmation of visits, stage changes into negotiation/converted/lost, deleting data, Vapi
configuration) are dashboard-only and never exposed to the voice agent."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from app.vapi import tools as _tools  # registers every handler (import side effect)

Handler = _tools.Handler


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Handler
    start_message: str

    def definition(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


# Ownership (pattern from the Adamas project): every tool ESTARA creates in Vapi ends its
# description with this marker. Sync only ever changes or removes tools that carry it (or, for
# tools created before markers existed, that point at this server). If the assistant already
# has an unrelated tool with the same function name, ESTARA's copy is created as estara_<name>.
OWNERSHIP_MARKER = "[ESTARA-managed tool"
CONFLICT_PREFIX = "estara_"


def version(d: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:10]


def marked(d: dict[str, Any], vapi_name: str | None = None) -> dict[str, Any]:
    """The function definition as sent to Vapi: name (possibly prefixed) + ownership marker."""
    return {
        "name": vapi_name or d["name"],
        "description": f"{d['description']} {OWNERSHIP_MARKER} v{version(d)}]",
        "parameters": d["parameters"],
    }


def is_managed(tool: dict[str, Any]) -> bool:
    return OWNERSHIP_MARKER in str((tool.get("function") or {}).get("description", ""))


def internal_name_for(vapi_name: str | None) -> str | None:
    """Map a function name received from Vapi back to its handler (handles estara_ names)."""
    if not vapi_name:
        return None
    known = set(names())
    if vapi_name in known:
        return vapi_name
    if vapi_name.startswith(CONFLICT_PREFIX) and vapi_name[len(CONFLICT_PREFIX) :] in known:
        return vapi_name[len(CONFLICT_PREFIX) :]
    return None


def specs() -> list[ToolSpec]:
    return [
        ToolSpec(
            name=d["name"],
            description=d["description"],
            parameters=d["parameters"],
            handler=_tools.HANDLERS[d["name"]],
            start_message=_tools.START_MESSAGES.get(d["name"], ""),
        )
        for d in _tools.DEFINITIONS
    ]


def names() -> list[str]:
    return [d["name"] for d in _tools.DEFINITIONS]


def get(name: str) -> ToolSpec | None:
    return next((s for s in specs() if s.name == name), None)


def definitions() -> list[dict[str, Any]]:
    return [s.definition() for s in specs()]


def messages(name: str) -> list[dict[str, str]]:
    return _tools.tool_messages(name)


# ---------------------------------------------------------------- argument validation

_TRUE = {"true", "yes", "y", "1"}
_FALSE = {"false", "no", "n", "0"}


def _coerce(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> Any:
    kind = schema.get("type")
    if value is None:
        return None
    if kind == "string":
        if isinstance(value, int | float | bool):
            value = str(value)
        if not isinstance(value, str):
            errors.append(f"{path} must be text")
            return None
        value = value.strip()[:2000]
        enum = schema.get("enum")
        if enum and value not in enum:
            low = {str(e).lower(): e for e in enum}
            if value.lower().replace(" ", "_") in low:
                return low[value.lower().replace(" ", "_")]
            errors.append(f"{path} must be one of: {', '.join(map(str, enum))}")
            return None
        return value
    if kind == "integer":
        if isinstance(value, bool):
            errors.append(f"{path} must be a whole number")
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value.strip())
        errors.append(f"{path} must be a whole number")
        return None
    if kind == "number":
        if isinstance(value, bool):
            errors.append(f"{path} must be a number")
            return None
        if isinstance(value, int | float):
            return value
        try:
            return float(str(value).replace(",", ""))
        except ValueError:
            errors.append(f"{path} must be a number")
            return None
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in _TRUE:
            return True
        if str(value).strip().lower() in _FALSE:
            return False
        errors.append(f"{path} must be true or false")
        return None
    if kind == "array":
        if isinstance(value, str | int | float):
            value = [value]  # a single value where a list is expected
        if not isinstance(value, list):
            errors.append(f"{path} must be a list")
            return None
        item = schema.get("items") or {}
        out = [_coerce(v, item, f"{path}[{i}]", errors) for i, v in enumerate(value[:20])]
        return [v for v in out if v is not None]
    if kind == "object":
        if not isinstance(value, dict):
            errors.append(f"{path} must be an object")
            return None
        props = schema.get("properties")
        if not props:
            return value
        return _object(value, schema, path, errors)
    return value


def _object(value: dict[str, Any], schema: dict[str, Any], path: str, errors: list[str]) -> Any:
    props = schema.get("properties") or {}
    out: dict[str, Any] = {}
    for key, sub in props.items():
        if key in value:
            v = _coerce(value[key], sub, f"{path}.{key}" if path else key, errors)
            if v is not None:
                out[key] = v
    for key in schema.get("required") or []:
        if out.get(key) in (None, "", []):
            errors.append(f"{path + '.' if path else ''}{key} is required")
    return out


def validate(name: str, args: Any) -> tuple[dict[str, Any], list[str]]:
    """Unknown fields are dropped; text numbers and yes/no become numbers and booleans;
    anything that cannot be understood is reported, never guessed."""
    spec = get(name)
    if spec is None:
        return {}, [f"unknown tool {name}"]
    errors: list[str] = []
    clean = _object(args if isinstance(args, dict) else {}, spec.parameters, "", errors)
    return clean, errors


async def dispatch(ctx: _tools.ToolContext, name: str, args: Any) -> tuple[dict[str, Any], bool]:
    """Run one tool. Returns (result, ok). Invalid arguments never reach the handler."""
    spec = get(name)
    if spec is None:
        return {"status": "error", "message": f"Unknown tool {name}"}, False
    clean, errors = validate(name, args)
    if errors:
        return {
            "status": "invalid_arguments",
            "errors": errors[:6],
            "instruction": "Fix these arguments and call the tool again. If you are missing "
            "information, ask the caller for it first.",
        }, False
    return await spec.handler(ctx, clean), True
