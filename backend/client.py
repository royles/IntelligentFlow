"""Talking to another Flow service: its REST API with an admin token, and its MCP endpoint.

Every error is turned into `ServiceError` with the token redacted, so a failed call
can be shown in the UI and kept in the activity log without leaking a secret.
"""

import asyncio
from contextlib import asynccontextmanager

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from backend.settings import request_timeout

MAX_TEXT = 20_000


class ServiceError(Exception):
    """`status` is the HTTP status, or 0 when there was no answer; `timed_out` when the service was too slow."""

    def __init__(self, message: str, status: int = 0, timed_out: bool = False):
        super().__init__(message)
        self.status = status
        self.timed_out = timed_out


class ServiceClient:
    """REST calls to one service. `token` is an API token with the admin role on that service, or blank."""

    def __init__(self, base_url: str, token: str = "", name: str = ""):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.name = name or self.base_url

    def _redact(self, text: str) -> str:
        return text.replace(self.token, "***") if self.token else text

    def request(self, method: str, path: str, json_body=None, auth: bool = True, ok=(200, 201, 204), timeout: float | None = None):
        headers = {"Accept": "application/json"}
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            with httpx.Client(timeout=timeout or request_timeout(), follow_redirects=False) as http:
                reply = http.request(method, self.base_url + path, json=json_body, headers=headers)
        except httpx.HTTPError as exc:
            raise ServiceError(self._redact(f"{self.name} could not be reached: {type(exc).__name__}: {exc}"),
                               timed_out=isinstance(exc, httpx.TimeoutException)) from None
        if reply.status_code not in ok:
            raise ServiceError(self._redact(f"{self.name} {method} {path} answered {reply.status_code}: {_detail(reply)}"), reply.status_code)
        if reply.status_code == 204 or not reply.content:
            return None
        try:
            return reply.json()
        except ValueError:
            raise ServiceError(f"{self.name} {method} {path} did not answer with JSON.", reply.status_code) from None

    def get(self, path: str, auth: bool = True, ok=(200,)):
        return self.request("GET", path, auth=auth, ok=ok)

    def post(self, path: str, body: dict | None = None):
        return self.request("POST", path, body or {})

    def put(self, path: str, body: dict):
        return self.request("PUT", path, body)

    def patch(self, path: str, body: dict):
        return self.request("PATCH", path, body)

    def delete(self, path: str, missing_ok: bool = True):
        return self.request("DELETE", path, ok=(200, 204, 404) if missing_ok else (200, 204))

    def status(self, path: str, auth: bool = False) -> int:
        """Just the status code of a GET, or 0 when the service cannot be reached."""
        headers = {"Authorization": f"Bearer {self.token}"} if auth and self.token else {}
        try:
            with httpx.Client(timeout=request_timeout(), follow_redirects=False) as http:
                return http.get(self.base_url + path, headers=headers).status_code
        except httpx.HTTPError:
            return 0


def _detail(reply: httpx.Response) -> str:
    try:
        body = reply.json()
    except ValueError:
        return reply.text[:200]
    detail = body.get("detail") if isinstance(body, dict) else None
    return str(detail if detail is not None else body)[:300]


# --- MCP ---------------------------------------------------------------------------------------

@asynccontextmanager
async def _mcp(url: str, token: str):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(request_timeout(), read=request_timeout() * 3)) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            yield client


def _unwrap(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def _run(coro, label: str, token: str):
    try:
        return asyncio.run(asyncio.wait_for(coro, request_timeout() * 4))
    except BaseException as exc:  # anyio wraps transport failures in exception groups
        detail = _unwrap(exc)
        text = f"MCP at {label} failed: {type(detail).__name__}: {detail}"
        raise ServiceError(text.replace(token, "***") if token else text) from None


async def _describe(url: str, token: str) -> dict:
    async with _mcp(url, token) as client:
        info = client.server_info
        listing = await client.list_tools()
        tools = []
        for tool in listing.tools:
            notes = tool.annotations
            tools.append({
                "name": tool.name,
                "title": tool.title or (notes.title if notes else None) or tool.name,
                "description": (tool.description or "").strip()[:1500],
                "parameters": sorted((tool.input_schema or {}).get("properties", {}).keys()),
                "annotations": {
                    key: value for key, value in {
                        "readOnlyHint": getattr(notes, "read_only_hint", None),
                        "destructiveHint": getattr(notes, "destructive_hint", None),
                        "idempotentHint": getattr(notes, "idempotent_hint", None),
                        "openWorldHint": getattr(notes, "open_world_hint", None),
                    }.items() if value is not None
                } if notes else {},
            })
        return {
            "server_name": getattr(info, "name", "") or "",
            "server_version": getattr(info, "version", "") or "",
            "instructions": (client.instructions or "").strip()[:4000],
            "tools": tools,
        }


def describe_mcp(url: str, token: str) -> dict:
    """The server's name, instructions and tools, from `initialize` and `tools/list`."""
    return _run(_describe(url, token), url, token)


async def _call(url: str, token: str, name: str, arguments: dict) -> str:
    async with _mcp(url, token) as client:
        result = await client.call_tool(name, arguments)
    parts = [getattr(block, "text", None) or f"[{getattr(block, 'type', 'content')}]" for block in result.content or []]
    text = "\n".join(parts) or "(no content)"
    return (f"Error: {text}" if result.is_error else text)[:MAX_TEXT]


def call_mcp(url: str, token: str, name: str, arguments: dict) -> str:
    return _run(_call(url, token, name, arguments), url, token)
