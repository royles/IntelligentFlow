"""MCP tools for managing the Flow services: find what exists, see what should be connected, connect it.

The tools call the same functions as the REST API and run as the signed-in user.
Changing anything (apply_recommendation, remove_link) needs the admin role.
The endpoint is Streamable HTTP at /mcp on the same port as the UI.
"""

import os

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from backend import activity, links, planner, search, security, services
from backend.errors import BadRequest, Forbidden, NotFound
from backend.settings import mcp_allowed_hosts

mcp = MCPServer(
    "IntelligentFlow",
    instructions=(
        "IntelligentFlow knows every Flow service in this workspace (DocFlow knowledge bases, ChartFlow charts, AgentFlow agent "
        "flows and others), what each can do, and how they are connected. Use search_catalog to find which service, tool or "
        "resource can help with a task, then call that service's MCP endpoint (mcp_url) directly. list_recommendations shows "
        "connections that would help; an admin can apply one with apply_recommendation."
    ),
)


def transport_security() -> TransportSecuritySettings:
    """Allow loopback, plus any hosts named in INTELLIGENTFLOW_MCP_ALLOWED_HOSTS.

    On Cloudera AI the public application hostname is assigned at deploy time
    and the process only binds to loopback, so host checking is turned off there
    unless allowed hosts are set. CDSW_MASTER_IP stays allowed.
    """
    extra = mcp_allowed_hosts()
    if os.environ.get("CDSW_APP_PORT", "").strip() and not extra:
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)
    hosts = ["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*", "[::1]", "[::1]:*"]
    origins = ["http://127.0.0.1", "http://127.0.0.1:*", "http://localhost", "http://localhost:*", "http://[::1]", "http://[::1]:*"]
    for item in extra:
        hosts.append(item)
        if ":" not in item:
            hosts.append(f"{item}:*")
        origins.extend([f"http://{item}", f"https://{item}", f"http://{item}:*", f"https://{item}:*"])
    master = os.environ.get("CDSW_MASTER_IP", "").strip()
    if master:
        hosts.extend([master, f"{master}:*"])
        origins.extend([f"http://{master}", f"http://{master}:*", f"https://{master}", f"https://{master}:*"])
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


def _guard(func):
    try:
        return func()
    except (BadRequest, Forbidden, NotFound) as exc:
        raise ValueError(str(exc)) from exc


def _admin() -> None:
    if not security.is_admin():
        raise ValueError("Only an admin can change connections between services.")


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def search_catalog(query: str, types: str = "", limit: int = 20) -> dict:
    """Find services, capabilities, MCP tools and resources (knowledge bases, data sources, flows) that match a task.

    query: plain words, such as "sales chart" or "HR policy". types: optional comma-separated filter of
    service, capability, tool, resource. Each result says which service has it and its mcp_url.
    """
    return search.search(query, types, limit)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def list_services() -> dict:
    """Every registered Flow service with its status, what it offers and needs, and its MCP URL."""
    keys = ("id", "name", "kind", "status", "base_url", "mcp_url", "description", "provides", "consumes", "tool_count", "resource_counts")
    return {"services": [{key: svc[key] for key in keys} for svc in services.list_services()]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def describe_service(service: str) -> dict:
    """One service in full: capabilities with their tools, every MCP tool, its resources and its links. service is an id or name."""
    svc = _guard(lambda: services.get(service))
    snap = svc.pop("snapshot")
    related = [link for link in links.list_links() if svc["id"] in (link["provider_id"], link["consumer_id"])]
    return {**svc, "instructions": (snap.get("mcp") or {}).get("instructions", ""), "capabilities": (snap.get("profile") or {}).get("provides", []),
            "tools": (snap.get("mcp") or {}).get("tools", []), "resources": snap.get("resources", {}),
            "links": [{k: link[k] for k in ("id", "kind", "provider", "consumer", "status", "detail")} for link in related]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def list_recommendations() -> dict:
    """Connections between services that would help, best first, each with its reason, the steps it would take and any blockers."""
    result = planner.recommendations()
    keys = ("key", "kind", "title", "reason", "score", "ready", "blockers", "warnings", "steps")
    return {"recommendations": [{k: rec[k] for k in keys} for rec in result["recommendations"]],
            "advice": [{k: item[k] for k in ("title", "reason", "severity")} for item in result["advice"]]}


@mcp.tool(annotations=ToolAnnotations(open_world_hint=True, destructive_hint=False))
def apply_recommendation(key: str) -> dict:
    """Carry out a recommendation by its key: mint tokens, register MCP servers, set models or create flows. Admin only."""
    _admin()
    rec = _guard(lambda: planner.find(key))
    link = _guard(lambda: links.apply(rec["kind"], rec["provider_id"], rec["consumer_id"]))
    return {k: link[k] for k in ("id", "kind", "provider", "consumer", "status", "detail")}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def list_links(check: bool = False) -> dict:
    """The connections the hub made and their health. check=true tests each one now."""
    items = links.check_all() if check else links.list_links()
    return {"links": [{k: link[k] for k in ("id", "kind", "provider", "consumer", "status", "detail")} for link in items]}


@mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
def remove_link(link_id: str) -> dict:
    """Undo a connection: remove the MCP server entry, revoke its token, restore models or delete the flow. Admin only."""
    _admin()
    link = _guard(lambda: links.remove(link_id))
    return {"id": link["id"], "status": link["status"], "detail": link["detail"]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def recent_activity(limit: int = 20) -> dict:
    """The latest changes and status changes across all services, newest first."""
    return {"events": [{k: e[k] for k in ("at", "actor", "kind", "summary", "ok")} for e in activity.recent(limit)]}
