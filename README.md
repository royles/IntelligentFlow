# WeaveFlow

One place to find, connect and manage your Flow services: [DocFlow](https://github.com/royles/docflow) (grounded knowledge bases), [ChartFlow](https://github.com/royles/chartflow) (charts from database connections), [AgentFlow](https://github.com/royles/agentflow) (agentic workflows) and any other app that publishes a Flow manifest.

Each Flow app is useful alone, but together they are hard to discover and tedious to wire up. AgentFlow should use DocFlow and ChartFlow as MCP servers, but someone has to know that, mint tokens, register the servers, test them and notice when a token expires. WeaveFlow does that:

- **Discovers** services: by URL, from a startup list, by scanning the Cloudera AI workspace, or when a service announces itself.
- **Understands** each one from its manifest (`/.well-known/flow-service.json`): what it offers (capabilities and the MCP tools behind them), what it needs (MCP tools, a model) and how to configure it. Apps without a manifest are recognised from built-in profiles or inferred from their tools.
- **Recommends** links that make sense, ranked, with the reason, the exact steps, warnings and blockers. Optionally the shared LLM rewrites the reasons in plain language.
- **Connects** services through their own REST APIs: it mints a token on the provider just for the link, registers the MCP server on the consumer, and proves it works with the consumer's own test. It can also push a shared model and create ready-made agent flows (blueprints) that combine the services.
- **Makes every app aware of the others**: each service that keeps a list of peers is told about every other registered service (name, URL, MCP URL and what it offers; never tokens), and the list is updated whenever the registry changes. Users and agents in any app can then see what else exists (`GET /api/peers`, MCP `list_peers`).
- **Keeps links healthy**: a background check notices revoked tokens, deleted servers or flows and changed models, rotates tokens before they expire and repairs what broke. Every change can be undone.
- **Makes everything findable**: one search across every service's capabilities, tools, knowledge bases, data sources and flows; a map of how they connect; a public directory and an MCP endpoint so agents can find the right tool themselves.

WeaveFlow is a registry and management tool (a control plane). DocFlow, ChartFlow and AgentFlow stay separate, self-contained applications: each runs, signs in and stores data on its own and works without the hub. The hub keeps the registry of services, makes each one aware of the others, and sets up and checks the connections between them through their public APIs. Services call each other directly; the hub never sits in the data path.

Like its siblings, it is one Python process that serves the React UI, the REST API (`/api`, docs at `/docs`) and a Streamable HTTP MCP endpoint (`/mcp`) on `127.0.0.1:$CDSW_APP_PORT`.

## Concepts

- **Service**: a registered Flow app. The hub stores its URL and, optionally, an admin API token for it (kept server side, never returned).
- **Capability**: something a service offers or needs, from a small shared vocabulary: `knowledge.search`, `knowledge.answer`, `data.explore`, `data.query`, `chart.render`, `agent.run`, `feedback.rate`; needs `mcp.tools`, `llm.models` and `registry.peers`.
- **Link**: a change the hub made so services work together. Kinds:
  - `mcp_tools`: a consumer (AgentFlow) uses a provider's MCP tools (DocFlow, ChartFlow).
  - `models`: a service with no LLM gets the hub's shared model.
  - `flow`: a blueprint agent flow created in AgentFlow, using tools from its `mcp_tools` links.
  - `peers`: a service is told about the other registered services. Applied automatically (`WEAVEFLOW_AUTO_PEERS`, on by default) because it shares no secrets and changes nothing a user does.
- **Recommendation**: a link that would help, worked out from what services offer and need. Applying one runs its steps in order; if one fails, the steps already done are undone.
- **Blueprint**: a ready-made flow, such as *Insight analyst* (grounded answers plus charts) or *Document assistant*.

Every link can be planned (a dry run), applied, checked, repaired and undone. Every change is in the activity log.

Every service, resource, link and activity entry has an **Open** / **Go there now** link to the page in the service itself where you can see the result: the MCP servers page in AgentFlow for a tools link, the flow for a blueprint, the models page for a shared model, the services list for a registry link. The pages come from the manifest's `ui` section, or the built-in profiles for older versions. DocFlow, ChartFlow and AgentFlow also list the other registered services on their own Agents (or Connect) page.

## How a link is made

For "AgentFlow uses DocFlow's tools":

1. Mint a token on DocFlow (`POST /api/auth/tokens`, audience `mcp`, named `WeaveFlow: AgentFlow uses DocFlow`, 90 days).
2. Register DocFlow's `/mcp` on AgentFlow (`POST /api/mcp-servers`) with that token as its `Authorization` header, or update the entry that already has this URL.
3. Ask AgentFlow to test it (`POST /api/mcp-servers/{id}/test`), which proves the real network path from AgentFlow to DocFlow.

Undo deletes the server entry (or just its header if the hub did not create it) and revokes the token. Repair mints a new token, updates the entry and revokes the old one.

## The Flow manifest

Each Flow app publishes `GET /.well-known/flow-service.json` (public, no secrets) saying what it offers, what it needs and which of its routes configure it. See [docs/flow-service-manifest.md](docs/flow-service-manifest.md). DocFlow, ChartFlow and AgentFlow publish one; for older versions the hub uses built-in profiles that match them.

## Setup

Requirements:

- Python 3.11 or newer. Install runs into the current interpreter; no virtualenv is created.
- Node.js 20.19+ or 22.12+ and npm, only if you change the UI. The built UI (`frontend/dist`) is committed.
- Optional: AWS credentials for Bedrock, or an OpenAI-compatible endpoint, for the shared model and plain-language explanations.

## Install

From the project folder:

```bash
python3 scripts/install.py
```

This installs `requirements.txt` into the current Python. On Cloudera AI, the **Install Dependencies** job does the same. `start.py` also installs it into the interpreter it runs in if a module is missing.

## Configure

```bash
cp .env.example .env
set -a; . ./.env; set +a
```

The settings that matter most:

| Variable | Purpose |
| --- | --- |
| `WEAVEFLOW_ADMIN_PASSWORD` | Password for the first admin. Blank prints a generated one to the log once. |
| `WEAVEFLOW_SERVICES` | Base URLs to register at startup, comma separated. |
| `WEAVEFLOW_CAI_API_KEY` | Cloudera AI API v2 key, so the hub can list the workspace's applications and find Flow services itself. |
| `WEAVEFLOW_ANNOUNCE_KEY` | Shared secret that lets services register themselves. Blank turns it off. |
| `WEAVEFLOW_PUBLIC_URL` | The hub's own URL, used for OAuth metadata and given to services with their peer list. |
| `WEAVEFLOW_RECONCILE_SECONDS` | Seconds between health and drift checks (default 300, 0 off). |
| `WEAVEFLOW_AUTO_CONNECT` | `on` applies ready MCP tool links without waiting for an admin. Default `off`. |
| `WEAVEFLOW_AUTO_PEERS` | Share the registry with every service that keeps a list of peers, on each check. Default `on`. |
| `WEAVEFLOW_AUTO_REPAIR` | Rotate expiring tokens, and repair MCP tool links broken in a way a new token or server entry fixes (revoked token, deleted entry, refused credentials). Links broken because one service cannot reach the other are only re-checked. A failed repair is not retried for 30 minutes. Default `on`. |
| `WEAVEFLOW_DATA_DIR` | Where the SQLite database and model settings are kept. Default `data/`. |

Do not commit `.env`; it is in `.gitignore`.

This app was called IntelligentFlow. Existing `INTELLIGENTFLOW_*` variables and an `intelligentflow.db` in the data directory are still read; `WEAVEFLOW_*` wins when both are set.

## Run

```bash
export CDSW_APP_PORT=8090
python3 start.py
```

The app listens only on `127.0.0.1:$CDSW_APP_PORT`: the UI at `/`, the REST API with docs at `/docs`, and MCP at `/mcp`. Check it with `curl -s 127.0.0.1:8090/api/health`.

Then sign in as `admin` and:

1. **Add services** (Overview or Services): paste a URL and press **Look it up** to see what the hub can learn without changing anything, add an admin API token made on that service's Access page (audiences `api` and `mcp`), and **Add**.
2. Open **Recommendations**. Press **What it does** to see the steps, then **Apply**, or **Apply ready connections** for all of them.
3. Use **Find** (or the search box in the sidebar) to find any capability, tool, knowledge base, data source or flow across all services, with the MCP URL to use it.
4. **Map** shows what is connected and what is suggested; **Links** lets you check, repair or undo each link.

### Developing the UI

```bash
cd frontend
npm install
CDSW_APP_PORT=5173 WEAVEFLOW_API_URL=http://127.0.0.1:8090 npm run dev
```

Rebuild the committed UI when you are done: `cd frontend && npm run build`.

## Run on Cloudera AI

1. Create a project from this repository. `.project-metadata.yaml` declares the environment variables, the **Install Dependencies** job and the application (`start.py`, subdomain `weaveflow`, 2 CPU, 4 GB).
2. Set at least `WEAVEFLOW_ADMIN_PASSWORD`. Leave `CDSW_APP_PORT` to the platform.
3. Let the hub find your Flow apps, in any of these ways:
   - set `WEAVEFLOW_CAI_API_KEY` to an API v2 key and press **Scan this project** (or **Scan all projects**). Application URLs are built as `https://<subdomain>.<CDSW_DOMAIN>`;
   - list their URLs in `WEAVEFLOW_SERVICES`;
   - set `WEAVEFLOW_ANNOUNCE_KEY`, and on each Flow app set `<APP>_HUB_URL` (the hub's URL), `<APP>_HUB_KEY` (the same key) and `<APP>_PUBLIC_URL` (its own URL). For example `DOCFLOW_HUB_URL`, `DOCFLOW_HUB_KEY`, `DOCFLOW_PUBLIC_URL`. Each app then registers itself when it starts.
4. Add an admin API token for each service on its page in the hub.

Things to know on Cloudera AI:

- **Applications call each other through the workspace's application URLs.** The hub, and AgentFlow calling DocFlow's MCP endpoint, make server-to-server requests that carry no Cloudera AI browser session. Turn on **Allow unauthenticated access** in each Flow application's settings so those requests reach the app; each app still requires its own sign-in or bearer token, and the hub only ever uses tokens.
- **AgentFlow must reach the other applications itself.** Checking an MCP tool link asks AgentFlow to connect to DocFlow's or ChartFlow's `/mcp` URL from where AgentFlow runs. A link that says *AgentFlow did not finish testing … within 60s* or *MCP server … did not answer* means that connection is not getting through: check that every application has **Allow unauthenticated access** on, that it is running the current version (its `/.well-known/flow-service.json` should answer), and that applications in this workspace can reach each other's URLs. The link's message says whether the hub itself reaches the provider at that address (if it does, the problem is on AgentFlow's side, often an `HTTPS_PROXY` without a matching `NO_PROXY`), and a current AgentFlow adds what it sees: the proxy it would use, what the host resolves to and whether a TCP connection opens. These links are re-checked on every pass and recover on their own; repairing them would not help.
- **Application URLs often resolve to private addresses** inside the workspace. That is expected: AgentFlow uses whatever MCP URL it is given. The hub only warns about private URLs for a service whose manifest sets `constraints.private_mcp_urls` to `false`.
- **MCP host checks**: on Cloudera AI the MCP endpoint accepts the platform-assigned hostname unless `WEAVEFLOW_MCP_ALLOWED_HOSTS` is set; loopback and `CDSW_MASTER_IP` stay allowed. The hub does not use `cdsw.workers`.
- Use a single application instance per data directory.

## Using it from agents and other apps

- `GET /.well-known/flow-directory.json` (public): every registered service, what it offers and its MCP URL.
- `GET /.well-known/flow-service.json`: the hub's own manifest.
- MCP at `/mcp` (bearer token or OAuth): `search_catalog`, `list_services`, `describe_service`, `list_recommendations`, `apply_recommendation` (admin), `list_links`, `remove_link` (admin), `recent_activity`. An agent can ask the hub which service and tool fits a task, then call that service's MCP endpoint directly.
- The **API & MCP** page has a ready-to-paste MCP client configuration listing the hub and every service.

REST, with a token from the **Access** page:

```bash
curl -H "Authorization: Bearer $TOKEN" "$URL/api/search?q=revenue+chart"
curl -H "Authorization: Bearer $TOKEN" "$URL/api/recommendations"
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"key": "<recommendation key>"}' "$URL/api/links/plan"
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"key": "<recommendation key>"}' "$URL/api/links"
```

## Security

- Sign-in with sessions and CSRF protection for the UI; bearer tokens scoped to the API or MCP; OAuth for MCP clients; optional trusted proxy header for SSO. Roles: `admin`, `ux`, `api`, `mcp`. Only admins can add services, apply or undo links, run checks or change models; everyone signed in can browse and search.
- Service tokens are stored server side and never returned by the API, the directory or the activity log. Each link gets its own token on the provider, with only the `mcp` audience, named after the link so it is easy to find and revoke there.
- Announcements need the shared key (compared in constant time) and only register a URL that answers like a Flow service; they never carry tokens.
- The public directory lists names, URLs and capabilities only. Set `WEAVEFLOW_PUBLIC_DIRECTORY=off` to require sign-in.

## Built with

WeaveFlow is built on these open-source projects. Each keeps its own licence.

| Project | Used for | Licence |
| --- | --- | --- |
| [FastAPI](https://github.com/fastapi/fastapi) | REST API and serving the UI | MIT |
| [Uvicorn](https://github.com/encode/uvicorn) | ASGI server | BSD-3-Clause |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | The `/mcp` endpoint (Streamable HTTP) | MIT |
| [boto3](https://github.com/boto/boto3) | AWS Bedrock models | Apache-2.0 |
| [OpenAI Python SDK](https://github.com/openai/openai-python) | OpenAI client API servers | Apache-2.0 |
| [HTTPX](https://github.com/encode/httpx) | Calls to Flow services and their APIs | BSD-3-Clause |
| [python-multipart](https://github.com/Kludex/python-multipart) | Form parsing for sign-in and MCP OAuth | Apache-2.0 |
| [@xyflow/react](https://github.com/xyflow/xyflow) | The service map | MIT |
| [React](https://github.com/facebook/react) | User interface | MIT |
| [Vite](https://github.com/vitejs/vite) | UI build | MIT |

The registry, recommendations, link management and health checks are WeaveFlow's own code. It is designed to run as a [Cloudera AI](https://docs.cloudera.com/machine-learning/cloud/index.html) application.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

The tests run the hub against small in-process fakes of DocFlow, ChartFlow and AgentFlow (REST and MCP), so no network or model is needed.
