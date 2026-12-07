"""Small in-process stand-ins for DocFlow, ChartFlow and AgentFlow.

Each fake speaks the parts of the real app's API and MCP that IntelligentFlow uses:
health, the flow-service manifest, sign-in status, personal tokens, Models settings,
its resource list, MCP tools (bearer-token protected) and, for AgentFlow, MCP server
registration (whose test really connects to the registered server) and flows. With
`peers` on (the default) it also keeps the list of other services the hub tells it about.
"""

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from backend import catalog
from backend.client import ServiceError, describe_mcp
from tests.helpers import Server

def _tool(name: str):
    def tool(question: str = "") -> str:
        return f"{name} answered {question or 'nothing'}"

    tool.__name__ = name
    tool.__doc__ = f"The fake {name} tool."
    return tool


class FakeService:
    def __init__(self, kind: str, *, manifest: bool = True, auth: bool = True, allow_private: bool = True, peers: bool = True):
        self.kind = kind
        self.profile = catalog.PROFILES[kind]
        self.manifest_on = manifest
        self.auth = auth
        self.allow_private = allow_private
        self.peers_on = peers
        self.peers: dict = {"registry": None, "peers": []}
        self.admin_token = f"{kind}-admin-token"
        self.user_token = f"{kind}-user-token"
        self.tokens: dict[str, dict] = {}
        self.servers: dict[str, dict] = {}
        # Make MCP server tests answer with this reply, or only after this many seconds.
        self.test_reply: dict | None = None
        self.test_delay = 0.0
        self.flows: dict[str, dict] = {}
        self.models = {
            "bedrock": {"region": "", "access_key_set": False}, "openai": {"base_url": "", "api_key_set": False},
            "llm": {"provider": "none", "model": "", "base_url": "", "region": ""},
            "judge": {"provider": "same", "model": "", "base_url": "", "region": ""},
        }
        self.resources = {
            "docflow": [{"id": "kb_hr", "name": "HR policies", "description": "Leave, expenses and travel rules."}],
            "chartflow": [{"id": "ds_retail", "name": "Sample retail", "description": "Orders, products and stores."}],
            "agentflow": [],
        }[kind]
        self.mcp = MCPServer(self.profile["name"], instructions=f"Fake {self.profile['name']}.")
        for name in sorted({tool for item in self.profile["provides"] for tool in item["tools"]}):
            self.mcp.add_tool(_tool(name), name=name)
        self.app = self._build()
        self.server = Server(self.app).start()

    @property
    def url(self) -> str:
        return self.server.url

    def stop(self) -> None:
        self.server.stop()

    # --- auth ----------------------------------------------------------------------------------

    def who(self, request: Request, audience: str = "api") -> str | None:
        if not self.auth:
            return "admin"
        header = request.headers.get("authorization", "")
        token = header[7:] if header.lower().startswith("bearer ") else ""
        if token == self.admin_token:
            return "admin"
        if token == self.user_token:
            return "user"
        for item in self.tokens.values():
            if item["token"] == token and not item["revoked"] and audience in item["audience"]:
                return "minted"
        return None

    def need(self, request: Request, admin: bool = False) -> None:
        role = self.who(request)
        if role is None:
            raise HTTPException(401, "Sign in first.")
        if admin and role != "admin":
            raise HTTPException(403, "Admins only.")

    # --- the app -------------------------------------------------------------------------------

    def manifest(self) -> dict:
        profile = self.profile
        body = {"spec": "flow-service/1", "kind": self.kind, "name": profile["name"], "description": profile["description"],
                "version": "test", "mcp": profile["mcp"], "provides": profile["provides"],
                "consumes": profile["consumes"] + ([{"capability": "registry.peers", "configure": {"read": "GET /api/peers", "write": "PUT /api/peers"}}]
                                                   if self.peers_on else []),
                "tokens": profile["tokens"], "resources": profile["resources"], "auth": self.auth,
                "constraints": {"private_mcp_urls": self.allow_private} if self.kind == "agentflow" else {}}
        if profile.get("flows"):
            body["flows"] = profile["flows"]
        return body

    def _build(self) -> FastAPI:
        mcp_app = self.mcp.streamable_http_app(streamable_http_path="/mcp", json_response=True, stateless_http=True,
                                               transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

        @asynccontextmanager
        async def lifespan(_app):
            async with self.mcp.session_manager.run():
                yield

        app = FastAPI(title=self.profile["name"], lifespan=lifespan)
        for route in mcp_app.routes:
            app.router.routes.insert(0, route)
        fake = self

        @app.middleware("http")
        async def guard_mcp(request: Request, call_next):
            if request.url.path.startswith("/mcp") and fake.who(request, "mcp") is None:
                return JSONResponse({"detail": "Bearer token required."}, status_code=401)
            return await call_next(request)

        @app.get("/api/health")
        def health():
            return {"status": "ok"}

        if self.manifest_on:
            @app.get("/.well-known/flow-service.json")
            def manifest():
                return fake.manifest()

        @app.get("/api/auth/session")
        def session():
            return {"auth": fake.auth, "user": None}

        @app.get("/api/auth/users")
        def users(request: Request):
            fake.need(request, admin=True)
            return {"users": [{"username": "admin"}]}

        @app.get("/api/auth/tokens")
        def list_tokens(request: Request):
            fake.need(request)
            return {"tokens": [{k: v for k, v in item.items() if k != "token"} for item in fake.tokens.values()]}

        @app.post("/api/auth/tokens", status_code=201)
        def create_token(payload: dict, request: Request):
            fake.need(request)
            token_id = uuid.uuid4().hex[:8]
            secret = f"tok-{uuid.uuid4().hex}"
            fake.tokens[token_id] = {"id": token_id, "name": payload.get("name", ""), "audience": payload.get("audience") or ["api"],
                                     "revoked": False, "expires_at": int(time.time() * 1000) + int(payload.get("days", 30)) * 86_400_000,
                                     "token": secret}
            return {"id": token_id, "token": secret}

        @app.delete("/api/auth/tokens/{token_id}", status_code=204)
        def revoke_token(token_id: str, request: Request):
            fake.need(request)
            if token_id not in fake.tokens:
                raise HTTPException(404, "No such token.")
            fake.tokens[token_id]["revoked"] = True

        @app.get("/api/models")
        def get_models(request: Request):
            fake.need(request)
            return fake.models

        @app.put("/api/models")
        def put_models(payload: dict, request: Request):
            fake.need(request, admin=True)
            for role in ("llm", "judge"):
                if isinstance(payload.get(role), dict):
                    fake.models[role] = {**fake.models[role], **payload[role]}
            return fake.models

        @app.post("/api/models/test")
        def test_models(payload: dict, request: Request):
            fake.need(request, admin=True)
            ok = fake.models["llm"]["provider"] not in ("", "none")
            return {"ok": ok, "detail": "OK" if ok else "No LLM is set."}

        if self.peers_on:
            @app.get("/api/peers")
            def get_peers(request: Request):
                fake.need(request)
                return fake.peers

            @app.put("/api/peers")
            def put_peers(payload: dict, request: Request):
                fake.need(request, admin=True)
                fake.peers = {"registry": payload.get("registry"), "peers": list(payload.get("peers") or [])}
                return fake.peers

        resource = self.profile["resources"][0]
        resource_path = catalog.route(resource["list"])[1]

        @app.get(resource_path)
        def list_resources(request: Request):
            fake.need(request)
            if fake.kind == "agentflow":
                return {resource["key"]: [{"id": f["id"], "name": f["name"], "description": f["description"], "visibility": f["visibility"]}
                                          for f in fake.flows.values()]}
            return {resource["key"]: fake.resources}

        if self.kind == "agentflow":
            self._agentflow_routes(app)
        return app

    def _agentflow_routes(self, app: FastAPI) -> None:
        fake = self

        @app.get("/api/mcp-servers")
        def list_servers(request: Request):
            fake.need(request)
            return {"servers": [{k: v for k, v in item.items() if k != "headers"} | {"header_names": sorted(item["headers"])}
                                for item in fake.servers.values()]}

        @app.post("/api/mcp-servers", status_code=201)
        def create_server(payload: dict, request: Request):
            fake.need(request, admin=True)
            if not fake.allow_private and payload["url"].startswith("http://127.0.0.1"):
                raise HTTPException(400, "Private and loopback URLs are not allowed.")
            server_id = f"srv_{uuid.uuid4().hex[:6]}"
            fake.servers[server_id] = {"id": server_id, "name": payload["name"], "url": payload["url"],
                                       "headers": dict(payload.get("headers") or {}), "enabled": payload.get("enabled", True)}
            return {k: v for k, v in fake.servers[server_id].items() if k != "headers"}

        @app.patch("/api/mcp-servers/{server_id}")
        def update_server(server_id: str, payload: dict, request: Request):
            fake.need(request, admin=True)
            server = fake.servers.get(server_id)
            if server is None:
                raise HTTPException(404, "No such MCP server.")
            for key in ("name", "url", "enabled"):
                if key in payload:
                    server[key] = payload[key]
            if payload.get("headers"):
                server["headers"].update(payload["headers"])
            for name in payload.get("clear_headers") or []:
                server["headers"].pop(name, None)
            return {k: v for k, v in server.items() if k != "headers"}

        @app.delete("/api/mcp-servers/{server_id}", status_code=204)
        def delete_server(server_id: str, request: Request):
            fake.need(request, admin=True)
            if fake.servers.pop(server_id, None) is None:
                raise HTTPException(404, "No such MCP server.")

        @app.post("/api/mcp-servers/{server_id}/test")
        def test_server(server_id: str, request: Request):
            fake.need(request, admin=True)
            server = fake.servers.get(server_id)
            if server is None:
                raise HTTPException(404, "No such MCP server.")
            if fake.test_delay:
                time.sleep(fake.test_delay)
            if fake.test_reply is not None:
                return {"tools": [], "latency_ms": 1, **fake.test_reply}
            token = server["headers"].get("Authorization", "")[7:]
            try:
                info = describe_mcp(server["url"], token)
            except ServiceError as exc:
                return {"ok": False, "tools": [], "detail": str(exc), "latency_ms": 1}
            return {"ok": True, "tools": [{"name": tool["name"]} for tool in info["tools"]], "detail": "", "latency_ms": 1}

        def check_refs(spec: dict) -> None:
            for node in spec.get("nodes") or []:
                for ref in (node.get("data") or {}).get("tools") or []:
                    if ref.startswith("mcp:") and ref[4:] not in fake.servers:
                        raise HTTPException(400, f"Unknown tool {ref}.")

        @app.post("/api/flows", status_code=201)
        def create_flow(payload: dict, request: Request):
            fake.need(request, admin=True)
            check_refs(payload.get("spec") or {})
            flow_id = f"flw_{uuid.uuid4().hex[:6]}"
            fake.flows[flow_id] = {"id": flow_id, "name": payload["name"], "description": payload.get("description", ""),
                                   "visibility": payload.get("visibility", "private"), "spec": payload.get("spec")}
            return fake.flows[flow_id]

        @app.get("/api/flows/{flow_id}")
        def get_flow(flow_id: str, request: Request):
            fake.need(request)
            if flow_id not in fake.flows:
                raise HTTPException(404, "No such flow.")
            return fake.flows[flow_id]

        @app.put("/api/flows/{flow_id}")
        def put_flow(flow_id: str, payload: dict, request: Request):
            fake.need(request, admin=True)
            if flow_id not in fake.flows:
                raise HTTPException(404, "No such flow.")
            check_refs(payload.get("spec") or {})
            fake.flows[flow_id].update({k: payload[k] for k in ("name", "description", "spec") if k in payload})
            return fake.flows[flow_id]

        @app.delete("/api/flows/{flow_id}", status_code=204)
        def delete_flow(flow_id: str, request: Request):
            fake.need(request, admin=True)
            if fake.flows.pop(flow_id, None) is None:
                raise HTTPException(404, "No such flow.")
