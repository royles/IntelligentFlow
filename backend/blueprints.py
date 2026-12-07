"""Blueprints: flows that combine what several services offer, ready to create in an AgentFlow.

A blueprint names the capabilities it needs, not the services. When one is applied
the hub picks a service for each capability (preferring one already linked and up),
links it to the AgentFlow, and creates the flow with those MCP servers as tools.
"""

from backend import catalog, services


def _agent(node_id: str, name: str, role: str, instructions: str, tools: list[str]) -> dict:
    return {"id": node_id, "type": "agent", "data": {"name": name, "role": role, "instructions": instructions, "tools": tools}}


_IO = [{"id": "input", "type": "input", "data": {"label": "Request"}}, {"id": "output", "type": "output", "data": {"label": "Answer"}}]


def _edges(*pairs) -> list[dict]:
    return [{"source": a, "target": b, "label": ""} for a, b in pairs]


BLUEPRINTS = [
    {
        "id": "insight_analyst",
        "name": "Insight analyst",
        "pattern": "Single agent, two services",
        "summary": "One agent that answers business questions with facts from your documents and charts from your data, side by side.",
        "requires": ["knowledge.answer", "chart.render"],
        "goal": "Answer the user's business question with grounded facts from the knowledge bases and a chart from the data, and say where each came from.",
        "nodes": lambda t: [_agent(
            "analyst", "Analyst", "Answers with documents and data",
            "First find what the documents say: list the knowledge bases and ask the most relevant one. Then, if the question involves "
            "numbers, trends or comparisons, list the data sources and ask for a chart. Combine both into a short answer. Cite the "
            "knowledge base and data source you used, and say plainly when either had nothing relevant.",
            [t["knowledge.answer"], t["chart.render"]],
        )],
        "edges": _edges(("input", "analyst"), ("analyst", "output")),
    },
    {
        "id": "research_report",
        "name": "Research and report",
        "pattern": "Sequential pipeline",
        "summary": "A researcher reads the knowledge bases, a data analyst charts the figures, and a writer turns both into a short report.",
        "requires": ["knowledge.answer", "chart.render"],
        "goal": "Produce a short, accurate report that answers the request, backed by the documents and the data.",
        "nodes": lambda t: [
            _agent("research", "Researcher", "Finds what the documents say",
                   "List the knowledge bases, pick the relevant ones and ask them. Return the key facts with the knowledge base each came from. "
                   "Do not write the report.", [t["knowledge.answer"]]),
            _agent("data", "Data analyst", "Charts the figures",
                   "Using the researcher's facts and the request, find the data that measures them and ask for one or two charts. "
                   "Return what each chart shows and its interaction id.", [t["chart.render"]]),
            _agent("writer", "Writer", "Writes the report",
                   "Write a short report: a one-line answer, the supporting facts with sources, and what the charts show. "
                   "Use only what the researcher and analyst found.", []),
        ],
        "edges": _edges(("input", "research"), ("research", "data"), ("data", "writer"), ("writer", "output")),
    },
    {
        "id": "document_assistant",
        "name": "Document assistant",
        "pattern": "Single agent",
        "summary": "An agent that answers from your knowledge bases and says which one it used.",
        "requires": ["knowledge.answer"],
        "goal": "Answer the user's question accurately from the knowledge bases, citing the source.",
        "nodes": lambda t: [_agent(
            "assistant", "Document assistant", "Answers from the knowledge bases",
            "List the knowledge bases, pick the one that fits the question and ask it. Answer briefly and name the knowledge base. "
            "If none has the answer, say so rather than guessing.", [t["knowledge.answer"]],
        )],
        "edges": _edges(("input", "assistant"), ("assistant", "output")),
    },
    {
        "id": "data_analyst",
        "name": "Data analyst",
        "pattern": "Single agent",
        "summary": "An agent that explores your data sources and answers with a chart.",
        "requires": ["chart.render"],
        "goal": "Answer the user's data question with the right chart and a one-paragraph explanation.",
        "nodes": lambda t: [_agent(
            "analyst", "Data analyst", "Answers with charts",
            "List the data sources, pick the one that fits and ask for a chart that answers the question. Explain what it shows in "
            "one paragraph and mention the data source.", [t["chart.render"]],
        )],
        "edges": _edges(("input", "analyst"), ("analyst", "output")),
    },
]

_BY_ID = {item["id"]: item for item in BLUEPRINTS}


def public(item: dict) -> dict:
    return {key: item[key] for key in ("id", "name", "pattern", "summary", "requires", "goal")}


def list_blueprints() -> list[dict]:
    return [public(item) for item in BLUEPRINTS]


def get(blueprint_id: str) -> dict | None:
    return _BY_ID.get(blueprint_id)


def providers_of(capability: str, exclude: str = "") -> list:
    return [row for row in services.rows(enabled_only=True)
            if row["id"] != exclude and capability in catalog.provided(services.snapshot(row["id"]).get("profile") or {})]


def best_provider(capability: str, consumer_id: str):
    """A service offering `capability`: one already linked to the consumer first, then one that is up."""
    from backend import links

    candidates = providers_of(capability, exclude=consumer_id)
    if not candidates:
        return None

    def rank(row):
        link = links.find("mcp_tools", row["id"], consumer_id)
        linked = link is not None and link["status"] in ("active", "expiring")
        return (not linked, row["status"] != "up", row["name"].lower())

    return sorted(candidates, key=rank)[0]


def build(blueprint: dict, servers: dict[str, str], provider_names: dict[str, str]) -> dict:
    """The flow document for AgentFlow's `POST /api/flows`, with `mcp:<server id>` tool refs."""
    tools = {capability: f"mcp:{server_id}" for capability, server_id in servers.items()}
    used = ", ".join(sorted(set(provider_names.values())))
    return {
        "name": blueprint["name"],
        "description": f"{blueprint['summary']} Uses {used}. Created by IntelligentFlow.",
        "goal": blueprint["goal"],
        "spec": {"goal": blueprint["goal"], "nodes": _IO + blueprint["nodes"](tools), "edges": blueprint["edges"]},
        "visibility": "public",
    }
