"""FastAPI application: JSON API, React UI, the MCP endpoint and the discovery documents."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, HTMLResponse
from starlette.middleware.gzip import GZipMiddleware

from backend import (
    accesslog, activity, blueprints, catalog, directory, discovery, links, model_settings, model_test, planner, reconcile, search,
    security, services,
)
from backend.errors import BadRequest, Forbidden, NotFound
from backend.mcp_server import mcp, transport_security
from backend.security import oauth, routes as auth_routes
from backend.security.middleware import PUBLIC_API, SecurityMiddleware, base_url, headers_of
from backend.settings import ROOT

DIST = ROOT / "frontend" / "dist"
log = logging.getLogger("intelligentflow")

accesslog.install()
PUBLIC_API.add("/api/announce")

# The MCP route is registered on this app, not mounted under a sub-path.
# A Starlette Mount only matches /mcp/ (with a slash). MCP clients post to /mcp.
mcp_app = mcp.streamable_http_app(
    streamable_http_path="/mcp",
    json_response=True,
    stateless_http=True,
    transport_security=transport_security(),
    host="127.0.0.1",
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # A mounted Starlette app does not run its own lifespan. The session
    # manager has to be started here or every MCP request fails.
    _call_quietly(security.bootstrap)
    await run_in_threadpool(lambda: _call_quietly(discovery.register_seeds))
    reconcile.start()
    async with mcp.session_manager.run():
        yield
    reconcile.stop()


API_DESCRIPTION = """REST API for IntelligentFlow: discover Flow services, see what should be connected, connect them and keep them healthy.

**Signed in to IntelligentFlow in this browser?** Then everything on this page works with your own session, including writes.

**External clients use an API token.** Press **Authorize** and paste the token (without the word Bearer). Make one on the
app's **Access** page (choose the `api` audience), or `POST /api/auth/tokens`. From curl:

    curl -H "Authorization: Bearer $TOKEN" "$APP_URL/api/search?q=chart"

