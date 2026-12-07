# The Flow service manifest (`flow-service/1`)

A Flow service publishes `GET /.well-known/flow-service.json`. It is public and holds no secrets. It tells a hub, or any client, what the service offers, what it needs, and which of its own routes configure it, so services can be connected without code written for each pair.

IntelligentFlow reads it when it probes a service. A service without one is matched to a built-in profile (DocFlow, ChartFlow, AgentFlow) by its MCP server name, or its capabilities are inferred from its tool names and OpenAPI routes.

## Example (DocFlow)

```json
{
  "spec": "flow-service/1",
  "name": "DocFlow",
  "kind": "docflow",
  "version": "0.1",
  "description": "Chat with grounded knowledge bases built from documents, web pages and Google Drive.",
  "mcp": {"path": "/mcp", "transport": "streamable-http", "auth": ["bearer", "oauth"]},
  "provides": [
    {"capability": "knowledge.search", "via": "mcp", "tools": ["list_knowledge_bases", "search_knowledge_base"]},
    {"capability": "knowledge.answer", "via": "mcp", "tools": ["list_knowledge_bases", "ask_knowledge_base"]},
    {"capability": "feedback.rate", "via": "mcp", "tools": ["rate_answer"]}
  ],
  "consumes": [
    {"capability": "llm.models", "roles": ["llm", "embedding", "rerank", "judge"],
     "configure": {"read": "GET /api/models", "write": "PUT /api/models", "test": "POST /api/models/test"}},
    {"capability": "registry.peers", "configure": {"read": "GET /api/peers", "write": "PUT /api/peers"}}
  ],
  "tokens": {"create": "POST /api/auth/tokens", "list": "GET /api/auth/tokens", "revoke": "DELETE /api/auth/tokens/{id}",
             "audiences": ["api", "mcp"]},
  "resources": [{"kind": "knowledge_base", "label": "Knowledge bases", "list": "GET /api/knowledge-bases", "key": "knowledge_bases"}],
  "constraints": {},
  "ui": {"home": "/", "models": "/#/models", "peers": "/#/agents", "mcp": "/#/agents", "access": "/#/access",
         "resources": {"knowledge_base": "/#/kb/{id}"}},
  "auth": true
}
```

AgentFlow also declares that it takes MCP servers and hosts flows:

```json
{
  "consumes": [
    {"capability": "mcp.tools", "configure": {
      "list": "GET /api/mcp-servers", "create": "POST /api/mcp-servers", "update": "PATCH /api/mcp-servers/{id}",
      "delete": "DELETE /api/mcp-servers/{id}", "test": "POST /api/mcp-servers/{id}/test"}},
    {"capability": "llm.models", "roles": ["llm", "judge"], "configure": {"read": "GET /api/models", "write": "PUT /api/models", "test": "POST /api/models/test"}}
  ],
  "flows": {"create": "POST /api/flows", "get": "GET /api/flows/{id}", "delete": "DELETE /api/flows/{id}", "tool_ref": "mcp:{server_id}"},
  "constraints": {"private_mcp_urls": false}
}
```

## Fields

| Field | Meaning |
| --- | --- |
| `spec` | `flow-service/1`. A hub ignores documents whose spec it does not know. |
| `kind`, `name`, `description`, `version` | What the service is. `kind` is a stable lowercase id, such as `docflow`. |
| `mcp` | Where the MCP endpoint is (`path`, relative to the service's base URL), its transport and the auth it accepts. |
| `provides` | Capabilities the service offers, each with the MCP tools that deliver it. |
| `consumes` | Capabilities the service can use, each with the routes that configure it. |
| `tokens` | Routes to create, list and revoke personal tokens, and the audiences a token can have. |
| `resources` | Things a person or agent may look for, such as knowledge bases or data sources: a `list` route and the response `key` holding the items (each with `id`, `name`, optional `description`). |
| `flows` | For services that host agent flows: create, read and delete routes, and how a flow refers to an MCP server's tools. |
| `constraints` | Limits a hub should know before configuring the service. `private_mcp_urls: false` means the service refuses MCP servers on private or loopback addresses, so the hub warns before linking one. Leave it out when any address is accepted. |
| `ui` | Pages of the service's own UI, as paths on its URL, so a hub can link straight to them: `home`, `models`, `peers`, `mcp`, `mcp_servers`, `access`, `flow` (with `{id}`), and `resources` keyed by resource kind (with `{id}`). Anything that is not a path starting with `/` is ignored. |
| `auth` | Whether sign-in is on. When it is off, the hub needs no token. |

Routes are written `"METHOD /path"`; `{id}` is filled in by the caller. Unknown fields are ignored, so services can add their own.

## Capabilities

| Capability | Meaning |
| --- | --- |
| `knowledge.search` | Finds the passages in a knowledge base closest to a question. |
| `knowledge.answer` | Answers a question from a knowledge base, citing the passages used. |
| `data.explore` | Lists data sources, tables and columns, and samples values. |
| `data.query` | Runs read-only SQL against a warehouse. |
| `chart.render` | Turns a question or a query into a chart image and spec. |
| `agent.run` | Runs a multi-agent flow on a request and returns its answer. |
| `feedback.rate` | Records thumbs up or down on an answer. |
| `mcp.tools` (needs) | Can register other services' MCP endpoints so its agents can call their tools. |
| `llm.models` (needs) | Uses an LLM, set through its Models settings. |
| `registry.peers` (needs) | Keeps a list of the other Flow services, shared by a registry, so its users and agents know what else exists. |

## Peers

A service that declares `registry.peers` accepts the list of the other services from a registry:

```http
PUT /api/peers
Authorization: Bearer <admin API token>

{"registry": {"name": "IntelligentFlow", "url": "https://intelligentflow.example.com"},
 "peers": [{"name": "ChartFlow", "kind": "chartflow", "url": "https://chartflow.example.com",
            "mcp_url": "https://chartflow.example.com/mcp", "description": "…", "provides": ["chart.render"], "status": "up"}]}
```

`GET /api/peers` returns it to anyone signed in, and the MCP tool `list_peers` to agents. It never holds tokens: to call a peer, a user or agent still needs that peer's own sign-in or token. The list is only information; the service works the same with an empty one.

## Announcing to a hub

A service can register itself with a hub when it starts:

```http
POST <hub>/api/announce
X-Announce-Key: <shared key>
Content-Type: application/json

{"url": "https://docflow.example.com", "name": "DocFlow"}
```

The hub refuses announcements unless `INTELLIGENTFLOW_ANNOUNCE_KEY` is set, checks the key, and registers the URL only if it answers like a Flow service. No token is sent; an admin adds one in the hub. DocFlow, ChartFlow and AgentFlow announce themselves when `<APP>_HUB_URL`, `<APP>_HUB_KEY` and `<APP>_PUBLIC_URL` are all set.

## The hub's own documents

- `/.well-known/flow-service.json`: the hub's manifest (`kind: intelligentflow`, provides `catalog.search` and `catalog.manage`).
- `/.well-known/flow-directory.json`: every registered service with its kind, status, capabilities and MCP URL.
