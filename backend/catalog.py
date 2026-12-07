"""What a Flow service offers and needs, in one shape the planner can reason about.

A service describes itself with a manifest at `/.well-known/flow-service.json`
(spec `flow-service/1`). Older releases of DocFlow, ChartFlow and AgentFlow have no
manifest, so the same information is kept here as built-in profiles, matched by the
MCP server name or the OpenAPI title. Anything else is inferred from its MCP tools
and REST paths.

A profile:

    {
      "kind": "docflow",
      "name": "DocFlow",
      "description": "...",
      "mcp": {"path": "/mcp", "transport": "streamable-http", "auth": ["bearer", "oauth"]},
      "provides": [{"capability": "knowledge.answer", "via": "mcp", "tools": ["ask_knowledge_base"]}],
      "consumes": [{"capability": "mcp.tools", "configure": {"list": "GET /api/mcp-servers", ...}}],
      "tokens": {"create": "POST /api/auth/tokens", "list": "GET /api/auth/tokens", "revoke": "DELETE /api/auth/tokens/{id}"},
      "resources": [{"kind": "knowledge_base", "label": "Knowledge bases", "list": "GET /api/knowledge-bases", "key": "knowledge_bases"}],
      "constraints": {"private_mcp_urls": true}
    }
"""

import re
from urllib.parse import quote

SPEC = "flow-service/1"
MANIFEST_PATH = "/.well-known/flow-service.json"

CAPABILITIES = {
    "knowledge.search": {"label": "Search documents", "group": "Knowledge",
                         "help": "Finds the passages in a knowledge base closest to a question."},
    "knowledge.answer": {"label": "Grounded answers", "group": "Knowledge",
                         "help": "Answers a question from a knowledge base, citing the passages used."},
    "data.explore": {"label": "Explore data", "group": "Data",
                     "help": "Lists data sources, tables and columns, and samples values."},
    "data.query": {"label": "Query data", "group": "Data", "help": "Runs read-only SQL against a warehouse."},
    "chart.render": {"label": "Draw charts", "group": "Data", "help": "Turns a question or a query into a chart image and spec."},
    "agent.run": {"label": "Run agent flows", "group": "Agents", "help": "Runs a multi-agent flow on a request and returns its answer."},
    "feedback.rate": {"label": "Record feedback", "group": "Quality", "help": "Records thumbs up or down on an answer."},
    "mcp.tools": {"label": "Uses MCP tools", "group": "Needs",
                  "help": "Can register other services' MCP endpoints so its agents can call their tools."},
    "llm.models": {"label": "Needs a model", "group": "Needs", "help": "Uses an LLM, set through its Models settings."},
    "registry.peers": {"label": "Knows its peers", "group": "Needs",
                       "help": "Keeps a list of the other Flow services from a registry, so its users and agents know what else exists."},
}

PROVIDES = [key for key, value in CAPABILITIES.items() if value["group"] != "Needs"]

# How useful a provided capability is to an agent that can call MCP tools, 0 to 1.
AGENT_VALUE = {
    "knowledge.answer": 1.0, "chart.render": 0.95, "data.query": 0.85, "knowledge.search": 0.8,
    "data.explore": 0.7, "agent.run": 0.6, "feedback.rate": 0.2,
}

_TOKENS = {"create": "POST /api/auth/tokens", "list": "GET /api/auth/tokens", "revoke": "DELETE /api/auth/tokens/{id}",
           "audiences": ["api", "mcp"]}
_MCP = {"path": "/mcp", "transport": "streamable-http", "auth": ["bearer", "oauth"]}


def _models(*roles: str) -> dict:
    return {"capability": "llm.models", "roles": list(roles), "configure": {"read": "GET /api/models", "write": "PUT /api/models",
                                                                         "test": "POST /api/models/test"}}


