"""Links: changes the hub makes so services work together, and keeps working.

A link has a kind, a provider and a consumer:

- `mcp_tools`: the consumer (an app that `consumes` mcp.tools, such as AgentFlow)
  registers the provider's MCP endpoint, with a token minted on the provider just for
  this link. Steps: mint the token, register (or update) the MCP server, test it.
- `models`: the hub's shared model profile is written to the consumer's Models
  settings and tested. The provider is the hub itself (`hub`).
- `flow`: a blueprint flow is created in an AgentFlow, using tools from its `mcp_tools`
  links (see `blueprints.py`). The provider is the blueprint id.
- `peers`: the consumer is told about every other registered service (names, URLs,
  MCP URLs and capabilities; never tokens), so each app knows what else exists. The
  list is rewritten whenever it is checked and the registry has changed.

Every kind can be planned (a dry run that changes nothing), applied (steps run in
order; a failure undoes the steps already done), checked, repaired and removed.
Each change is written to the activity log. Secrets are never stored in the plan,
the link's state or the log.
"""

import ipaddress
import socket
import time
from urllib.parse import urlsplit

from backend import activity, blueprints, catalog, db, model_settings, models, security, services
from backend.client import ServiceClient, ServiceError
from backend.errors import BadRequest, NotFound
from backend.settings import request_timeout, token_days

KINDS = ("mcp_tools", "models", "flow", "peers")
HUB = "hub"
EXPIRING_DAYS = 7


# --- storage -----------------------------------------------------------------------------------

def _public(row) -> dict:
    state = db.loads(row["state"], {})
    open_url, open_label = _where(row, state)
    return {
        "id": row["id"], "kind": row["kind"], "provider_id": row["provider_id"], "consumer_id": row["consumer_id"],
        "provider": _name(row["provider_id"]), "consumer": _name(row["consumer_id"]),
        "status": row["status"], "detail": row["detail"], "state": state,
        "created_by": row["created_by"], "created_at": row["created_at"], "checked_at": row["checked_at"],
        "open_url": open_url, "open_label": open_label,
    }


_WHERE = {"mcp_tools": ("mcp_servers", "See the MCP server in {c}"), "models": ("models", "See the models in {c}"),
          "peers": ("peers", "See {c}'s list of services"), "flow": ("flow", "Open the flow in {c}")}


def _where(row, state: dict) -> tuple[str, str]:
    """The page in the consumer where what this link set up can be seen."""
    try:
        consumer = services.row(row["consumer_id"])
    except NotFound:
        return "", ""
    key, label = _WHERE.get(row["kind"], ("home", "Open {c}"))
    profile = services.snapshot(consumer["id"]).get("profile") or {}
    url = state.get("open_url") if row["kind"] == "flow" else ""
    url = url or catalog.ui_link(consumer["base_url"], profile, key, id=state.get("flow_id", ""))
    if not url:
        url, label = catalog.ui_link(consumer["base_url"], profile, "home"), "Open {c}"
    return url, label.format(c=consumer["name"])


def _name(ref: str) -> str:
    if ref == HUB:
        return "IntelligentFlow"
    if ref.startswith("bp:"):
        found = blueprints.get(ref[3:])
        return found["name"] if found else ref
    try:
        return services.row(ref)["name"]
    except NotFound:
        return ref


_table = db.TableCache("SELECT * FROM links ORDER BY created_at DESC")


def list_links(include_removed: bool = False) -> list[dict]:
    return [_public(row) for row in _table.all() if include_removed or row["status"] != "removed"]


def _row(link_id: str):
    row = next((item for item in _table.all() if item["id"] == link_id), None)
    if row is None:
        raise NotFound("No such link.")
    return row


def destinations(ids) -> dict:
    """Where to see each link's result, for annotating activity."""
    wanted = {str(i) for i in ids if i}
    out = {}
    for row in _table.all():
        if str(row["id"]) in wanted:
            pub = _public(row)
            out[str(row["id"])] = {"open_url": pub["open_url"], "open_label": pub["open_label"]}
    return out


def get(link_id: str) -> dict:
    return _public(_row(link_id))


def find(kind: str, provider_id: str, consumer_id: str):
    return next((item for item in _table.all()
                 if item["kind"] == kind and item["provider_id"] == provider_id and item["consumer_id"] == consumer_id), None)


def _save(kind: str, provider_id: str, consumer_id: str, status: str, detail: str, state: dict) -> dict:
    existing = find(kind, provider_id, consumer_id)
    stamp = db.now_ms()
    with db.connection() as conn:
        if existing is None:
            link_id = db.new_id("lnk")
            conn.execute(
                "INSERT INTO links (id, kind, provider_id, consumer_id, status, detail, state, created_by, created_at, checked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (link_id, kind, provider_id, consumer_id, status, detail, db.dumps(state), security.current_user() or "system", stamp, stamp),
            )
        else:
            link_id = existing["id"]
            conn.execute("UPDATE links SET status = ?, detail = ?, state = ?, checked_at = ? WHERE id = ?",
                         (status, detail, db.dumps(state), stamp, link_id))
    return get(link_id)


