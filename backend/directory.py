"""What the hub publishes about itself and the services it knows, for people and agents to discover.

- `/.well-known/flow-service.json`: the hub's own manifest, in the same format as the services'.
- `/.well-known/flow-directory.json`: every registered service, what it offers and where its
  MCP endpoint is. Public unless `INTELLIGENTFLOW_PUBLIC_DIRECTORY=off`, so an agent or a new
  app can find everything from one URL. It holds no secrets: names, URLs and capabilities only.
- `client_config`: a ready-to-paste MCP client configuration listing the hub and every service.
"""

from backend import catalog, services
from backend.settings import env_flag

HUB_MANIFEST = {
    "spec": catalog.SPEC,
    "name": "IntelligentFlow",
    "kind": "intelligentflow",
    "version": "0.1",
    "description": "Discovers Flow services, recommends and applies the links between them, and keeps those links healthy.",
    "mcp": {"path": "/mcp", "transport": "streamable-http", "auth": ["bearer", "oauth"]},
    "provides": [{"capability": "catalog.search", "via": "mcp", "tools": ["search_catalog", "list_services", "describe_service"]},
                 {"capability": "catalog.manage", "via": "mcp", "tools": ["list_recommendations", "apply_recommendation", "list_links"]}],
    "consumes": [],
    "directory": "/.well-known/flow-directory.json",
    "announce": {"path": "/api/announce", "header": "X-Announce-Key"},
    "tokens": {"create": "POST /api/auth/tokens", "list": "GET /api/auth/tokens", "revoke": "DELETE /api/auth/tokens/{id}",
               "audiences": ["api", "mcp"]},
}


def public_directory() -> bool:
    return env_flag("PUBLIC_DIRECTORY", True)


def directory(base_url: str) -> dict:
    entries = []
    for svc in services.list_services():
        if not svc["enabled"]:
            continue
        entries.append({
            "id": svc["id"], "name": svc["name"], "kind": svc["kind"], "description": svc["description"], "status": svc["status"],
            "url": svc["base_url"], "mcp_url": svc["mcp_url"], "manifest_url": svc["base_url"] + catalog.MANIFEST_PATH,
            "provides": svc["provides"], "consumes": svc["consumes"],
            "capabilities": [{"id": cap, "label": catalog.CAPABILITIES.get(cap, {}).get("label", cap)} for cap in svc["provides"]],
        })
    return {"spec": "flow-directory/1", "hub": {"name": "IntelligentFlow", "url": base_url, "mcp_url": f"{base_url}/mcp"},
            "capabilities": catalog.describe_capabilities(), "services": entries}


def client_config(base_url: str) -> dict:
    """An `mcpServers` block for Claude Desktop, Cursor and similar clients. OAuth signs each one in."""
    servers = {"intelligentflow": {"url": f"{base_url}/mcp"}}
    for svc in services.list_services():
        if svc["enabled"] and svc["mcp_url"]:
            key = "".join(ch for ch in svc["name"].lower() if ch.isalnum()) or svc["id"]
            while key in servers:
                key += "_"
            servers[key] = {"url": svc["mcp_url"]}
    return {"mcpServers": servers}
