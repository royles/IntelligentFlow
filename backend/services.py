"""The service registry: Flow services, how to reach them, and what probing found.

A service is a base URL plus, optionally, an API token for an admin on that service.
Without a token the hub can still read the public parts (health, manifest, OAuth
metadata, OpenAPI) and so knows what the service offers. With one it can also list
tools and resources and make changes, such as registering MCP servers.

Tokens are kept in the database and never sent back to the browser.
"""

import time
from urllib.parse import urlsplit

from backend import activity, catalog, db, security
from backend.client import ServiceClient, ServiceError, describe_mcp
from backend.errors import BadRequest, NotFound

STATUSES = ("unknown", "up", "degraded", "down")


def _snapshot(row) -> dict:
    return db.loads(row["snapshot"], {})


def public(row) -> dict:
    snap = _snapshot(row)
    profile = snap.get("profile") or {}
    return {
        "id": row["id"], "name": row["name"], "base_url": row["base_url"], "kind": row["kind"], "source": row["source"],
        "enabled": bool(row["enabled"]), "status": row["status"], "last_error": row["last_error"],
        "credential_set": bool(row["credential"]), "owner": row["owner"],
        "created_at": row["created_at"], "updated_at": row["updated_at"], "probed_at": row["probed_at"],
        "description": profile.get("description", ""), "version": profile.get("version", "") or snap.get("mcp", {}).get("server_version", ""),
        "profile_source": profile.get("source", ""),
        "provides": catalog.provided(profile), "consumes": catalog.consumed(profile),
        "mcp_url": mcp_url_of(row["base_url"], profile) if profile.get("mcp") else "",
        "open_url": catalog.ui_link(row["base_url"], profile, "home"),
        "ui": {key: catalog.ui_link(row["base_url"], profile, key) for key in ("models", "peers", "mcp", "mcp_servers", "access")
               if catalog.ui_link(row["base_url"], profile, key)},
        "tool_count": len((snap.get("mcp") or {}).get("tools") or []),
        "resource_counts": {key: len(items) for key, items in (snap.get("resources") or {}).items()},
        "access": snap.get("access", {}),
        "latency_ms": snap.get("latency_ms"),
    }


def detail(row) -> dict:
    snap = _snapshot(row)
    profile = snap.get("profile") or {}
    for spec in profile.get("resources") or []:
        for item in (snap.get("resources") or {}).get(spec.get("key") or spec.get("kind"), []):
            item["open_url"] = catalog.ui_link(row["base_url"], profile, f"resource:{spec.get('kind')}", id=item.get("id", ""))
    return {**public(row), "snapshot": snap}


def mcp_url_of(base_url: str, profile: dict) -> str:
    path = ((profile or {}).get("mcp") or {}).get("path") or "/mcp"
    return base_url.rstrip("/") + (path if path.startswith("/") else "/" + path)


def normalise_url(value: str) -> str:
    url = str(value or "").strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BadRequest("The service URL must be an http or https address, such as https://docflow.example.com.")
    if parts.query or parts.fragment:
        raise BadRequest("Give the service's base URL, without a query or fragment.")
    for suffix in ("/mcp", "/api", "/docs"):
        if parts.path.endswith(suffix):
            url = url[: -len(suffix)]
    return url


# --- storage -----------------------------------------------------------------------------------

_table = db.TableCache("SELECT * FROM services ORDER BY lower(name)")


def _row(service_id: str):
    found = _table.all()
    match = next((item for item in found if item["id"] == service_id), None)
    if match is None:
        wanted = str(service_id).lower()
        match = next((item for item in found if item["name"].lower() == wanted), None)
    if match is None:
        raise NotFound("No such service.")
    return match


def row(service_id: str):
    return _row(service_id)


def rows(enabled_only: bool = False) -> list:
    return [item for item in _table.all() if item["enabled"] or not enabled_only]


def list_services() -> list[dict]:
    return [public(item) for item in rows()]


def get(service_id: str) -> dict:
    return detail(_row(service_id))


def by_url(base_url: str):
    return next((item for item in _table.all() if item["base_url"] == base_url), None)


def client_for(row) -> ServiceClient:
    return ServiceClient(row["base_url"], row["credential"], row["name"])


def create(payload: dict, source: str = "manual", probe_now: bool = True) -> dict:
    url = normalise_url(payload.get("base_url") or payload.get("url"))
    if by_url(url) is not None:
        raise BadRequest(f"{url} is already registered.")
    name = " ".join(str(payload.get("name") or "").split())[:60] or urlsplit(url).hostname
    service_id = db.new_id("svc")
    stamp = db.now_ms()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO services (id, name, base_url, source, credential, enabled, owner, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (service_id, name, url, source, str(payload.get("token") or "").strip(), security.new_owner(), stamp, stamp),
        )
    if probe_now:
        probe(service_id)
    created = get(service_id)
    activity.record("service.added", f"Added {created['name']} ({url}) from {source}.", service_id)
    return created