def _set_status(row, status: str, detail: str, state: dict | None = None) -> dict:
    with db.connection() as conn:
        conn.execute("UPDATE links SET status = ?, detail = ?, state = ?, checked_at = ? WHERE id = ?",
                     (status, detail[:1000], db.dumps(state if state is not None else db.loads(row["state"], {})), db.now_ms(), row["id"]))
    return get(row["id"])


# --- shared checks -----------------------------------------------------------------------------

def _service(ref: str):
    row = services.row(ref)
    if not row["enabled"]:
        raise BadRequest(f"{row['name']} is turned off in the hub.")
    return row


def _profile(row) -> dict:
    return services.snapshot(row["id"]).get("profile") or {}


def _access(row) -> dict:
    return services.snapshot(row["id"]).get("access") or {}


def _needs_admin(row, why: str) -> None:
    access = _access(row)
    if not access.get("admin"):
        raise BadRequest(f"{why} needs an admin API token for {row['name']}. Add one on its page in the hub. ({access.get('detail', 'Not probed yet.')})")


def private_address(url: str) -> str:
    """The private, loopback or link-local address a URL's host resolves to, or "" when it is public."""
    host = urlsplit(url).hostname or ""
    if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
        return host
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return ""
    for address in sorted(addresses):
        ip = ipaddress.ip_address(address.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            return address
    return ""


def _step(step_id: str, title: str, service: str, detail: str = "") -> dict:
    return {"id": step_id, "title": title, "service": service, "detail": detail}


def _expires_ms(value) -> int:
    value = int(value or 0)
    return value * 1000 if 0 < value < 10**12 else value


# --- mcp_tools ---------------------------------------------------------------------------------

def _mcp_context(provider_id: str, consumer_id: str) -> dict:
    provider, consumer = _service(provider_id), _service(consumer_id)
    if provider["id"] == consumer["id"]:
        raise BadRequest("A service cannot be linked to itself.")
    p_profile, c_profile = _profile(provider), _profile(consumer)
    spec = catalog.consumer_spec(c_profile, "mcp.tools")
    if not spec:
        raise BadRequest(f"{consumer['name']} does not take MCP servers.")
    if not p_profile.get("mcp"):
        raise BadRequest(f"{provider['name']} has no MCP endpoint.")
    url = services.mcp_url_of(provider["base_url"], p_profile)
    warnings = []
    address = private_address(url) if c_profile.get("constraints", {}).get("private_mcp_urls") is False else ""
    if address:
        warnings.append(
            f"{urlsplit(url).hostname} resolves to {address}, a private address, and {consumer['name']} says it refuses private MCP URLs. "
            f"Allow private URLs on {consumer['name']} (for AgentFlow, AGENTFLOW_ALLOW_PRIVATE_URLS=on), or register {provider['name']} by an address that resolves publicly."
        )
    p_access = _access(provider)
    return {"provider": provider, "consumer": consumer, "spec": spec["configure"], "url": url,
            "provider_auth": p_access.get("auth", True), "tokens": p_profile.get("tokens") or {}, "warnings": warnings}


def plan_mcp(provider_id: str, consumer_id: str) -> dict:
    ctx = _mcp_context(provider_id, consumer_id)
    p, c = ctx["provider"]["name"], ctx["consumer"]["name"]
    steps = []
    if ctx["provider_auth"]:
        steps.append(_step("mint_token", f"Mint an MCP token on {p}", p,
                           f"Named \"IntelligentFlow: {c} uses {p}\", audience mcp, valid {token_days()} days. Only {c} gets it."))
    steps.append(_step("register", f"Register {p} as an MCP server in {c}", c, f"URL {ctx['url']}. An existing entry with this URL is updated, not duplicated."))
    steps.append(_step("test", f"Check that {c} can list {p}'s tools", c, "Uses the consumer's own test endpoint, so it proves the real network path."))
    blockers = []
    if ctx["provider_auth"] and not _access(ctx["provider"]).get("valid"):
        blockers.append(f"Add an API token for {p} so the hub can mint the link's token.")
    if not _access(ctx["consumer"]).get("admin"):
        blockers.append(f"Add an admin API token for {c} so the hub can register MCP servers on it.")
    return {"kind": "mcp_tools", "provider_id": ctx["provider"]["id"], "consumer_id": ctx["consumer"]["id"],
            "title": f"{c} uses {p}'s tools", "steps": steps, "warnings": ctx["warnings"], "blockers": blockers}


def _mint(ctx: dict) -> tuple[str, str]:
    provider, consumer = ctx["provider"], ctx["consumer"]
    method, path = catalog.route(ctx["tokens"].get("create") or "POST /api/auth/tokens")
    body = services.client_for(provider).request(method, path, {
        "audience": ["mcp"], "days": token_days(), "name": f"IntelligentFlow: {consumer['name']} uses {provider['name']}"[:80],
    })
    if not body or not body.get("token"):
        raise ServiceError(f"{provider['name']} did not return a token.")
    return body["token"], body.get("id", "")


def _revoke(provider_row, tokens: dict, token_id: str) -> None:
    if not token_id:
        return
    method, path = catalog.route(tokens.get("revoke") or "DELETE /api/auth/tokens/{id}", id=token_id)
    services.client_for(provider_row).request(method, path, ok=(200, 204, 404))


def _servers(consumer_row, spec: dict) -> list[dict]:
    method, path = catalog.route(spec["list"])
    body = services.client_for(consumer_row).request(method, path, ok=(200,)) or {}
    return body.get("servers", body) if isinstance(body, dict) else body


def _register(ctx: dict, token: str, existing_id: str = "") -> tuple[str, bool]:
    consumer, spec = ctx["consumer"], ctx["spec"]
    client = services.client_for(consumer)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    match = None
    for server in _servers(consumer, spec):
        if server.get("id") == existing_id or server.get("url", "").rstrip("/") == ctx["url"]:
            match = server
            break
    if match:
        method, path = catalog.route(spec["update"], id=match["id"])
        payload = {"url": ctx["url"], "enabled": True, "headers": headers}
        if not token:
            payload["clear_headers"] = ["Authorization"]
        client.request(method, path, payload)
        return match["id"], False
    method, path = catalog.route(spec["create"])
    created = client.request(method, path, {"name": ctx["provider"]["name"], "url": ctx["url"], "headers": headers, "enabled": True})
    return created["id"], True


def _test_timeout() -> float:
    """The consumer has to reach the provider while the hub waits, so allow for its own timeouts too."""
    return max(request_timeout() * 3, 60)


def _seen_from_hub(ctx: dict) -> str:
    """Whether the hub reaches the provider at the same address, which tells where the connection fails."""
    c, p = ctx["consumer"]["name"], ctx["provider"]["name"]
    started = time.monotonic()
    code = services.client_for(ctx["provider"]).status("/api/health")
    if code == 200:
        note = (f"The hub reaches {p} at {ctx['provider']['base_url']} in {int((time.monotonic() - started) * 1000)} ms, so the address works; "
                f"the connection from {c} is what fails (check {c}'s proxy settings and network access).")
    else:
        note = f"The hub cannot reach {p} at {ctx['provider']['base_url']} either ({code or 'no answer'})."
    if (_profile(ctx["consumer"]).get("source") or "") != "manifest":
        note += f" {c} is an older version (it publishes no /.well-known/flow-service.json); update it to see exactly where its connection stops."
    return note


def _test(ctx: dict, server_id: str) -> dict:
    method, path = catalog.route(ctx["spec"]["test"], id=server_id)
    c, p = ctx["consumer"]["name"], ctx["provider"]["name"]
    try:
        result = services.client_for(ctx["consumer"]).request(method, path, {}, timeout=_test_timeout()) or {}
    except ServiceError as exc:
        if exc.timed_out:
            raise ServiceError(f"{c} did not finish testing {p}'s MCP endpoint ({ctx['url']}) within {int(_test_timeout())}s. "
                               + _seen_from_hub(ctx), timed_out=True) from None
        raise
    detail = str(result.get("detail") or "")
    if not result.get("ok") and _unreachable(detail):
        detail = f"{detail} {_seen_from_hub(ctx)}"
    return {"ok": bool(result.get("ok")), "detail": detail, "tools": [t.get("name") for t in result.get("tools") or []],
            "latency_ms": result.get("latency_ms")}


_UNREACHABLE = ("did not answer", "could not be reached", "did not finish", "timed out", "Timeout", "ConnectError")


def _unreachable(text: str) -> bool:
    """A failure that a new token or MCP server entry cannot fix: one side cannot reach the other."""
    return any(marker in text for marker in _UNREACHABLE)


def apply_mcp(provider_id: str, consumer_id: str) -> dict:
    plan = plan_mcp(provider_id, consumer_id)
    if plan["blockers"]:
        raise BadRequest(" ".join(plan["blockers"]))
    ctx = _mcp_context(provider_id, consumer_id)
    existing = find("mcp_tools", ctx["provider"]["id"], ctx["consumer"]["id"])
    old_state = db.loads(existing["state"], {}) if existing else {}
    token, token_id, server_id, created = "", "", "", False
    try:
        if ctx["provider_auth"]:
            token, token_id = _mint(ctx)
        server_id, created = _register(ctx, token, old_state.get("server_id", ""))
        result = _test(ctx, server_id)
        if not result["ok"]:
            raise ServiceError(f"{ctx['consumer']['name']} could not reach {ctx['provider']['name']}: {result['detail']}"
                               + (f" {ctx['warnings'][0]}" if ctx["warnings"] else ""))
    except (ServiceError, KeyError, TypeError) as exc:
        message = str(exc) if isinstance(exc, ServiceError) else f"Unexpected reply: {exc}"
        if server_id and created:
            _quietly(lambda: services.client_for(ctx["consumer"]).request(*catalog.route(ctx["spec"]["delete"], id=server_id), ok=(200, 204, 404)))
            _quietly(lambda: _revoke(ctx["provider"], ctx["tokens"], token_id))
        elif server_id:
            # The existing entry already holds the new token. Revoking it would leave the entry with a dead
            # token, so keep it, retire the old one, and record the link as broken until a check passes.
            if old_state.get("token_id") and old_state["token_id"] != token_id:
                _quietly(lambda: _revoke(ctx["provider"], ctx["tokens"], old_state["token_id"]))
            _save("mcp_tools", ctx["provider"]["id"], ctx["consumer"]["id"], "broken", message[:1000], {
                **old_state, "server_id": server_id, "created_server": old_state.get("created_server", False), "token_id": token_id,
                "token_expires_at": db.now_ms() + token_days() * 86_400_000 if token_id else None, "mcp_url": ctx["url"],
                "repairable": not _unreachable(message)})
        else:
            _quietly(lambda: _revoke(ctx["provider"], ctx["tokens"], token_id))
        activity.record("link.failed", f"Could not link {ctx['consumer']['name']} to {ctx['provider']['name']}: {message}", ctx["consumer"]["id"], False)
        raise BadRequest(message) from None
    if old_state.get("token_id") and old_state.get("token_id") != token_id:
        _quietly(lambda: _revoke(ctx["provider"], ctx["tokens"], old_state["token_id"]))
    state = {"server_id": server_id, "created_server": created or old_state.get("created_server", False), "token_id": token_id,
             "token_expires_at": db.now_ms() + token_days() * 86_400_000 if token_id else None, "mcp_url": ctx["url"],
             "tools": result["tools"], "latency_ms": result["latency_ms"], "repairable": False}
    link = _save("mcp_tools", ctx["provider"]["id"], ctx["consumer"]["id"], "active", f"{len(result['tools'])} tools reachable.", state)
    activity.record("link.applied", f"{ctx['consumer']['name']} now uses {ctx['provider']['name']}'s {len(result['tools'])} MCP tools.",
                    ctx["consumer"]["id"], detail={"link": link["id"], "server_id": server_id, "token_id": token_id})
    return link


def check_mcp(row) -> dict:
    state = db.loads(row["state"], {})
    try:
        ctx = _mcp_context(row["provider_id"], row["consumer_id"])
    except (BadRequest, NotFound) as exc:
        return _set_status(row, "broken", str(exc))
    down = [side["name"] for side in (ctx["provider"], ctx["consumer"]) if side["status"] == "down"]
    if down:
        state["repairable"] = False
        return _transition(row, "broken", f"Waiting for {' and '.join(down)}, which is not answering.", state)
    problems, unreachable = [], False
    try:
        servers = {item["id"]: item for item in _servers(ctx["consumer"], ctx["spec"])}
        server = servers.get(state.get("server_id"))
        if server is None:
            problems.append(f"{ctx['consumer']['name']} no longer has the MCP server entry.")
        elif not server.get("enabled", True):
            problems.append(f"The MCP server entry in {ctx['consumer']['name']} is turned off.")
        if state.get("token_id") and ctx["tokens"].get("list"):
            method, path = catalog.route(ctx["tokens"]["list"])
            tokens = {t["id"]: t for t in (services.client_for(ctx["provider"]).request(method, path, ok=(200,)) or {}).get("tokens", [])}
            token = tokens.get(state["token_id"])
            if token is None or token.get("revoked"):
                problems.append(f"The link's token on {ctx['provider']['name']} was revoked or deleted.")
            elif _expires_ms(token.get("expires_at")) and _expires_ms(token["expires_at"]) - db.now_ms() < EXPIRING_DAYS * 86_400_000:
                state["expiring"] = True
        if not problems:
            result = _test(ctx, state["server_id"])
            state["tools"], state["latency_ms"] = result["tools"], result["latency_ms"]
            if not result["ok"]:
                problems.append(f"{ctx['consumer']['name']} could not use {ctx['provider']['name']}'s MCP endpoint: {result['detail'] or 'the test failed.'}")
                unreachable = _unreachable(result["detail"])
    except ServiceError as exc:
        problems.append(str(exc))
        unreachable = exc.timed_out or exc.status == 0
    state["repairable"] = bool(problems) and not unreachable
    if problems:
        return _transition(row, "broken", " ".join(problems), state)
    status = "expiring" if state.get("expiring") else "active"
    return _transition(row, status, f"{len(state.get('tools') or [])} tools reachable." + (" Token expires soon." if status == "expiring" else ""), state)


def remove_mcp(row) -> None:
    state = db.loads(row["state"], {})
    provider, consumer = services.row(row["provider_id"]), services.row(row["consumer_id"])
    c_spec = (catalog.consumer_spec(_profile(consumer), "mcp.tools") or {}).get("configure") or catalog.PROFILES["agentflow"]["consumes"][0]["configure"]
    if state.get("server_id"):
        if state.get("created_server", True):
            services.client_for(consumer).request(*catalog.route(c_spec["delete"], id=state["server_id"]), ok=(200, 204, 404))
        else:
            services.client_for(consumer).request(*catalog.route(c_spec["update"], id=state["server_id"]), {"clear_headers": ["Authorization"]})
    _revoke(provider, _profile(provider).get("tokens") or {}, state.get("token_id", ""))


# --- models ------------------------------------------------------------------------------------

def _model_context(consumer_id: str) -> dict:
    consumer = _service(consumer_id)
    spec = catalog.consumer_spec(_profile(consumer), "llm.models")
    if not spec:
        raise BadRequest(f"{consumer['name']} does not take model settings.")
    cfg = model_settings.load()
    if not models.configured(cfg, "llm"):
        raise BadRequest("Set the hub's shared LLM on the Models page first.")
    return {"consumer": consumer, "spec": spec, "cfg": cfg}


def _model_body(cfg: dict, roles: list[str]) -> dict:
    body = {"bedrock": dict(cfg["bedrock"]), "openai": dict(cfg["openai"])}
    for role in ("llm", "judge"):
        if role in roles:
            body[role] = {key: cfg[role][key] for key in ("provider", "model", "base_url", "region")}
    return body


def plan_models(consumer_id: str) -> dict:
    ctx = _model_context(consumer_id)
    c, cfg = ctx["consumer"]["name"], ctx["cfg"]
    current = services.snapshot(ctx["consumer"]["id"]).get("models", {}).get("llm", {})
    steps = [
        _step("read", f"Remember {c}'s current LLM and judge", c, "So removing the link can put them back."),
        _step("write", f"Set {c}'s LLM to {cfg['llm']['provider']} {cfg['llm']['model']}", c,
              f"Currently {current.get('provider') or 'unknown'} {current.get('model') or ''}. Provider credentials are sent once over HTTPS and never shown."),
        _step("test", f"Test the LLM from {c}", c, "Uses its own model test endpoint."),
    ]
    blockers = [] if _access(ctx["consumer"]).get("admin") else [f"Add an admin API token for {c}."]
    return {"kind": "models", "provider_id": HUB, "consumer_id": ctx["consumer"]["id"], "title": f"{c} uses the shared model",
            "steps": steps, "warnings": [], "blockers": blockers}


def apply_models(consumer_id: str) -> dict:
    plan = plan_models(consumer_id)
    if plan["blockers"]:
        raise BadRequest(" ".join(plan["blockers"]))
    ctx = _model_context(consumer_id)
    consumer, conf = ctx["consumer"], ctx["spec"]["configure"]
    client = services.client_for(consumer)
    roles = [role for role in ctx["spec"].get("roles") or ["llm"] if role in ("llm", "judge")]
    try:
        before = client.request(*catalog.route(conf["read"]), ok=(200,)) or {}
        previous = {role: {k: (before.get(role) or {}).get(k, "") for k in ("provider", "model", "base_url", "region")} for role in roles}
        existing = find("models", HUB, consumer["id"])
        if existing is not None and db.loads(existing["state"], {}).get("previous"):
            previous = db.loads(existing["state"], {})["previous"]
        client.request(*catalog.route(conf["write"]), _model_body(ctx["cfg"], roles))
        result = client.request(*catalog.route(conf["test"]), {"role": "llm"}) if conf.get("test") else {"ok": True, "detail": ""}
    except ServiceError as exc:
        activity.record("link.failed", f"Could not set the shared model on {consumer['name']}: {exc}", consumer["id"], False)
        raise BadRequest(str(exc)) from None
    ok = bool((result or {}).get("ok"))
    state = {"previous": previous, "model": ctx["cfg"]["llm"]["model"], "provider": ctx["cfg"]["llm"]["provider"], "test": result}
    link = _save("models", HUB, consumer["id"], "active" if ok else "broken",
                 "Model test passed." if ok else f"Model test failed: {(result or {}).get('detail', '')}", state)
    activity.record("link.applied", f"{consumer['name']} now uses the shared model {state['provider']} {state['model']}.", consumer["id"], ok,
                    detail={"link": link["id"]})
    return link


def check_models(row) -> dict:
    state = db.loads(row["state"], {})
    try:
        ctx = _model_context(row["consumer_id"])
        cfg = services.client_for(ctx["consumer"]).request(*catalog.route(ctx["spec"]["configure"]["read"]), ok=(200,)) or {}
    except (BadRequest, NotFound, ServiceError) as exc:
        return _transition(row, "broken", str(exc), state)
    llm = cfg.get("llm") or {}
    hub = ctx["cfg"]["llm"]
    if llm.get("provider") != hub["provider"] or llm.get("model") != hub["model"]:
        return _transition(row, "drifted", f"{ctx['consumer']['name']} now uses {llm.get('provider')} {llm.get('model')}, not the shared {hub['provider']} {hub['model']}.", state)
    return _transition(row, "active", "Uses the shared model.", state)


def remove_models(row) -> None:
    state = db.loads(row["state"], {})
    consumer = services.row(row["consumer_id"])
    spec = catalog.consumer_spec(_profile(consumer), "llm.models")
    if spec and state.get("previous"):
        services.client_for(consumer).request(*catalog.route(spec["configure"]["write"]), state["previous"])


# --- flow (blueprints) -------------------------------------------------------------------------

def _flow_context(blueprint_id: str, consumer_id: str) -> dict:
    blueprint = blueprints.get(blueprint_id)
    if blueprint is None:
        raise NotFound("No such blueprint.")
    consumer = _service(consumer_id)
    profile = _profile(consumer)
    if not profile.get("flows") or not catalog.consumer_spec(profile, "mcp.tools"):
        raise BadRequest(f"{consumer['name']} cannot host flows that use MCP tools.")
    chosen = {}
    for capability in blueprint["requires"]:
        provider = blueprints.best_provider(capability, consumer["id"])
        if provider is None:
            raise BadRequest(f"No registered service provides {catalog.CAPABILITIES.get(capability, {}).get('label', capability)}.")
        chosen[capability] = provider
    return {"blueprint": blueprint, "consumer": consumer, "providers": chosen, "flows": profile["flows"]}


def plan_flow(blueprint_id: str, consumer_id: str) -> dict:
    ctx = _flow_context(blueprint_id, consumer_id)
    c = ctx["consumer"]["name"]
    steps, warnings, blockers = [], [], []
    for provider in {row["id"]: row for row in ctx["providers"].values()}.values():
        link = find("mcp_tools", provider["id"], ctx["consumer"]["id"])
        if link is None or link["status"] not in ("active", "expiring"):
            sub = plan_mcp(provider["id"], ctx["consumer"]["id"])
            steps.extend({**step, "id": f"{provider['id']}:{step['id']}"} for step in sub["steps"])
            warnings.extend(sub["warnings"])
            blockers.extend(sub["blockers"])
    steps.append(_step("create_flow", f"Create the flow \"{ctx['blueprint']['name']}\" in {c}", c, ctx["blueprint"]["summary"]))
    if not _access(ctx["consumer"]).get("admin"):
        blockers.append(f"Add an admin API token for {c}.")
    return {"kind": "flow", "provider_id": f"bp:{ctx['blueprint']['id']}", "consumer_id": ctx["consumer"]["id"],
            "title": f"{ctx['blueprint']['name']} in {c}", "steps": steps, "warnings": sorted(set(warnings)), "blockers": sorted(set(blockers))}


def apply_flow(blueprint_id: str, consumer_id: str) -> dict:
    plan = plan_flow(blueprint_id, consumer_id)
    if plan["blockers"]:
        raise BadRequest(" ".join(plan["blockers"]))
    ctx = _flow_context(blueprint_id, consumer_id)
    servers = {}
    for capability, provider in ctx["providers"].items():
        link = find("mcp_tools", provider["id"], ctx["consumer"]["id"])
        if link is None or link["status"] not in ("active", "expiring"):
            applied = apply_mcp(provider["id"], ctx["consumer"]["id"])
            servers[capability] = applied["state"]["server_id"]
        else:
            servers[capability] = db.loads(link["state"], {})["server_id"]
    document = blueprints.build(ctx["blueprint"], servers, {cap: row["name"] for cap, row in ctx["providers"].items()})
    client = services.client_for(ctx["consumer"])
    existing = find("flow", f"bp:{blueprint_id}", ctx["consumer"]["id"])
    old = db.loads(existing["state"], {}) if existing else {}
    try:
        if old.get("flow_id") and client.status(catalog.route(ctx["flows"]["get"], id=old["flow_id"])[1], auth=True) == 200:
            flow = client.request("PUT", catalog.route(ctx["flows"]["get"], id=old["flow_id"])[1], {**document, "note": "Updated by IntelligentFlow"})
        else:
            flow = client.request(*catalog.route(ctx["flows"]["create"]), document)
    except ServiceError as exc:
        activity.record("link.failed", f"Could not create {ctx['blueprint']['name']} in {ctx['consumer']['name']}: {exc}", ctx["consumer"]["id"], False)
        raise BadRequest(str(exc)) from None
    state = {"flow_id": flow["id"], "flow_name": flow.get("name"), "servers": servers,
             "providers": {cap: row["id"] for cap, row in ctx["providers"].items()},
             "open_url": f"{ctx['consumer']['base_url']}/#/flow/{flow['id']}"}
    link = _save("flow", f"bp:{blueprint_id}", ctx["consumer"]["id"], "active", f"Flow {flow.get('name')} is ready.", state)
    activity.record("link.applied", f"Created the flow {flow.get('name')} in {ctx['consumer']['name']}.", ctx["consumer"]["id"],
                    detail={"link": link["id"], "flow_id": flow["id"]})
    return link


def check_flow(row) -> dict:
    state = db.loads(row["state"], {})
    try:
        consumer = _service(row["consumer_id"])
        flows = _profile(consumer).get("flows") or catalog.PROFILES["agentflow"]["flows"]
        code = services.client_for(consumer).status(catalog.route(flows["get"], id=state.get("flow_id", ""))[1], auth=True)
    except (BadRequest, NotFound) as exc:
        return _transition(row, "broken", str(exc), state)
    if code == 404:
        return _transition(row, "broken", "The flow was deleted.", state)
    if code != 200:
        return _transition(row, "broken", f"Reading the flow answered {code or 'no response'}.", state)
    for provider_id in sorted(set((state.get("providers") or {}).values())):
        tool_link = find("mcp_tools", provider_id, row["consumer_id"])
        if tool_link is None or tool_link["status"] == "removed":
            return _transition(row, "broken", f"The flow's tools from {_name(provider_id)} are not linked.", state)
        if tool_link["status"] == "broken":
            return _transition(row, "broken", f"Waiting for the {_name(row['consumer_id'])} / {_name(provider_id)} tools link, "
                                              f"which is broken: {tool_link['detail']}", state)
    return _transition(row, "active", f"Flow {state.get('flow_name')} is ready.", state)


def remove_flow(row) -> None:
    state = db.loads(row["state"], {})
    consumer = services.row(row["consumer_id"])
    flows = _profile(consumer).get("flows") or catalog.PROFILES["agentflow"]["flows"]
    if state.get("flow_id"):
        services.client_for(consumer).request(*catalog.route(flows["delete"], id=state["flow_id"]), ok=(200, 204, 404))


# --- peers (the registry, shared with each service) --------------------------------------------

def _peers_context(consumer_id: str) -> dict:
    consumer = _service(consumer_id)
    spec = catalog.consumer_spec(_profile(consumer), "registry.peers")
    if not spec:
        raise BadRequest(f"{consumer['name']} does not keep a list of peers.")
    return {"consumer": consumer, "spec": spec["configure"]}


def peer_entries(consumer_id: str) -> list[dict]:
    """Every other enabled service, as the consumer is told about it. Names, URLs and capabilities only."""
    return [
        {"name": svc["name"], "kind": svc["kind"], "url": svc["base_url"], "mcp_url": svc["mcp_url"], "description": svc["description"],
         "provides": svc["provides"], "status": svc["status"]}
        for svc in services.list_services() if svc["enabled"] and svc["id"] != consumer_id
    ]


def _peer_key(entries: list[dict]) -> list[tuple]:
    return sorted((item.get("url", ""), item.get("name", ""), item.get("mcp_url", ""), tuple(item.get("provides") or [])) for item in entries)


def plan_peers(consumer_id: str) -> dict:
    ctx = _peers_context(consumer_id)
    c, entries = ctx["consumer"]["name"], peer_entries(consumer_id)
    names = ", ".join(item["name"] for item in entries) or "none yet"
    steps = [_step("write", f"Tell {c} about {len(entries)} other service(s)", c,
                   f"{names}. Names, URLs, MCP URLs and capabilities only; no tokens. Kept up to date on every check.")]
    blockers = [] if _access(ctx["consumer"]).get("admin") else [f"Add an admin API token for {c}."]
    return {"kind": "peers", "provider_id": HUB, "consumer_id": ctx["consumer"]["id"], "title": f"{c} knows the other services",
            "steps": steps, "warnings": [], "blockers": blockers}


def _write_peers(ctx: dict, entries: list[dict]) -> None:
    body = {"registry": {"name": "IntelligentFlow", "url": security.env("PUBLIC_URL").rstrip("/")}, "peers": entries}
    services.client_for(ctx["consumer"]).request(*catalog.route(ctx["spec"]["write"]), body)


def apply_peers(consumer_id: str) -> dict:
    plan = plan_peers(consumer_id)
    if plan["blockers"]:
        raise BadRequest(" ".join(plan["blockers"]))
    ctx = _peers_context(consumer_id)
    entries = peer_entries(consumer_id)
    try:
        _write_peers(ctx, entries)
    except ServiceError as exc:
        activity.record("link.failed", f"Could not share the registry with {ctx['consumer']['name']}: {exc}", ctx["consumer"]["id"], False)
        raise BadRequest(str(exc)) from None
    state = {"peers": [item["name"] for item in entries], "count": len(entries)}
    link = _save("peers", HUB, ctx["consumer"]["id"], "active", f"Knows {len(entries)} other service(s).", state)
    activity.record("link.applied", f"{ctx['consumer']['name']} now knows {len(entries)} other service(s).", ctx["consumer"]["id"],
                    detail={"link": link["id"]})
    return link


def check_peers(row) -> dict:
    """Peers change whenever the registry does, so a stale list is rewritten here rather than reported."""
    state = db.loads(row["state"], {})
    try:
        ctx = _peers_context(row["consumer_id"])
        current = services.client_for(ctx["consumer"]).request(*catalog.route(ctx["spec"]["read"]), ok=(200,)) or {}
        entries = peer_entries(row["consumer_id"])
        if _peer_key(current.get("peers") or []) != _peer_key(entries):
            _write_peers(ctx, entries)
            activity.record("link.refreshed", f"Updated {ctx['consumer']['name']}'s list of peers: {len(entries)} service(s).", row["consumer_id"])
    except (BadRequest, NotFound, ServiceError) as exc:
        return _transition(row, "broken", str(exc), state)
    state.update(peers=[item["name"] for item in entries], count=len(entries))
    return _transition(row, "active", f"Knows {len(entries)} other service(s).", state)


def remove_peers(row) -> None:
    consumer = services.row(row["consumer_id"])
    spec = catalog.consumer_spec(_profile(consumer), "registry.peers")
    if spec:
        services.client_for(consumer).request(*catalog.route(spec["configure"]["write"]), {"registry": None, "peers": []})


def drop_peers(service_id: str) -> None:
    """Clear a service's own peer list, before it leaves the registry."""
    row = find("peers", HUB, service_id)
    if row is not None and row["status"] != "removed":
        _quietly(lambda: remove_peers(row))


def refresh_peers() -> None:
    """Rewrite every service's peer list after the registry changes."""
    for link in list_links():
        if link["kind"] == "peers":
            _quietly(lambda: check(link["id"]))


# --- dispatch ----------------------------------------------------------------------------------

def _transition(row, status: str, detail: str, state: dict) -> dict:
    if status != row["status"]:
        activity.record("link.status", f"{_name(row['consumer_id'])} / {_name(row['provider_id'])} ({row['kind']}): {status}. {detail}",
                        row["consumer_id"], status in ("active", "expiring"), detail={"link": row["id"]})
    return _set_status(row, status, detail, state)


def _quietly(func) -> None:
    try:
        func()
    except Exception:
        pass


def plan(kind: str, provider_id: str, consumer_id: str) -> dict:
    if kind == "mcp_tools":
        return plan_mcp(provider_id, consumer_id)
    if kind == "models":
        return plan_models(consumer_id)
    if kind == "flow":
        return plan_flow(provider_id.removeprefix("bp:"), consumer_id)
    if kind == "peers":
        return plan_peers(consumer_id)
    raise BadRequest(f"kind must be one of: {', '.join(KINDS)}.")


def apply(kind: str, provider_id: str, consumer_id: str) -> dict:
    if kind == "mcp_tools":
        return apply_mcp(provider_id, consumer_id)
    if kind == "models":
        return apply_models(consumer_id)
    if kind == "flow":
        return apply_flow(provider_id.removeprefix("bp:"), consumer_id)
    if kind == "peers":
        return apply_peers(consumer_id)
    raise BadRequest(f"kind must be one of: {', '.join(KINDS)}.")


def check(link_id: str) -> dict:
    row = _row(link_id)
    if row["status"] == "removed":
        return _public(row)
    return {"mcp_tools": check_mcp, "models": check_models, "flow": check_flow, "peers": check_peers}[row["kind"]](row)


# Flows depend on their tool links, so those are checked first and a flow's status is never a pass behind.
_CHECK_ORDER = {"mcp_tools": 0, "models": 1, "peers": 2, "flow": 3}


def check_all() -> list[dict]:
    results = []
    for link in sorted(list_links(), key=lambda item: _CHECK_ORDER.get(item["kind"], 9)):
        try:
            results.append(check(link["id"]))
        except Exception as exc:  # one bad link must not stop the others being checked
            results.append({**link, "status": "broken", "detail": f"Check failed: {exc}"})
    return results


def repair(link_id: str) -> dict:
    row = _row(link_id)
    activity.record("link.repair", f"Repairing {_name(row['consumer_id'])} / {_name(row['provider_id'])} ({row['kind']}).", row["consumer_id"])
    return apply(row["kind"], row["provider_id"], row["consumer_id"])


def remove(link_id: str) -> dict:
    row = _row(link_id)
    if row["kind"] == "mcp_tools":
        dependants = [link for link in list_links() if link["kind"] == "flow" and link["consumer_id"] == row["consumer_id"]
                      and row["provider_id"] in (link["state"].get("providers") or {}).values()]
        if dependants:
            raise BadRequest(f"The flow {dependants[0]['state'].get('flow_name')} uses these tools. Remove it first.")
    try:
        {"mcp_tools": remove_mcp, "models": remove_models, "flow": remove_flow, "peers": remove_peers}[row["kind"]](row)
    except (ServiceError, NotFound) as exc:
        activity.record("link.remove_failed", f"Could not fully undo the link: {exc}", row["consumer_id"], False)
        raise BadRequest(f"Could not fully undo the link: {exc}") from None
    activity.record("link.removed", f"Removed {_name(row['consumer_id'])} / {_name(row['provider_id'])} ({row['kind']}).", row["consumer_id"])
    return _set_status(row, "removed", f"Removed by {security.current_user() or 'the hub'} at {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}.")
