"""Vapi REST API client (https://api.vapi.ai). The private API key stays on the server.

Endpoints used (checked against docs.vapi.ai, December 2026):

    GET    /assistant              list assistants (plain JSON array; ?limit up to 1000)
    GET    /assistant/{id}         one assistant
    POST   /assistant              create an assistant
    PATCH  /assistant/{id}         update an assistant
    GET    /tool                   list tools (plain JSON array)
    GET    /tool/{id}              one tool
    POST   /tool                   create a tool (function, endCall, transferCall, ...)
    PATCH  /tool/{id}              update a tool (body without "type")
    DELETE /tool/{id}              delete a tool

Errors carry Vapi's HTTP status and message. 429 and 5xx answers are retried (honouring
Retry-After) for requests that are safe to repeat."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.settings import get_settings

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3


class VapiError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class VapiAPI:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 20,
    ) -> None:
        s = get_settings()
        if api_key is None:
            if s.vapi_api_key is None:
                raise VapiError(
                    "VAPI_API_KEY is not set (the private key, server only). "
                    "Enter it on the dashboard's Vapi integration page."
                )
            api_key = s.vapi_api_key.get_secret_value()
        if not api_key.strip():
            raise VapiError("The Vapi API key is empty")
        self.http = httpx.AsyncClient(
            base_url=base_url or s.vapi_base_url,
            timeout=timeout,
            transport=transport,
            headers={"Authorization": f"Bearer {api_key.strip()}"},
        )
        self._sleep = asyncio.sleep

    async def __aenter__(self) -> VapiAPI:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self.http.aclose()

    # ------------------------------------------------------------------ transport

    async def req(self, method: str, path: str, **kw: Any) -> Any:
        # A POST that Vapi refused with 429 was not executed, so it is safe to repeat; a 5xx
        # on POST may have been, so only reads, PATCH and DELETE (idempotent) retry those.
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                r = await self.http.request(method, path, **kw)
            except httpx.HTTPError as exc:
                if attempt < MAX_ATTEMPTS and method != "POST":
                    await self._sleep(0.5 * attempt)
                    continue
                raise VapiError(f"Could not reach Vapi ({type(exc).__name__})") from None
            retryable = r.status_code == 429 or (
                r.status_code in RETRY_STATUSES and method != "POST"
            )
            if retryable and attempt < MAX_ATTEMPTS:
                await self._sleep(_retry_after(r, attempt))
                continue
            if r.status_code >= 400:
                raise VapiError(
                    f"Vapi {method} {path}: HTTP {r.status_code} {_message(r)}", r.status_code
                )
            return r.json() if r.content else None
        raise VapiError(f"Vapi {method} {path}: gave up after {MAX_ATTEMPTS} attempts")

    # ------------------------------------------------------------------ assistants

    async def list_assistants(self, limit: int = 100) -> list[dict[str, Any]]:
        out = await self.req("GET", "/assistant", params={"limit": limit})
        return out if isinstance(out, list) else []

    async def get_assistant(self, assistant_id: str) -> dict[str, Any]:
        return await self.req("GET", f"/assistant/{assistant_id}")

    async def create_assistant(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self.req("POST", "/assistant", json=body)

    async def update_assistant(self, assistant_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return await self.req("PATCH", f"/assistant/{assistant_id}", json=patch)

    # ------------------------------------------------------------------ tools

    async def list_tools(self, limit: int = 1000) -> list[dict[str, Any]]:
        out = await self.req("GET", "/tool", params={"limit": limit})
        return out if isinstance(out, list) else []

    async def get_tool(self, tool_id: str) -> dict[str, Any]:
        return await self.req("GET", f"/tool/{tool_id}")

    async def create_tool(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self.req("POST", "/tool", json=body)

    async def update_tool(self, tool_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return await self.req(
            "PATCH", f"/tool/{tool_id}", json={k: v for k, v in body.items() if k != "type"}
        )

    async def delete_tool(self, tool_id: str) -> None:
        await self.req("DELETE", f"/tool/{tool_id}")


def _retry_after(r: httpx.Response, attempt: int) -> float:
    try:
        return min(10.0, max(0.2, float(r.headers.get("retry-after", ""))))
    except ValueError:
        return 0.5 * 2**attempt


def _message(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return r.text[:300]
    if isinstance(body, dict):
        msg = body.get("message") or body.get("error") or body
        if isinstance(msg, list):
            msg = "; ".join(str(m) for m in msg)
        return str(msg)[:300]
    return str(body)[:300]