def update(service_id: str, payload: dict) -> dict:
    current = _row(service_id)
    name = " ".join(str(payload.get("name", current["name"]) or "").split())[:60] or current["name"]
    url = normalise_url(payload["base_url"]) if payload.get("base_url") else current["base_url"]
    other = by_url(url)
    if other is not None and other["id"] != current["id"]:
        raise BadRequest(f"{url} is already registered as {other['name']}.")
    credential = current["credential"]
    if payload.get("clear_token"):
        credential = ""
    elif str(payload.get("token") or "").strip():
        credential = str(payload["token"]).strip()
    enabled = bool(payload.get("enabled", bool(current["enabled"])))
    with db.connection() as conn:
        conn.execute("UPDATE services SET name = ?, base_url = ?, credential = ?, enabled = ?, updated_at = ? WHERE id = ?",
                     (name, url, credential, int(enabled), db.now_ms(), current["id"]))
    changed = [label for label, test in (("name", name != current["name"]), ("URL", url != current["base_url"]),
                                         ("token", credential != current["credential"]), ("enabled", enabled != bool(current["enabled"]))) if test]
    if changed:
        activity.record("service.updated", f"Changed {', '.join(changed)} of {name}.", current["id"])
    if enabled and (url != current["base_url"] or credential != current["credential"] or not current["enabled"]):
        probe(current["id"])
    return get(current["id"])


def blocking_links(service_id: str) -> int:
    """Links that must be undone before the service is removed. Peer lists are cleaned up by themselves."""
    with db.connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM links WHERE (provider_id = ? OR consumer_id = ?) AND status != 'removed' AND kind != 'peers'",
                            (service_id, service_id)).fetchone()[0]


def delete(service_id: str) -> None:
    current = _row(service_id)
    linked = blocking_links(current["id"])
    with db.connection() as conn:
        if linked:
            raise BadRequest(f"{current['name']} still has {linked} link(s). Remove them first, so the tokens and settings they made are cleaned up.")
        conn.execute("DELETE FROM services WHERE id = ?", (current["id"],))
        conn.execute("DELETE FROM links WHERE provider_id = ? OR consumer_id = ?", (current["id"], current["id"]))
    activity.record("service.removed", f"Removed {current['name']}.", current["id"])


# --- probing -----------------------------------------------------------------------------------

def _openapi_paths(client: ServiceClient) -> tuple[str, dict[str, list[str]]]:
    try:
        schema = client.get("/openapi.json", auth=False)
    except ServiceError:
        return "", {}
    paths = {path: sorted(k for k in item if k in ("get", "post", "put", "patch", "delete")) for path, item in (schema.get("paths") or {}).items()}
    return str((schema.get("info") or {}).get("title") or ""), paths


def _access(client: ServiceClient, auth_on: bool) -> dict:
    """What the stored token lets the hub do on the service."""
    if not auth_on:
        return {"auth": False, "valid": True, "admin": True, "detail": "Sign-in is turned off on this service."}
    if not client.token:
        return {"auth": True, "valid": False, "admin": False, "detail": "No token: only public information can be read."}
    tokens = client.status("/api/auth/tokens", auth=True)
    if tokens in (401, 403):
        return {"auth": True, "valid": False, "admin": False, "detail": "The token was refused. It may be expired, revoked, or not for the API."}
    if tokens != 200:
        return {"auth": True, "valid": False, "admin": False, "detail": f"Checking the token answered {tokens or 'no response'}."}
    admin = client.status("/api/auth/users", auth=True) == 200
    return {"auth": True, "valid": True, "admin": admin,
            "detail": "Admin token: the hub can read and configure this service." if admin else "Token works, but is not an admin's, so the hub cannot change settings."}


def _resources(client: ServiceClient, profile: dict) -> dict:
    found = {}
    for spec in profile.get("resources") or []:
        method, path = catalog.route(spec["list"])
        if method != "GET":
            continue
        try:
            body = client.get(path)
        except ServiceError:
            continue
        items = body.get(spec.get("key") or "", body) if isinstance(body, dict) else body
        if isinstance(items, list):
            found[spec.get("key") or spec["kind"]] = [
                {"id": item.get("id"), "name": item.get("name"), "description": str(item.get("description") or "")[:300],
                 "visibility": item.get("visibility", "")}
                for item in items[:200] if isinstance(item, dict)
            ]
    return found