PROFILES = {
    "docflow": {
        "kind": "docflow", "name": "DocFlow",
        "description": "Chat with grounded knowledge bases built from documents, web pages and Google Drive.",
        "mcp": _MCP,
        "provides": [
            {"capability": "knowledge.search", "via": "mcp", "tools": ["list_knowledge_bases", "search_knowledge_base"]},
            {"capability": "knowledge.answer", "via": "mcp", "tools": ["list_knowledge_bases", "ask_knowledge_base"]},
            {"capability": "feedback.rate", "via": "mcp", "tools": ["rate_answer"]},
        ],
        "consumes": [_models("llm", "embedding", "rerank", "judge")],
        "tokens": _TOKENS,
        "resources": [{"kind": "knowledge_base", "label": "Knowledge bases", "list": "GET /api/knowledge-bases", "key": "knowledge_bases"}],
        "constraints": {},
        "ui": {"home": "/", "models": "/#/models", "peers": "/#/agents", "mcp": "/#/agents", "access": "/#/access",
               "resources": {"knowledge_base": "/#/kb/{id}"}},
    },
    "chartflow": {
        "kind": "chartflow", "name": "ChartFlow",
        "description": "Draws charts from warehouse connections (Trino, Impala) and uploaded data.",
        "mcp": _MCP,
        "provides": [
            {"capability": "data.explore", "via": "mcp", "tools": ["list_data_sources", "describe_data_source", "find_data", "explore_table"]},
            {"capability": "data.query", "via": "mcp", "tools": ["run_query"]},
            {"capability": "chart.render", "via": "mcp", "tools": ["render_chart", "ask_for_chart"]},
            {"capability": "feedback.rate", "via": "mcp", "tools": ["rate_chart", "review_chart"]},
        ],
        "consumes": [_models("llm", "judge")],
        "tokens": _TOKENS,
        "resources": [{"kind": "data_source", "label": "Data sources", "list": "GET /api/data-sources", "key": "data_sources"}],
        "constraints": {},
        "ui": {"home": "/", "models": "/#/models", "peers": "/#/agents", "mcp": "/#/agents", "access": "/#/access",
               "resources": {"data_source": "/#/ds/{id}"}},
    },
    "agentflow": {
        "kind": "agentflow", "name": "AgentFlow",
        "description": "Designs teams of agents as flows; runs them from chat, REST, MCP or a schedule.",
        "mcp": _MCP,
        "provides": [
            {"capability": "agent.run", "via": "mcp", "tools": ["list_flows", "describe_flow", "run_flow", "get_run"]},
            {"capability": "feedback.rate", "via": "mcp", "tools": ["rate_run"]},
        ],
        "consumes": [
            {"capability": "mcp.tools", "configure": {
                "list": "GET /api/mcp-servers", "create": "POST /api/mcp-servers", "update": "PATCH /api/mcp-servers/{id}",
                "delete": "DELETE /api/mcp-servers/{id}", "test": "POST /api/mcp-servers/{id}/test",
            }},
            _models("llm", "judge"),
        ],
        "tokens": _TOKENS,
        "resources": [{"kind": "flow", "label": "Flows", "list": "GET /api/flows", "key": "flows"}],
        "flows": {"create": "POST /api/flows", "get": "GET /api/flows/{id}", "delete": "DELETE /api/flows/{id}", "tool_ref": "mcp:{server_id}"},
        "ui": {"home": "/", "models": "/#/models", "peers": "/#/connect", "mcp": "/#/connect", "access": "/#/access",
               "mcp_servers": "/#/tools", "flow": "/#/flow/{id}", "resources": {"flow": "/#/flow/{id}"}},
    },
}

# Words in a tool's name or description that suggest a capability, for services with no manifest or profile.
_HINTS = [
    ("knowledge.answer", re.compile(r"\b(ask|answer)\w*\b.*\b(knowledge|document|docs?|kb)\b|grounded", re.I)),
    ("knowledge.search", re.compile(r"\b(search|retriev|passage|semantic|vector)\w*", re.I)),
    ("chart.render", re.compile(r"\b(chart|plot|graph|visuali[sz]|vega)\w*", re.I)),
    ("data.query", re.compile(r"\b(sql|query|select)\b", re.I)),
    ("data.explore", re.compile(r"\b(table|schema|column|data[_ ]?source|warehouse)s?\b", re.I)),
    ("agent.run", re.compile(r"\b(flow|agent|workflow)s?\b.*\b(run|execute|start)\b|\brun_\w*flow", re.I)),
    ("feedback.rate", re.compile(r"\b(rate|rating|feedback|thumbs)\b", re.I)),
]


def kind_of(manifest: dict | None, server_name: str, title: str) -> str:
    if manifest and manifest.get("kind"):
        return str(manifest["kind"]).lower()
    for text in (server_name, title):
        key = str(text or "").strip().lower().replace(" ", "")
        if key in PROFILES:
            return key
    return "unknown"


def _clean_list(items) -> list[dict]:
    return [item for item in items or [] if isinstance(item, dict) and item.get("capability")]


