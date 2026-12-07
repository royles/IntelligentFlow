"""Recommendations: what should be connected, and why, worked out from what each service offers and needs.

The rules are deterministic, so the same registry always gives the same advice:

- A service that consumes `mcp.tools` (AgentFlow) should use every other service whose
  MCP tools are useful to an agent: grounded answers, charts, queries, other flows.
- A service that needs a model and has none should use the hub's shared model.
- An AgentFlow that can reach the right capabilities can have a blueprint flow made.
- A service that keeps a list of peers (`registry.peers`) should be told about the others,
  so every app, not only AgentFlow, knows what else is in the workspace.
- Advisories point at what stops the hub helping: a service that is down, or one
  with no admin token.

When an LLM is set on the Models page it can re-word the reasons for people
(`explain`), but it never decides what is recommended.
"""

import hashlib
import logging

from backend import blueprints, catalog, db, links, model_settings, models, security, services
from backend.errors import BadRequest

log = logging.getLogger("intelligentflow")
_explained: dict[str, dict[str, str]] = {}


def _label(capability: str) -> str:
    return catalog.CAPABILITIES.get(capability, {}).get("label", capability).lower()


def _dismissed() -> set[str]:
    with db.connection() as conn:
        return {row["key"] for row in conn.execute("SELECT key FROM dismissed")}


def dismiss(key: str) -> None:
    with db.connection() as conn:
        conn.execute("INSERT OR REPLACE INTO dismissed (key, username, created_at) VALUES (?, ?, ?)", (key, security.current_user(), db.now_ms()))


def restore(key: str) -> None:
    with db.connection() as conn:
        conn.execute("DELETE FROM dismissed WHERE key = ?", (key,))


def _linked(kind: str, provider_id: str, consumer_id: str) -> bool:
    row = links.find(kind, provider_id, consumer_id)
    return row is not None and row["status"] != "removed"


def _with_plan(rec: dict) -> dict:
    try:
        plan = links.plan(rec["kind"], rec["provider_id"], rec["consumer_id"])
        rec.update(steps=plan["steps"], warnings=plan["warnings"], blockers=plan["blockers"])
    except BadRequest as exc:
        rec.update(steps=[], warnings=[], blockers=[str(exc)])
    rec["ready"] = not rec["blockers"]
    return rec


def _advisories(rows: list) -> list[dict]:
    found = []
    for row in rows:
        snap = services.snapshot(row["id"])
        profile = snap.get("profile") or {}
        access = snap.get("access") or {}
        if row["status"] == "down":
            found.append({"key": f"advice:down:{row['id']}", "kind": "advice", "service_id": row["id"], "severity": "error",
                          "title": f"{row['name']} is not answering",
                          "reason": f"{row['base_url']}/api/health did not answer. Start the application, or check its URL."})
        elif access.get("auth") and not access.get("admin") and (catalog.consumed(profile) or catalog.provided(profile)):
            found.append({"key": f"advice:token:{row['id']}", "kind": "advice", "service_id": row["id"], "severity": "warning",
                          "title": f"Give the hub an admin token for {row['name']}",
                          "reason": "With an admin API token the hub can list its tools and resources, mint tokens for links, and configure it. "
                                    f"Make one on {row['name']}'s Access page with the api and mcp audiences. ({access.get('detail', '')})"})
    return found