def _models(client: ServiceClient, profile: dict) -> dict:
    spec = catalog.consumer_spec(profile, "llm.models")
    if not spec:
        return {}
    try:
        cfg = client.get(catalog.route(spec["configure"]["read"])[1])
    except ServiceError:
        return {}
    return {role: {"provider": (cfg.get(role) or {}).get("provider", ""), "model": (cfg.get(role) or {}).get("model", "")}
            for role in spec.get("roles") or ["llm"] if isinstance(cfg.get(role), dict)}


def inspect(base_url: str, token: str = "", name: str = "") -> dict:
    """Everything the hub can learn about a service at `base_url`. Never raises for a service that is down."""
    client = ServiceClient(base_url, token, name)
    started = time.monotonic()
    snap: dict = {"probed_at": db.now_ms(), "errors": []}
    try:
        snap["health"] = client.get("/api/health", auth=False)
    except ServiceError as exc:
        snap["health"] = None
        snap["errors"].append(str(exc))
    manifest = None
    try:
        body = client.get(catalog.MANIFEST_PATH, auth=False)
        if isinstance(body, dict) and str(body.get("spec", "")).startswith("flow-service/"):
            manifest = body
    except ServiceError:
        pass
    snap["manifest"] = manifest
    title, paths = _openapi_paths(client)
    snap["openapi"] = {"title": title, "path_count": len(paths)}
    try:
        session = client.get("/api/auth/session", auth=False)
        auth_on = bool(session.get("auth", True)) if isinstance(session, dict) else True
    except ServiceError:
        auth_on = True
    snap["oauth"] = client.status("/.well-known/oauth-authorization-server") == 200
    snap["access"] = _access(client, auth_on)

    mcp_info = None
    mcp_path = ((manifest or {}).get("mcp") or {}).get("path") or "/mcp"
    if snap["access"]["valid"] or not auth_on:
        try:
            mcp_info = describe_mcp(base_url.rstrip("/") + mcp_path, token if auth_on else "")
        except ServiceError as exc:
            snap["errors"].append(str(exc))
    snap["mcp"] = mcp_info or {}

    kind = catalog.kind_of(manifest, (mcp_info or {}).get("server_name", ""), title)
    if manifest:
        profile = catalog.from_manifest(manifest)
    else:
        profile = catalog.builtin(kind) or catalog.infer((mcp_info or {}).get("tools") or [], paths, name or title)
    if not profile.get("name"):
        profile["name"] = (mcp_info or {}).get("server_name") or title or name
    snap["profile"] = profile
    snap["kind"] = kind
    if snap["access"]["valid"]:
        snap["resources"] = _resources(client, profile)
        snap["models"] = _models(client, profile)
    else:
        snap["resources"], snap["models"] = {}, {}
    snap["latency_ms"] = int((time.monotonic() - started) * 1000)
    if snap["health"] is None:
        snap["status"] = "down"
    elif snap["errors"] or (auth_on and token and not snap["access"]["valid"]):
        snap["status"] = "degraded"
    else:
        snap["status"] = "up"
    return snap


_KEPT_WHILE_DOWN = ("profile", "kind", "mcp", "resources", "models", "access", "manifest")


def probe(service_id: str) -> dict:
    current = _row(service_id)
    snap = inspect(current["base_url"], current["credential"], current["name"])
    previous = _snapshot(current)
    if snap["status"] == "down" and previous.get("profile"):
        # A service that is briefly down still offers what it did, so links and advice keep their meaning.
        snap.update({key: previous[key] for key in _KEPT_WHILE_DOWN if key in previous})
    name = current["name"]
    if snap["profile"].get("name") and name == urlsplit(current["base_url"]).hostname:
        name = snap["profile"]["name"]
    error = "; ".join(snap["errors"])[:1000]
    with db.connection() as conn:
        conn.execute("UPDATE services SET name = ?, kind = ?, status = ?, last_error = ?, snapshot = ?, probed_at = ? WHERE id = ?",
                     (name, snap["kind"], snap["status"], error, db.dumps(snap), snap["probed_at"], current["id"]))
    if snap["status"] != current["status"]:
        activity.record("service.status", f"{name} is {snap['status']}" + (f": {error}" if error else "."), current["id"], snap["status"] == "up")
    return get(current["id"])


def probe_all() -> list[dict]:
    return [probe(item["id"]) for item in rows(enabled_only=True)]


def snapshot(service_id: str) -> dict:
    return _snapshot(_row(service_id))
