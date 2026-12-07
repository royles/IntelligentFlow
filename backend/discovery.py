"""Finding Flow services without typing their URLs.

Three ways in, besides adding a URL by hand:

- `INTELLIGENTFLOW_SERVICES`: a comma-separated list of base URLs, registered at startup.
- Cloudera AI: the applications in this workspace, listed through API v2 with
  `INTELLIGENTFLOW_CAI_API_KEY` (or `CDSW_APIV2_KEY`). Each one whose
  `/.well-known/flow-service.json` or `/api/health` answers is registered.
- Announcements: a service started with `<APP>_HUB_URL` and `<APP>_HUB_KEY` posts its
  public URL to `/api/announce`. The hub checks the key, reads the URL's manifest and
  registers it. Announcements are refused unless `INTELLIGENTFLOW_ANNOUNCE_KEY` is set.
"""

import hmac
import logging
from urllib.parse import urlsplit

from backend import activity, catalog, services
from backend.client import ServiceClient, ServiceError
from backend.errors import BadRequest, Forbidden
from backend.settings import cai_settings, env

log = logging.getLogger("intelligentflow")


def seed_urls() -> list[str]:
    return [item.strip() for item in env("SERVICES").split(",") if item.strip()]


def register_seeds() -> list[dict]:
    """Register every URL in INTELLIGENTFLOW_SERVICES that is not registered yet."""
    added = []
    for url in seed_urls():
        try:
            clean = services.normalise_url(url)
            if services.by_url(clean) is None:
                added.append(services.create({"base_url": clean}, source="environment"))
        except BadRequest as exc:
            log.warning("Ignoring INTELLIGENTFLOW_SERVICES entry %r: %s", url, exc)
    return added


def looks_like_flow_service(base_url: str) -> dict | None:
    """The manifest, or a minimal stand-in when only /api/health answers; None when neither does."""
    client = ServiceClient(base_url)
    try:
        manifest = client.get(catalog.MANIFEST_PATH, auth=False)
        if isinstance(manifest, dict) and str(manifest.get("spec", "")).startswith("flow-service/"):
            return manifest
    except ServiceError:
        pass
    try:
        health = client.get("/api/health", auth=False)
    except ServiceError:
        return None
    if isinstance(health, dict) and health.get("mcp_path"):
        return {"name": "", "health": health}
    return None


def cai_status() -> dict:
    cfg = cai_settings()
    ready = bool(cfg["api_url"] and cfg["domain"] and cfg["api_key"])
    missing = [label for label, value in (("CDSW_API_URL", cfg["api_url"]), ("CDSW_DOMAIN", cfg["domain"]),
                                          ("INTELLIGENTFLOW_CAI_API_KEY", cfg["api_key"])) if not value]
    return {"available": ready, "domain": cfg["domain"], "project_id": cfg["project_id"], "missing": missing}


def _cai_base(api_url: str) -> str:
    parts = urlsplit(api_url)
    return f"{parts.scheme}://{parts.netloc}"


def _cai_applications(cfg: dict, all_projects: bool) -> list[dict]:
    client = ServiceClient(_cai_base(cfg["api_url"]), cfg["api_key"], "Cloudera AI")
    if all_projects or not cfg["project_id"]:
        projects = (client.get("/api/v2/projects?page_size=200") or {}).get("projects") or []
        project_ids = [item.get("id") for item in projects if item.get("id")]
    else:
        project_ids = [cfg["project_id"]]
    apps = []
    for project_id in project_ids:
        try:
            body = client.get(f"/api/v2/projects/{project_id}/applications?page_size=200") or {}
        except ServiceError as exc:
            log.warning("Could not list applications in project %s: %s", project_id, exc)
            continue
        for app in body.get("applications") or []:
            if app.get("subdomain"):
                apps.append({"project_id": project_id, "name": app.get("name") or app["subdomain"], "subdomain": app["subdomain"],
                             "status": str(app.get("status") or "").lower()})
    return apps


def scan_cai(all_projects: bool = False) -> dict:
    """Register every running Cloudera AI application in reach that answers like a Flow service."""
    status = cai_status()
    if not status["available"]:
        raise BadRequest(f"Cloudera AI discovery needs {', '.join(status['missing'])}.")
    cfg = cai_settings()
    try:
        apps = _cai_applications(cfg, all_projects)
    except ServiceError as exc:
        raise BadRequest(str(exc)) from None
    own = env("PUBLIC_URL").rstrip("/")
    found, added, skipped = [], [], []
    for app in apps:
        url = f"{cfg['scheme']}://{app['subdomain']}.{cfg['domain']}"
        if url == own:
            continue
        if app["status"] and "run" not in app["status"]:
            skipped.append({"name": app["name"], "url": url, "reason": f"application is {app['status']}"})
            continue
        manifest = looks_like_flow_service(url)
        if manifest is None:
            skipped.append({"name": app["name"], "url": url, "reason": "no Flow manifest or health endpoint"})
            continue
        found.append(url)
        if services.by_url(url) is None:
            added.append(services.create({"base_url": url, "name": manifest.get("name") or app["name"]}, source="cloudera-ai"))
    activity.record("discovery.cai", f"Scanned {len(apps)} Cloudera AI application(s): {len(added)} added, {len(found)} Flow service(s) found.")
    return {"scanned": len(apps), "found": found, "added": added, "skipped": skipped}


def announce(payload: dict, key: str) -> dict:
    """A service telling the hub where it is. Needs the shared announce key."""
    expected = env("ANNOUNCE_KEY")
    if not expected:
        raise Forbidden("Announcements are turned off. Set INTELLIGENTFLOW_ANNOUNCE_KEY on the hub to accept them.")
    if not key or not hmac.compare_digest(key, expected):
        raise Forbidden("The announce key is wrong.")
    url = services.normalise_url(payload.get("url") or payload.get("base_url"))
    manifest = looks_like_flow_service(url)
    if manifest is None:
        raise BadRequest(f"{url} does not answer like a Flow service: no manifest and no /api/health.")
    existing = services.by_url(url)
    if existing is not None:
        services.probe(existing["id"])
        return {"registered": False, "service_id": existing["id"], "detail": "Already registered; probed again."}
    created = services.create({"base_url": url, "name": manifest.get("name") or payload.get("name") or ""}, source="announced")
    return {"registered": True, "service_id": created["id"], "detail": "Registered. An admin can add a token to let the hub configure it."}
