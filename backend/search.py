"""One search over everything the hub knows: services, capabilities, MCP tools and resources.

Each result says where the thing lives and how to use it, so a person or an agent
can go from "who can chart revenue?" to the exact tool and endpoint in one step.
"""

import re

from backend import catalog, services


def _terms(query: str) -> list[str]:
    return [term for term in re.split(r"[^a-z0-9]+", query.lower()) if len(term) > 1]


def _score(terms: list[str], item: dict) -> float:
    """Each term counts most in the item's own name, less in its description, least in its service's name."""
    if not terms:
        return 1.0
    fields = [(1.0, item.get("label") or item["name"]), (0.7, f"{item['description']} {item.get('text', '')}"), (0.3, item["service"])]
    total = 0.0
    for term in terms:
        total += max((weight for weight, text in fields if term in (text or "").lower()), default=0.0)
    return total / len(terms)


def entries() -> list[dict]:
    """Every searchable item, across all registered services."""
    items = []
    capability_labels = {key: value["label"] for key, value in catalog.CAPABILITIES.items()}
    for row in services.rows():
        svc = services.public(row)
        snap = services.snapshot(row["id"])
        profile = snap.get("profile") or {}
        where = {"service_id": svc["id"], "service": svc["name"], "status": svc["status"]}
        items.append({"type": "service", "id": svc["id"], "name": svc["name"], "description": svc["description"],
                      "text": " ".join([svc["kind"], *svc["provides"], *[capability_labels.get(c, c) for c in svc["provides"]]]),
                      "use": {"url": svc["base_url"], "mcp_url": svc["mcp_url"]}, "open_url": svc["open_url"], **where})
        for item in profile.get("provides") or []:
            cap = item["capability"]
            meta = catalog.CAPABILITIES.get(cap, {})
            items.append({"type": "capability", "id": f"{svc['id']}:{cap}", "name": f"{meta.get('label', cap)} ({svc['name']})", "label": meta.get("label", cap),
                          "description": meta.get("help", ""), "text": f"{cap} {' '.join(item.get('tools') or [])}",
                          "use": {"mcp_url": svc["mcp_url"], "tools": item.get("tools") or []}, **where})
        tools = (snap.get("mcp") or {}).get("tools") or []
        if not tools:
            tools = [{"name": name, "description": ""} for item in profile.get("provides") or [] for name in item.get("tools") or []]
        seen = set()
        for tool in tools:
            if tool["name"] in seen:
                continue
            seen.add(tool["name"])
            items.append({"type": "tool", "id": f"{svc['id']}:{tool['name']}", "name": tool["name"],
                          "description": (tool.get("description") or "")[:400], "text": " ".join(tool.get("parameters") or []),
                          "use": {"mcp_url": svc["mcp_url"], "tool": tool["name"], "parameters": tool.get("parameters") or []}, **where})
        kinds = {spec.get("key") or spec.get("kind"): spec.get("kind") for spec in profile.get("resources") or []}
        for kind, resources in (snap.get("resources") or {}).items():
            for resource in resources:
                items.append({"type": "resource", "id": f"{svc['id']}:{kind}:{resource['id']}", "name": resource["name"] or resource["id"],
                              "description": resource.get("description", ""), "text": kind.replace("_", " "),
                              "use": {"kind": kind, "resource_id": resource["id"], "mcp_url": svc["mcp_url"]},
                              "open_url": catalog.ui_link(row["base_url"], profile, f"resource:{kinds.get(kind, kind)}", id=resource["id"]),
                              **where})
    return items


def search(query: str = "", types: str = "", limit: int = 50) -> dict:
    terms = _terms(query)
    wanted = {item.strip() for item in types.split(",") if item.strip()}
    scored = []
    for item in entries():
        if wanted and item["type"] not in wanted:
            continue
        score = _score(terms, item)
        if score > 0:
            boost = 0.05 if item["status"] == "up" else 0
            scored.append((score + boost, item))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["type"], pair[1]["name"].lower()))
    limit = max(1, min(int(limit), 500))
    results = [{**item, "score": round(score, 3)} for score, item in scored[:limit]]
    for item in results:
        item.pop("text", None)
        item.pop("label", None)
    return {"query": query, "total": len(scored), "results": results}
