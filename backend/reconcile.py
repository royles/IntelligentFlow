"""The background loop: probe every service, check every link, and optionally act.

- `INTELLIGENTFLOW_RECONCILE_SECONDS` (default 300, 0 off): how often.
- `INTELLIGENTFLOW_AUTO_CONNECT` (default off): apply ready MCP tool links on its own.
  Model and blueprint recommendations are never applied automatically, because they
  change what a service's users see.
- `INTELLIGENTFLOW_AUTO_PEERS` (default on): tell every service that keeps a list of
  peers about the others. It shares names, URLs and capabilities only, so it is safe to do unasked.
- `INTELLIGENTFLOW_AUTO_REPAIR` (default on): repair links that broke or whose token
  is about to expire, by minting a new token and updating the consumer.
"""

import logging
import threading

from backend import activity, links, planner, services
from backend.errors import BadRequest
from backend.settings import env_flag, reconcile_seconds

log = logging.getLogger("intelligentflow")
_stop = threading.Event()
_thread: threading.Thread | None = None
_lock = threading.Lock()
last_run: dict = {}


def auto_connect() -> bool:
    return env_flag("AUTO_CONNECT", False)


def auto_peers() -> bool:
    return env_flag("AUTO_PEERS", True)


def auto_repair() -> bool:
    return env_flag("AUTO_REPAIR", True)


def run_once() -> dict:
    """One pass. Safe to call from the API while the loop runs; passes never overlap."""
    with _lock:
        probed = services.probe_all()
        checked = links.check_all()
        repaired, connected = [], []
        if auto_repair():
            for link in checked:
                if link["status"] in ("broken", "expiring") and link["kind"] in ("mcp_tools", "peers"):
                    try:
                        repaired.append(links.repair(link["id"])["id"])
                    except BadRequest as exc:
                        log.info("Could not repair link %s: %s", link["id"], exc)
        kinds = ({"mcp_tools"} if auto_connect() else set()) | ({"peers"} if auto_peers() else set())
        if kinds:
            for rec in planner.recommendations()["recommendations"]:
                if rec["kind"] in kinds and rec["ready"]:
                    try:
                        connected.append(links.apply(rec["kind"], rec["provider_id"], rec["consumer_id"])["id"])
                    except BadRequest as exc:
                        log.info("Could not auto-connect %s: %s", rec["key"], exc)
        if repaired or connected:
            activity.record("reconcile", f"Reconcile pass: {len(connected)} link(s) made, {len(repaired)} repaired.")
        last_run.update(services=len(probed), links=len(checked), repaired=repaired, connected=connected,
                        up=sum(1 for s in probed if s["status"] == "up"),
                        broken=sum(1 for item in checked if item["status"] in ("broken", "drifted")))
        from backend import db

        last_run["at"] = db.now_ms()
        return dict(last_run)


def _loop(interval: int) -> None:
    while not _stop.wait(interval):
        try:
            run_once()
        except Exception:
            log.exception("Reconcile pass failed")


def start() -> None:
    global _thread
    interval = reconcile_seconds()
    if not interval or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(interval,), name="intelligentflow-reconcile", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()


def status() -> dict:
    return {"interval_seconds": reconcile_seconds(), "auto_connect": auto_connect(), "auto_peers": auto_peers(), "auto_repair": auto_repair(), "last_run": last_run}