def from_manifest(manifest: dict) -> dict:
    """A profile from a service's own manifest. Unknown fields are ignored."""
    base = PROFILES.get(str(manifest.get("kind") or "").lower(), {})
    return {
        "kind": str(manifest.get("kind") or base.get("kind") or "unknown").lower(),
        "name": str(manifest.get("name") or base.get("name") or ""),
        "description": str(manifest.get("description") or base.get("description") or ""),
        "version": str(manifest.get("version") or ""),
        "mcp": manifest.get("mcp") if isinstance(manifest.get("mcp"), dict) else base.get("mcp", _MCP),
        "provides": _clean_list(manifest.get("provides")),
        "consumes": _clean_list(manifest.get("consumes")),
        "tokens": manifest.get("tokens") if isinstance(manifest.get("tokens"), dict) else base.get("tokens"),
        "resources": [r for r in manifest.get("resources") or [] if isinstance(r, dict) and r.get("list")],
        "flows": manifest.get("flows") if isinstance(manifest.get("flows"), dict) else base.get("flows"),
        "constraints": manifest.get("constraints") if isinstance(manifest.get("constraints"), dict) else {},
        "ui": _clean_ui(manifest.get("ui"), base.get("ui") or {}),
        "source": "manifest",
    }


def _local_path(value) -> bool:
    return isinstance(value, str) and value.startswith("/") and not value.startswith("//") and len(value) <= 300


def _clean_ui(ui, base: dict) -> dict:
    """Paths on the service's own URL; anything else (another host, a script URL) is dropped."""
    ui = ui if isinstance(ui, dict) else {}
    pages = lambda found: {key: value for key, value in found.items() if key != "resources" and _local_path(value)}
    kinds = lambda found: {key: value for key, value in (found if isinstance(found, dict) else {}).items() if _local_path(value)}
    return {**pages(base), **pages(ui), "resources": {**kinds(base.get("resources")), **kinds(ui.get("resources"))}}


def ui_link(base_url: str, profile: dict, key: str, **values) -> str:
    """The address of one of a service's pages, such as `models` or `flow` with `id`; "" when it has none."""
    ui = (profile or {}).get("ui") or {}
    path = ui.get(key) if key != "resources" else None
    if key.startswith("resource:"):
        path = (ui.get("resources") or {}).get(key[9:])
    if not _local_path(path):
        return base_url.rstrip("/") + "/" if key == "home" else ""
    for name, value in values.items():
        path = path.replace("{" + name + "}", quote(str(value), safe=""))
    if "{" in path:
        return ""
    return base_url.rstrip("/") + path


def infer(tools: list[dict], paths: dict[str, list[str]], name: str) -> dict:
    """A best-effort profile for a service with no manifest and no built-in profile."""
    provides: dict[str, list[str]] = {}
    for tool in tools:
        text = f"{tool['name'].replace('_', ' ')} {tool.get('description', '')}"
        for capability, pattern in _HINTS:
            if pattern.search(text):
                provides.setdefault(capability, []).append(tool["name"])
    consumes = []
    if "post" in paths.get("/api/mcp-servers", []):
        consumes.append(PROFILES["agentflow"]["consumes"][0])
    if "put" in paths.get("/api/models", []):
        consumes.append(_models("llm"))
    return {
        "kind": "unknown", "name": name, "description": "", "version": "", "mcp": _MCP if tools else None,
        "provides": [{"capability": key, "via": "mcp", "tools": value} for key, value in provides.items()],
        "consumes": consumes, "tokens": _TOKENS if "/api/auth/tokens" in paths else None, "resources": [], "flows": None,
        "constraints": {}, "source": "inferred",
    }


def builtin(kind: str) -> dict | None:
    profile = PROFILES.get(kind)
    return {**profile, "version": "", "source": "built-in"} if profile else None


def _in_order(capabilities: set[str]) -> list[str]:
    order = list(CAPABILITIES)
    return sorted(capabilities, key=lambda cap: (order.index(cap) if cap in order else len(order), cap))


def provided(profile: dict) -> list[str]:
    return _in_order({item["capability"] for item in profile.get("provides") or []})


def consumed(profile: dict) -> list[str]:
    return _in_order({item["capability"] for item in profile.get("consumes") or []})


def consumer_spec(profile: dict, capability: str) -> dict | None:
    return next((item for item in profile.get("consumes") or [] if item["capability"] == capability), None)


def route(spec: str, **values) -> tuple[str, str]:
    """`"PATCH /api/mcp-servers/{id}"` with values filled in, as (method, path)."""
    method, _, path = spec.partition(" ")
    for key, value in values.items():
        path = path.replace("{" + key + "}", quote(str(value), safe=""))
    return method.upper(), path


def describe_capabilities() -> list[dict]:
    return [{"id": key, **value} for key, value in CAPABILITIES.items()]