Anyone can read `/.well-known/flow-directory.json`: every registered service, what it offers and its MCP URL."""

app = FastAPI(
    title="IntelligentFlow",
    description=API_DESCRIPTION,
    lifespan=lifespan,
    redirect_slashes=False,
    docs_url=None,
    swagger_ui_parameters={"persistAuthorization": True},
)

_CSRF_FOR_DOCS = """
    window.__csrf = "";
    fetch("api/auth/session", {credentials: "same-origin"}).then((r) => r.json()).then((s) => { window.__csrf = s.csrf || ""; }).catch(() => {});
    const ui = SwaggerUIBundle({
        requestInterceptor: (req) => {
            if (window.__csrf && !/^(GET|HEAD|OPTIONS)$/i.test(req.method) && !req.headers["X-CSRF-Token"]) {
                req.headers["X-CSRF-Token"] = window.__csrf;
            }
            return req;
        },"""


@app.get("/docs", include_in_schema=False)
def docs() -> HTMLResponse:
    page = get_swagger_ui_html(openapi_url="openapi.json", title="IntelligentFlow API", swagger_ui_parameters=app.swagger_ui_parameters).body.decode()
    return HTMLResponse(page.replace("    const ui = SwaggerUIBundle({", _CSRF_FOR_DOCS, 1))


def _openapi() -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version="0.1.0", description=app.description, routes=app.routes)
    schema.setdefault("components", {})["securitySchemes"] = {
        "BearerToken": {"type": "http", "scheme": "bearer", "description": "An API token (audience `api`) from the Access page."}
    }
    for path, item in schema.get("paths", {}).items():
        if not path.startswith("/api/") or path in PUBLIC_API:
            continue
        for method, operation in item.items():
            if method in ("get", "post", "put", "patch", "delete"):
                operation["security"] = [{"BearerToken": []}]
    app.openapi_schema = schema
    return schema


app.openapi = _openapi
for route in mcp_app.routes:
    app.router.routes.insert(0, route)
app.add_middleware(SecurityMiddleware)


class CompressMiddleware:
    """Gzip the UI and API. MCP is left alone: its streams must reach clients as they are written."""

    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not scope["path"].startswith("/mcp"):
            return await self.gzip(scope, receive, send)
        return await self.app(scope, receive, send)


app.add_middleware(CompressMiddleware)
app.include_router(auth_routes.router)
app.include_router(oauth.router)


def _call_quietly(func) -> None:
    try:
        func()
    except Exception:
        log.exception("Startup task failed")


def _call(func):
    try:
        return func()
    except BadRequest as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Forbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


async def _threaded(func):
    """Calls to other services block, so they run on a worker thread to keep the server responsive."""
    return await run_in_threadpool(lambda: _call(func))


def _base(request: Request) -> str:
    return base_url(headers_of(request.scope), request.url.scheme)


# --- discovery documents -----------------------------------------------------------------------

@app.get("/.well-known/flow-service.json", include_in_schema=False)
def own_manifest() -> dict:
    return directory.HUB_MANIFEST


@app.get("/.well-known/flow-directory.json", include_in_schema=False)
def flow_directory(request: Request) -> dict:
    if not directory.public_directory() and security.enabled():
        raise HTTPException(status_code=404, detail="The directory is not public. Use GET /api/directory with a token.")
    return directory.directory(_base(request))


@app.get("/api/directory")
def api_directory(request: Request) -> dict:
    return directory.directory(_base(request))


# --- overview ----------------------------------------------------------------------------------

@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "mcp_path": "/mcp", "directory": "/.well-known/flow-directory.json"}


@app.get("/api/overview")
async def overview() -> dict:
    def build():
        items = services.list_services()
        recs = planner.recommendations()
        all_links = links.list_links()
        return {
            "services": {"total": len(items), "up": sum(1 for s in items if s["status"] == "up"),
                         "down": sum(1 for s in items if s["status"] == "down"),
                         "needs_token": sum(1 for s in items if not s["access"].get("admin") and s["access"].get("auth", True))},
            "links": {"total": len(all_links), "healthy": sum(1 for l in all_links if l["status"] in ("active", "expiring")),
                      "broken": sum(1 for l in all_links if l["status"] in ("broken", "drifted"))},
            "recommendations": len(recs["recommendations"]), "ready": sum(1 for r in recs["recommendations"] if r["ready"]),
            "advice": recs["advice"], "top": recs["recommendations"][:3],
            "reconcile": reconcile.status(), "discovery": {**discovery.cai_status(), "seeds": discovery.seed_urls(), "announce": bool(discovery.env("ANNOUNCE_KEY"))},
            "recent": _with_destinations(activity.recent(8)),
        }

    return await _threaded(build)


@app.get("/api/capabilities")
def capabilities() -> dict:
    found: dict[str, list[dict]] = {}
    for svc in services.list_services():
        for cap in svc["provides"] + svc["consumes"]:
            found.setdefault(cap, []).append({"id": svc["id"], "name": svc["name"], "status": svc["status"]})
    return {"capabilities": [{**item, "services": found.get(item["id"], [])} for item in catalog.describe_capabilities()]}


@app.get("/api/search")
def search_catalog(q: str = "", types: str = "", limit: int = 50) -> dict:
    return search.search(q, types, limit)


@app.get("/api/topology")
async def topology() -> dict:
    def build():
        nodes = [{"id": links.HUB, "type": "hub", "name": "IntelligentFlow", "status": "up"}]
        for svc in services.list_services():
            nodes.append({"id": svc["id"], "type": "service", "name": svc["name"], "kind": svc["kind"], "status": svc["status"],
                          "provides": svc["provides"], "consumes": svc["consumes"], "tool_count": svc["tool_count"]})
        edges = []
        for link in links.list_links():
            source = link["provider_id"] if not link["provider_id"].startswith("bp:") else None
            if link["kind"] == "flow":
                nodes.append({"id": link["id"], "type": "flow", "name": link["state"].get("flow_name") or link["provider"], "status": link["status"]})
                edges.append({"id": f"{link['id']}:host", "source": link["consumer_id"], "target": link["id"], "kind": "flow", "status": link["status"], "planned": False})
                continue
            edges.append({"id": link["id"], "source": source, "target": link["consumer_id"], "kind": link["kind"], "status": link["status"],
                          "planned": False, "label": link["kind"].replace("_", " ")})
        for rec in planner.recommendations()["recommendations"]:
            if rec["kind"] != "flow":
                edges.append({"id": rec["key"], "source": rec["provider_id"], "target": rec["consumer_id"], "kind": rec["kind"],
                              "status": "recommended", "planned": True, "label": rec["title"]})
        return {"nodes": nodes, "edges": edges}

    return await _threaded(build)


# --- services ----------------------------------------------------------------------------------

def _registry_changed(result):
    """Services that keep a list of peers hear about additions straight away, not at the next check."""
    links.refresh_peers()
    return result


@app.get("/api/services")
def list_services() -> dict:
    return {"services": services.list_services()}


@app.post("/api/services", status_code=201)
async def create_service(payload: dict) -> dict:
    return await _threaded(lambda: _registry_changed(services.create(payload)))


@app.post("/api/services/inspect")
async def inspect_service(payload: dict) -> dict:
    """Look at a URL without registering it: what it is, what it offers, and whether a token works."""
    return await _threaded(lambda: services.inspect(services.normalise_url(payload.get("base_url") or payload.get("url")), str(payload.get("token") or "")))


@app.get("/api/services/{service_id}")
def get_service(service_id: str) -> dict:
    service = _call(lambda: services.get(service_id))
    related = [link for link in links.list_links() if service["id"] in (link["provider_id"], link["consumer_id"])]
    return {**service, "links": related}


@app.patch("/api/services/{service_id}")
async def update_service(service_id: str, payload: dict) -> dict:
    return await _threaded(lambda: services.update(service_id, payload))


@app.delete("/api/services/{service_id}", status_code=204)
def delete_service(service_id: str) -> None:
    def remove():
        current = services.get(service_id)
        if not services.blocking_links(current["id"]):
            links.drop_peers(current["id"])
        services.delete(current["id"])
        links.refresh_peers()

    _call(remove)


@app.post("/api/services/{service_id}/probe")
async def probe_service(service_id: str) -> dict:
    return await _threaded(lambda: services.probe(service_id))


# --- discovery ---------------------------------------------------------------------------------

@app.get("/api/discover")
def discover_status() -> dict:
    return {"cloudera_ai": discovery.cai_status(), "seeds": discovery.seed_urls(), "announce": bool(discovery.env("ANNOUNCE_KEY"))}


@app.post("/api/discover")
async def discover(payload: dict) -> dict:
    """`{"source": "cloudera-ai", "all_projects": false}` scans the workspace; `{"source": "environment"}` registers INTELLIGENTFLOW_SERVICES."""
    source = str(payload.get("source") or "cloudera-ai")
    if source == "environment":
        return await _threaded(lambda: _registry_changed({"added": discovery.register_seeds()}))
    return await _threaded(lambda: _registry_changed(discovery.scan_cai(bool(payload.get("all_projects")))))


@app.post("/api/announce")
async def announce(payload: dict, request: Request) -> dict:
    """A service announcing itself, with the shared key in `X-Announce-Key`. Public; refused unless the hub has a key set."""
    key = request.headers.get("x-announce-key", "")
    return await _threaded(lambda: _registry_changed(discovery.announce(payload, key)))


# --- recommendations, links and blueprints -----------------------------------------------------

@app.get("/api/recommendations")
async def recommendations(explain: bool = False, include_dismissed: bool = False) -> dict:
    def build():
        result = planner.recommendations(include_dismissed)
        if explain:
            reasons = planner.explain(result["recommendations"])
            for rec in result["recommendations"]:
                if rec["key"] in reasons:
                    rec["explanation"] = reasons[rec["key"]]
        return result

    return await _threaded(build)


@app.post("/api/recommendations/dismiss")
def dismiss(payload: dict) -> dict:
    planner.dismiss(str(payload.get("key") or ""))
    return {"ok": True}


@app.post("/api/recommendations/restore")
def restore(payload: dict) -> dict:
    planner.restore(str(payload.get("key") or ""))
    return {"ok": True}


def _target(payload: dict) -> tuple[str, str, str]:
    if payload.get("key"):
        rec = planner.find(str(payload["key"]))
        return rec["kind"], rec["provider_id"], rec["consumer_id"]
    return str(payload.get("kind") or ""), str(payload.get("provider_id") or ""), str(payload.get("consumer_id") or "")


@app.post("/api/links/plan")
async def plan_link(payload: dict) -> dict:
    """What applying a link would do, step by step, without changing anything."""
    return await _threaded(lambda: links.plan(*_target(payload)))


@app.get("/api/links")
def list_links(include_removed: bool = False) -> dict:
    return {"links": links.list_links(include_removed)}


@app.post("/api/links", status_code=201)
async def apply_link(payload: dict) -> dict:
    """Apply a link: `{"key": <recommendation key>}`, or `{"kind", "provider_id", "consumer_id"}`."""
    return await _threaded(lambda: links.apply(*_target(payload)))


@app.post("/api/links/apply-ready")
async def apply_ready(payload: dict | None = None) -> dict:
    """Apply every connection that has no blockers: MCP tool links, shared models, then peer lists.

    Blueprint flows add something users will see, so they are only included with `{"include_flows": true}`.
    """
    kinds = {"mcp_tools", "models", "peers"} | ({"flow"} if (payload or {}).get("include_flows") else set())

    def run():
        done, failed = [], []
        order = {"mcp_tools": 0, "models": 1, "peers": 2, "flow": 3}
        for rec in sorted(planner.recommendations()["recommendations"], key=lambda r: order[r["kind"]]):
            if not rec["ready"] or rec["kind"] not in kinds:
                continue
            try:
                done.append(links.apply(rec["kind"], rec["provider_id"], rec["consumer_id"]))
            except BadRequest as exc:
                failed.append({"key": rec["key"], "title": rec["title"], "error": str(exc)})
        return {"applied": done, "failed": failed}

    return await _threaded(run)


@app.get("/api/links/{link_id}")
def get_link(link_id: str) -> dict:
    return _call(lambda: links.get(link_id))


@app.post("/api/links/{link_id}/check")
async def check_link(link_id: str) -> dict:
    return await _threaded(lambda: links.check(link_id))


@app.post("/api/links/{link_id}/repair")
async def repair_link(link_id: str) -> dict:
    return await _threaded(lambda: links.repair(link_id))


@app.delete("/api/links/{link_id}")
async def remove_link(link_id: str) -> dict:
    return await _threaded(lambda: links.remove(link_id))


@app.get("/api/blueprints")
def list_blueprints() -> dict:
    return {"blueprints": blueprints.list_blueprints()}


@app.get("/api/reconcile")
def reconcile_status() -> dict:
    return reconcile.status()


@app.post("/api/reconcile")
async def reconcile_now() -> dict:
    return await _threaded(reconcile.run_once)


def _with_destinations(events: list[dict]) -> list[dict]:
    where = links.destinations(event["detail"].get("link") for event in events)
    for event in events:
        event.update(where.get(str(event["detail"].get("link") or ""), {}))
    return events


@app.get("/api/activity")
def recent_activity(limit: int = 100, target: str = "", offset: int = 0) -> dict:
    return {"events": _with_destinations(activity.recent(limit, target, offset))}


# --- connect and models ------------------------------------------------------------------------

@app.get("/api/connect")
async def connect(request: Request) -> dict:
    base = _base(request)
    tools = await mcp.list_tools()
    return {
        "mcp_path": "/mcp", "transport": "streamable-http", "directory": f"{base}/.well-known/flow-directory.json",
        "client_config": directory.client_config(base),
        "tools": [{"name": tool.name, "description": (tool.description or "").split("\n")[0]} for tool in tools],
    }


@app.get("/api/models")
def get_models() -> dict:
    return model_settings.public(model_settings.load())


@app.put("/api/models")
def put_models(payload: dict) -> dict:
    return _call(lambda: model_settings.save_update(payload))


@app.post("/api/models/test")
async def test_model(payload: dict) -> dict:
    return await _threaded(lambda: model_test.run(str(payload.get("role") or ""), payload.get("settings") or {}))


# --- the UI ------------------------------------------------------------------------------------

NO_CACHE = {"Cache-Control": "no-cache"}
IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}


@app.get("/")
def index():
    page = DIST / "index.html"
    if page.is_file():
        return FileResponse(page, headers=NO_CACHE)
    return {"message": "IntelligentFlow API is running. Build frontend/ to serve the UI.", "mcp_path": "/mcp"}


@app.get("/{asset_path:path}")
def frontend(asset_path: str):
    if asset_path.startswith("api") or asset_path == "mcp" or asset_path.startswith("mcp/") or asset_path.startswith(".well-known"):
        raise HTTPException(status_code=404, detail="Not found.")
    candidate = _safe_file(asset_path)
    if candidate is not None:
        # Built assets have a content hash in their names, so browsers may keep them for good.
        cache = IMMUTABLE if asset_path.startswith("assets/") else {"Cache-Control": "public, max-age=3600"}
        return FileResponse(candidate, headers=cache)
    if "." in asset_path.rsplit("/", 1)[-1]:
        raise HTTPException(status_code=404, detail="Not found.")
    page = DIST / "index.html"
    if page.is_file():
        return FileResponse(page, headers=NO_CACHE)
    raise HTTPException(status_code=404, detail="Not found.")


def _safe_file(asset_path: str):
    if not asset_path or ".." in asset_path.split("/"):
        return None
    candidate = (DIST / asset_path).resolve()
    if not candidate.is_relative_to(DIST.resolve()):
        return None
    return candidate if candidate.is_file() else None