def recommendations(include_dismissed: bool = False) -> dict:
    rows = [row for row in services.rows(enabled_only=True) if row["status"] != "down"]
    dismissed = _dismissed()
    recs = []
    profiles = {row["id"]: services.snapshot(row["id"]).get("profile") or {} for row in rows}

    for consumer in rows:
        if "mcp.tools" not in catalog.consumed(profiles[consumer["id"]]):
            continue
        for provider in rows:
            if provider["id"] == consumer["id"] or not profiles[provider["id"]].get("mcp"):
                continue
            useful = [cap for cap in catalog.provided(profiles[provider["id"]]) if catalog.AGENT_VALUE.get(cap, 0) >= 0.5]
            if not useful or _linked("mcp_tools", provider["id"], consumer["id"]):
                continue
            best = max(catalog.AGENT_VALUE[cap] for cap in useful)
            recs.append({
                "key": f"mcp_tools:{provider['id']}:{consumer['id']}", "kind": "mcp_tools",
                "provider_id": provider["id"], "consumer_id": consumer["id"], "score": round(best, 2), "capabilities": useful,
                "title": f"Let {consumer['name']} use {provider['name']}",
                "reason": f"{consumer['name']}'s agents can call MCP tools, and {provider['name']} offers "
                          f"{', '.join(_label(cap) for cap in useful)}. Register it with a token made just for this link.",
            })

    cfg = model_settings.load()
    if models.configured(cfg, "llm"):
        for row in rows:
            if "llm.models" not in catalog.consumed(profiles[row["id"]]) or _linked("models", links.HUB, row["id"]):
                continue
            current = services.snapshot(row["id"]).get("models", {}).get("llm")
            if current is not None and current.get("provider") in ("", "none"):
                recs.append({
                    "key": f"models:hub:{row['id']}", "kind": "models", "provider_id": links.HUB, "consumer_id": row["id"],
                    "score": 0.9, "capabilities": ["llm.models"], "title": f"Give {row['name']} the shared model",
                    "reason": f"{row['name']} has no LLM, so its answers, plans or judging are switched off. "
                              f"Use the hub's {cfg['llm']['provider']} {cfg['llm']['model']}.",
                })

    for row in rows:
        others = [other["name"] for other in rows if other["id"] != row["id"]]
        if "registry.peers" not in catalog.consumed(profiles[row["id"]]) or not others or _linked("peers", links.HUB, row["id"]):
            continue
        recs.append({
            "key": f"peers:hub:{row['id']}", "kind": "peers", "provider_id": links.HUB, "consumer_id": row["id"],
            "score": 0.85, "capabilities": ["registry.peers"], "title": f"Tell {row['name']} about the other services",
            "reason": f"{row['name']} can keep a list of the other Flow services ({', '.join(sorted(others))}), with what each offers "
                      "and its MCP URL, so its users and agents know what else is available. No tokens are shared.",
        })

    for consumer in rows:
        profile = profiles[consumer["id"]]
        if not profile.get("flows") or "mcp.tools" not in catalog.consumed(profile):
            continue
        for blueprint in blueprints.BLUEPRINTS:
            if _linked("flow", f"bp:{blueprint['id']}", consumer["id"]):
                continue
            chosen = {cap: blueprints.best_provider(cap, consumer["id"]) for cap in blueprint["requires"]}
            if not all(chosen.values()):
                continue
            names = sorted({row["name"] for row in chosen.values()})
            recs.append({
                "key": f"flow:bp:{blueprint['id']}:{consumer['id']}", "kind": "flow", "provider_id": f"bp:{blueprint['id']}",
                "consumer_id": consumer["id"], "score": round(0.6 + 0.05 * len(blueprint["requires"]), 2),
                "capabilities": blueprint["requires"], "blueprint": blueprints.public(blueprint),
                "title": f"Create \"{blueprint['name']}\" in {consumer['name']}",
                "reason": f"{blueprint['summary']} It would use {' and '.join(names)}.",
            })

    for rec in recs:
        rec["consumer"] = links._name(rec["consumer_id"])
        rec["provider"] = links._name(rec["provider_id"])
        rec["dismissed"] = rec["key"] in dismissed
        _with_plan(rec)
    recs = [rec for rec in recs if include_dismissed or not rec["dismissed"]]
    recs.sort(key=lambda rec: (not rec["ready"], -rec["score"], rec["title"]))
    advice = [item for item in _advisories(services.rows(enabled_only=True)) if include_dismissed or item["key"] not in dismissed]
    return {"recommendations": recs, "advice": advice}


def find(key: str) -> dict:
    for rec in recommendations(include_dismissed=True)["recommendations"]:
        if rec["key"] == key:
            return rec
    raise BadRequest("That recommendation no longer applies. It may already be done.")


def explain(recs: list[dict]) -> dict[str, str]:
    """Plain-language reasons from the shared LLM, keyed by recommendation. Empty when no LLM is set."""
    cfg = model_settings.load()
    if not recs or not models.configured(cfg, "llm"):
        return {}
    digest = hashlib.sha256("|".join(sorted(rec["key"] for rec in recs)).encode()).hexdigest()
    if digest in _explained:
        return _explained[digest]
    lines = "\n".join(f"- {rec['key']}: {rec['title']}. {rec['reason']}" for rec in recs[:20])
    prompt = (
        "These are recommended connections between internal AI services. For each key, write one sentence a busy admin would "
        "understand, saying what users gain. Reply with a JSON object mapping each key to its sentence.\n" + lines
    )
    try:
        reasons = models.parse_json(models.generate(cfg, prompt))
        result = {key: str(value)[:400] for key, value in reasons.items() if any(rec["key"] == key for rec in recs)}
    except Exception as exc:  # the explanation is optional; a model problem must not hide the advice
        log.warning("Could not explain recommendations: %s", exc)
        result = {}
    _explained[digest] = result
    return result
