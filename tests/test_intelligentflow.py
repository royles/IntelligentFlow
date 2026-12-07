"""The catalog and search rules, and the whole hub over HTTP and MCP against fake DocFlow, ChartFlow and AgentFlow apps."""

import os
import tempfile
import unittest
from unittest import mock

os.environ["INTELLIGENTFLOW_DATA_DIR"] = tempfile.mkdtemp(prefix="intelligentflow-test-")
os.environ["INTELLIGENTFLOW_AUTH"] = "on"
os.environ["INTELLIGENTFLOW_RECONCILE_SECONDS"] = "0"
os.environ["INTELLIGENTFLOW_ANNOUNCE_KEY"] = "announce-secret"
os.environ.pop("INTELLIGENTFLOW_SERVICES", None)

import httpx

from backend import catalog, links, search, services
from backend.client import call_mcp, describe_mcp
from backend.errors import BadRequest
from backend.security import store
from tests.fakes import FakeService
from tests.helpers import shared_app_server

PASSWORD = "correct horse battery"


def make_user(name: str, roles: list[str]) -> None:
    if store.get_user(name) is None:
        store.create_user(name, PASSWORD, roles)


def live(fake: FakeService) -> list[dict]:
    return [token for token in fake.tokens.values() if not token["revoked"]]


def login(base: str, name: str) -> httpx.Client:
    client = httpx.Client(base_url=base, timeout=60)
    reply = client.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    client.headers["X-CSRF-Token"] = reply.json()["csrf"]
    return client


class CatalogTests(unittest.TestCase):
    def test_routes_fill_in_ids(self):
        self.assertEqual(catalog.route("PATCH /api/mcp-servers/{id}", id="srv 1"), ("PATCH", "/api/mcp-servers/srv%201"))

    def test_kind_comes_from_manifest_then_names(self):
        self.assertEqual(catalog.kind_of({"kind": "DocFlow"}, "", ""), "docflow")
        self.assertEqual(catalog.kind_of(None, "Chart Flow", ""), "chartflow")
        self.assertEqual(catalog.kind_of(None, "Something", "Other"), "unknown")

    def test_inference_reads_tool_names_and_routes(self):
        tools = [{"name": "render_chart", "description": "Draw a bar chart."}, {"name": "run_sql", "description": "Run a SQL query."},
                 {"name": "search_documents", "description": "Semantic search over passages."}]
        profile = catalog.infer(tools, {"/api/mcp-servers": ["get", "post"], "/api/models": ["get", "put"]}, "Mystery")
        provided = catalog.provided(profile)
        for capability in ("chart.render", "data.query", "knowledge.search"):
            self.assertIn(capability, provided)
        self.assertEqual(catalog.consumed(profile), ["mcp.tools", "llm.models"])
        self.assertEqual(profile["source"], "inferred")

    def test_manifest_ignores_malformed_entries(self):
        profile = catalog.from_manifest({"spec": "flow-service/1", "kind": "x", "provides": [{"capability": "chart.render"}, "junk", {}],
                                         "resources": [{"kind": "k"}]})
        self.assertEqual(catalog.provided(profile), ["chart.render"])
        self.assertEqual(profile["resources"], [])

    def test_capabilities_are_listed_in_taxonomy_order(self):
        profile = {"provides": [{"capability": "feedback.rate"}, {"capability": "knowledge.search"}]}
        self.assertEqual(catalog.provided(profile), ["knowledge.search", "feedback.rate"])

    def test_service_urls_are_normalised(self):
        self.assertEqual(services.normalise_url("https://docflow.example.com/mcp/"), "https://docflow.example.com")
        with self.assertRaises(BadRequest):
            services.normalise_url("ftp://example.com")
        with self.assertRaises(BadRequest):
            services.normalise_url("https://example.com/?x=1")

    def test_ui_links_stay_on_the_services_own_url(self):
        profile = catalog.from_manifest({"spec": "flow-service/1", "kind": "docflow",
                                         "ui": {"models": "https://elsewhere.example/x", "access": "//evil.example", "peers": "/#/agents",
                                                "resources": {"knowledge_base": "javascript:alert(1)"}}})
        base = "https://docflow.example.com"
        self.assertEqual(catalog.ui_link(base, profile, "peers"), f"{base}/#/agents")
        self.assertEqual(catalog.ui_link(base, profile, "models"), f"{base}/#/models")
        self.assertEqual(catalog.ui_link(base, profile, "access"), f"{base}/#/access")
        self.assertEqual(catalog.ui_link(base, profile, "resource:knowledge_base", id="kb 1"), f"{base}/#/kb/kb%201")
        self.assertEqual(catalog.ui_link(base, {}, "home"), f"{base}/")
        self.assertEqual(catalog.ui_link(base, {}, "models"), "")
        self.assertEqual(catalog.ui_link(base, profile, "resource:knowledge_base"), "")

    def test_search_prefers_an_items_own_name(self):
        item = lambda name, service: {"name": name, "description": "", "service": service}
        own = search._score(["chart"], item("render_chart", "ChartFlow"))
        borrowed = search._score(["chart"], item("rate_answer", "ChartFlow"))
        self.assertGreater(own, borrowed)
        self.assertGreater(borrowed, 0)


class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = shared_app_server()
        cls.base = cls.hub.url
        make_user("boss", ["admin", "ux", "api", "mcp"])
        make_user("viewer", ["ux", "api", "mcp"])
        cls.admin = login(cls.base, "boss")
        cls.viewer = login(cls.base, "viewer")
        cls.doc = FakeService("docflow")
        cls.chart = FakeService("chartflow")
        cls.agent = FakeService("agentflow")
        cls.ids = {}
        for fake in (cls.doc, cls.chart, cls.agent):
            reply = cls.admin.post("/api/services", json={"base_url": fake.url, "token": fake.admin_token})
            assert reply.status_code == 201, reply.text
            cls.ids[fake.kind] = reply.json()["id"]

    @classmethod
    def tearDownClass(cls):
        for fake in (cls.doc, cls.chart, cls.agent):
            fake.stop()
        cls.admin.close()
        cls.viewer.close()

    def recs(self) -> dict:
        reply = self.admin.get("/api/recommendations")
        self.assertEqual(reply.status_code, 200, reply.text)
        return {rec["key"]: rec for rec in reply.json()["recommendations"]}

    def mcp_key(self, provider: str) -> str:
        return f"mcp_tools:{self.ids[provider]}:{self.ids['agentflow']}"

    def link_for(self, kind: str, provider_id: str, consumer: str = "agentflow") -> dict | None:
        found = [link for link in self.admin.get("/api/links").json()["links"]
                 if link["kind"] == kind and link["provider_id"] == provider_id and link["consumer_id"] == self.ids[consumer]]
        return found[0] if found else None

    def remove_all_links(self) -> None:
        for kind in ("flow", "models", "mcp_tools", "peers"):
            for link in self.admin.get("/api/links").json()["links"]:
                if link["kind"] == kind:
                    self.assertEqual(self.admin.delete(f"/api/links/{link['id']}").status_code, 200)

    def tearDown(self):
        self.agent.test_reply, self.agent.test_delay = None, 0.0
        self.remove_all_links()

    def test_services_are_named_and_profiled_from_their_manifests(self):
        found = {svc["kind"]: svc for svc in self.admin.get("/api/services").json()["services"]}
        self.assertEqual(found["docflow"]["name"], "DocFlow")
        self.assertEqual(found["docflow"]["status"], "up")
        self.assertEqual(found["docflow"]["profile_source"], "manifest")
        self.assertTrue(found["agentflow"]["access"]["admin"])
        self.assertIn("mcp.tools", found["agentflow"]["consumes"])
        self.assertEqual(found["docflow"]["resource_counts"], {"knowledge_bases": 1})
        self.assertEqual(found["chartflow"]["tool_count"], 9)
        detail = self.admin.get(f"/api/services/{self.ids['docflow']}").json()
        self.assertNotIn(self.doc.admin_token, str(detail))
        self.assertEqual(found["docflow"]["open_url"], f"{self.doc.url}/")
        self.assertEqual(found["agentflow"]["ui"]["mcp_servers"], f"{self.agent.url}/#/tools")
        (kb,) = detail["snapshot"]["resources"]["knowledge_bases"]
        self.assertEqual(kb["open_url"], f"{self.doc.url}/#/kb/{kb['id']}")

    def test_inspect_without_a_token_reads_only_public_details(self):
        snap = self.admin.post("/api/services/inspect", json={"base_url": self.chart.url}).json()
        self.assertEqual(snap["profile"]["name"], "ChartFlow")
        self.assertFalse(snap["access"]["valid"])
        self.assertEqual(snap["mcp"], {})
        self.assertIn("chart.render", catalog.provided(snap["profile"]))

    def test_a_non_admin_token_is_read_only(self):
        snap = self.admin.post("/api/services/inspect", json={"base_url": self.agent.url, "token": self.agent.user_token}).json()
        self.assertTrue(snap["access"]["valid"])
        self.assertFalse(snap["access"]["admin"])

    def test_viewers_can_look_but_not_change(self):
        self.assertEqual(self.viewer.get("/api/services").status_code, 200)
        self.assertEqual(self.viewer.get("/api/recommendations").status_code, 200)
        self.assertEqual(self.viewer.post("/api/services", json={"base_url": "http://example.com"}).status_code, 403)
        self.assertEqual(self.viewer.post("/api/links", json={"key": self.mcp_key("docflow")}).status_code, 403)

    def test_recommendations_rank_agentflow_using_docflow_and_chartflow_first(self):
        recs = list(self.recs().values())
        self.assertEqual([rec["key"] for rec in recs[:2]], [self.mcp_key("docflow"), self.mcp_key("chartflow")])
        self.assertTrue(all(rec["ready"] for rec in recs[:2]))
        self.assertIn(f"flow:bp:insight_analyst:{self.ids['agentflow']}", self.recs())

    def test_a_plan_changes_nothing(self):
        reply = self.admin.post("/api/links/plan", json={"key": self.mcp_key("docflow")})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual([step["id"] for step in reply.json()["steps"]], ["mint_token", "register", "test"])
        self.assertEqual(self.agent.servers, {})
        self.assertEqual(live(self.doc), [])

    def test_linking_registers_a_tested_mcp_server_with_its_own_token(self):
        reply = self.admin.post("/api/links", json={"key": self.mcp_key("docflow")})
        self.assertEqual(reply.status_code, 201, reply.text)
        link = reply.json()
        self.assertEqual(link["status"], "active")
        self.assertIn("ask_knowledge_base", link["state"]["tools"])
        (server,) = self.agent.servers.values()
        self.assertEqual(server["url"], f"{self.doc.url}/mcp")
        (token,) = live(self.doc)
        self.assertEqual(server["headers"]["Authorization"], f"Bearer {token['token']}")
        self.assertEqual(token["audience"], ["mcp"])
        self.assertNotIn(token["token"], str(link))
        self.assertNotIn(self.mcp_key("docflow"), self.recs())
        self.assertEqual(link["open_url"], f"{self.agent.url}/#/tools")
        self.assertIn("AgentFlow", link["open_label"])
        applied = [e for e in self.admin.get("/api/activity").json()["events"] if e["kind"] == "link.applied" and e["detail"].get("link") == link["id"]]
        self.assertEqual(applied[0]["open_url"], link["open_url"])

        again = self.admin.post("/api/links", json={"key": self.mcp_key("docflow")})
        self.assertEqual(again.status_code, 400)

        self.assertEqual(self.admin.delete(f"/api/links/{link['id']}").status_code, 200)
        self.assertEqual(self.agent.servers, {})
        self.assertTrue(token["revoked"])
        self.assertIn(self.mcp_key("docflow"), self.recs())

    def test_a_revoked_token_is_noticed_and_repaired(self):
        link = self.admin.post("/api/links", json={"key": self.mcp_key("chartflow")}).json()
        (old,) = live(self.chart)
        old["revoked"] = True
        checked = self.admin.post(f"/api/links/{link['id']}/check").json()
        self.assertEqual(checked["status"], "broken")
        self.assertIn("revoked", checked["detail"])
        repaired = self.admin.post(f"/api/links/{link['id']}/repair")
        self.assertEqual(repaired.status_code, 200, repaired.text)
        self.assertEqual(repaired.json()["status"], "active")
        fresh = live(self.chart)
        self.assertEqual(len(fresh), 1)
        self.assertEqual(len(self.agent.servers), 1)
        (server,) = self.agent.servers.values()
        self.assertEqual(server["headers"]["Authorization"], f"Bearer {fresh[0]['token']}")

    def test_reconcile_repairs_a_deleted_server_entry(self):
        link = self.admin.post("/api/links", json={"key": self.mcp_key("docflow")}).json()
        self.agent.servers.clear()
        result = self.admin.post("/api/reconcile")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn(link["id"], result.json()["repaired"])
        self.assertEqual(len(self.agent.servers), 1)
        self.assertEqual(self.admin.get(f"/api/links/{link['id']}").json()["status"], "active")

    def repairs_logged(self) -> int:
        return sum(1 for event in self.admin.get("/api/activity", params={"limit": 500}).json()["events"] if event["kind"] == "link.repair")

    def test_an_unreachable_provider_is_checked_again_not_repaired(self):
        flow_link = self.admin.post("/api/links", json={"key": f"flow:bp:insight_analyst:{self.ids['agentflow']}"}).json()
        doc_link = self.link_for("mcp_tools", self.ids["docflow"])
        tokens = [token["id"] for token in live(self.doc)]
        repairs = self.repairs_logged()
        self.agent.test_reply = {"ok": False, "detail": "MCP server DocFlow did not answer within 30s (ReadTimeout)."}
        for _ in range(2):
            result = self.admin.post("/api/reconcile").json()
            self.assertEqual(result["repaired"], [])
        broken = self.admin.get(f"/api/links/{doc_link['id']}").json()
        self.assertEqual(broken["status"], "broken")
        self.assertFalse(broken["state"]["repairable"])
        self.assertIn("did not answer", broken["detail"])
        self.assertIn(f"The hub reaches DocFlow at {self.doc.url}", broken["detail"])
        self.assertEqual([token["id"] for token in live(self.doc)], tokens)
        self.assertEqual(self.repairs_logged(), repairs)
        flow = self.admin.get(f"/api/links/{flow_link['id']}").json()
        self.assertEqual(flow["status"], "broken")
        self.assertIn("Waiting for the AgentFlow / ", flow["detail"])

        self.agent.test_reply = None
        self.admin.post("/api/reconcile")
        statuses = {link["kind"]: link["status"] for link in self.admin.get("/api/links").json()["links"] if link["kind"] in ("flow", "mcp_tools")}
        self.assertEqual(statuses, {"flow": "active", "mcp_tools": "active"})

    def test_a_failed_repair_leaves_the_entry_with_a_working_token(self):
        link = self.admin.post("/api/links", json={"key": self.mcp_key("chartflow")}).json()
        (old,) = live(self.chart)
        self.agent.test_reply = {"ok": False, "detail": "MCP server ChartFlow failed: MCPError: Server returned an error response"}
        self.assertEqual(self.admin.post(f"/api/links/{link['id']}/repair").status_code, 400)
        (server,) = self.agent.servers.values()
        (current,) = live(self.chart)
        self.assertNotEqual(current["id"], old["id"])
        self.assertTrue(old["revoked"])
        self.assertEqual(server["headers"]["Authorization"], f"Bearer {current['token']}")
        after = self.admin.get(f"/api/links/{link['id']}").json()
        self.assertEqual((after["status"], after["state"]["token_id"]), ("broken", current["id"]))
        self.assertTrue(after["state"]["repairable"])

        self.agent.test_reply = None
        self.assertEqual(self.admin.post(f"/api/links/{link['id']}/check").json()["status"], "active")

    def test_a_consumer_too_slow_to_test_is_reported_as_unreachable(self):
        link = self.admin.post("/api/links", json={"key": self.mcp_key("docflow")}).json()
        self.agent.test_delay = 1.5
        with mock.patch.object(links, "_test_timeout", lambda: 0.5):
            checked = self.admin.post(f"/api/links/{link['id']}/check").json()
        self.assertEqual(checked["status"], "broken")
        self.assertIn("did not finish testing DocFlow's MCP endpoint", checked["detail"])
        self.assertIn("the connection from AgentFlow is what fails", checked["detail"])
        self.assertFalse(checked["state"]["repairable"])

    def test_a_blueprint_flow_links_its_tools_first(self):
        key = f"flow:bp:insight_analyst:{self.ids['agentflow']}"
        reply = self.admin.post("/api/links", json={"key": key})
        self.assertEqual(reply.status_code, 201, reply.text)
        flow_link = reply.json()
        (flow,) = self.agent.flows.values()
        refs = {ref for node in flow["spec"]["nodes"] for ref in (node.get("data") or {}).get("tools") or []}
        self.assertEqual(refs, {f"mcp:{server_id}" for server_id in self.agent.servers})
        self.assertEqual(len(self.agent.servers), 2)

        doc_link = self.link_for("mcp_tools", self.ids["docflow"])
        refused = self.admin.delete(f"/api/links/{doc_link['id']}")
        self.assertEqual(refused.status_code, 400)

        self.agent.flows.clear()
        self.assertEqual(self.admin.post(f"/api/links/{flow_link['id']}/check").json()["status"], "broken")

    def test_apply_ready_skips_blueprints_unless_asked(self):
        reply = self.admin.post("/api/links/apply-ready", json={})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(sorted(link["kind"] for link in reply.json()["applied"]), ["mcp_tools", "mcp_tools", "peers", "peers", "peers"])
        self.assertEqual(self.agent.flows, {})

    def test_the_shared_model_is_pushed_tested_and_undone(self):
        saved = self.admin.put("/api/models", json={"openai": {"base_url": "https://llm.example.com/v1", "api_key": "sk-test"},
                                                    "llm": {"provider": "openai", "model": "gpt-test"}})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.admin.post(f"/api/services/{self.ids['chartflow']}/probe")
        key = f"models:hub:{self.ids['chartflow']}"
        self.assertIn(key, self.recs())
        link = self.admin.post("/api/links", json={"key": key}).json()
        self.assertEqual(link["status"], "active", link)
        self.assertEqual(self.chart.models["llm"]["model"], "gpt-test")
        self.assertNotIn("sk-test", str(link))

        self.chart.models["llm"]["model"] = "something-else"
        self.assertEqual(self.admin.post(f"/api/links/{link['id']}/check").json()["status"], "drifted")

        self.admin.delete(f"/api/links/{link['id']}")
        self.assertEqual(self.chart.models["llm"]["provider"], "none")
        self.admin.put("/api/models", json={"llm": {"provider": "none", "model": ""}})

    def test_search_finds_tools_and_resources_across_services(self):
        reply = self.viewer.get("/api/search", params={"q": "hr policies"}).json()
        self.assertEqual(reply["results"][0]["name"], "HR policies")
        self.assertEqual(reply["results"][0]["use"]["mcp_url"], f"{self.doc.url}/mcp")
        self.assertTrue(reply["results"][0]["open_url"].startswith(f"{self.doc.url}/#/kb/"))
        tools = self.viewer.get("/api/search", params={"q": "chart", "types": "tool"}).json()["results"]
        self.assertTrue(tools and all(item["type"] == "tool" for item in tools))
        self.assertIn("render_chart", [item["name"] for item in tools])

    def test_discovery_documents_are_public(self):
        anonymous = self.enterContext(httpx.Client(base_url=self.base, timeout=30))
        manifest = anonymous.get("/.well-known/flow-service.json").json()
        self.assertEqual(manifest["kind"], "intelligentflow")
        directory = anonymous.get("/.well-known/flow-directory.json").json()
        names = {svc["name"] for svc in directory["services"]}
        self.assertTrue({"DocFlow", "ChartFlow", "AgentFlow"} <= names)
        self.assertNotIn(self.doc.admin_token, str(directory))
        self.assertEqual(anonymous.get("/api/services").status_code, 401)

    def test_announcements_need_the_key(self):
        extra = FakeService("chartflow")
        try:
            anonymous = self.enterContext(httpx.Client(base_url=self.base, timeout=30))
            self.assertEqual(anonymous.post("/api/announce", json={"url": extra.url}, headers={"X-Announce-Key": "wrong"}).status_code, 403)
            reply = anonymous.post("/api/announce", json={"url": extra.url}, headers={"X-Announce-Key": "announce-secret"})
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertTrue(reply.json()["registered"])
            svc = self.admin.get(f"/api/services/{reply.json()['service_id']}").json()
            self.assertEqual((svc["name"], svc["source"]), ("ChartFlow", "announced"))
            self.assertEqual(self.admin.delete(f"/api/services/{svc['id']}").status_code, 204)
        finally:
            extra.stop()

    def test_a_failed_link_is_rolled_back(self):
        strict = FakeService("agentflow", allow_private=False)
        try:
            created = self.admin.post("/api/services", json={"base_url": strict.url, "token": strict.admin_token, "name": "Strict AgentFlow"}).json()
            key = f"mcp_tools:{self.ids['docflow']}:{created['id']}"
            rec = self.recs()[key]
            self.assertTrue(any("ALLOW_PRIVATE_URLS" in text for text in rec["warnings"]))
            before = set(self.doc.tokens)
            reply = self.admin.post("/api/links", json={"key": key})
            self.assertEqual(reply.status_code, 400)
            self.assertEqual(strict.servers, {})
            self.assertTrue(all(self.doc.tokens[t]["revoked"] for t in set(self.doc.tokens) - before))
            self.assertEqual(self.admin.delete(f"/api/services/{created['id']}").status_code, 204)
        finally:
            strict.stop()

    def test_hub_mcp_tools(self):
        token = self.admin.post("/api/auth/tokens", json={"audience": ["mcp"], "days": 1, "name": "test"}).json()["token"]
        info = describe_mcp(f"{self.base}/mcp", token)
        names = {tool["name"] for tool in info["tools"]}
        self.assertTrue({"search_catalog", "list_recommendations", "apply_recommendation"} <= names)
        found = call_mcp(f"{self.base}/mcp", token, "search_catalog", {"query": "grounded answers"})
        self.assertIn("DocFlow", found)
        applied = call_mcp(f"{self.base}/mcp", token, "apply_recommendation", {"key": self.mcp_key("docflow")})
        self.assertIn("active", applied)
        self.assertEqual(len(self.agent.servers), 1)

    def test_topology_shows_links_and_suggestions(self):
        self.admin.post("/api/links", json={"key": self.mcp_key("docflow")})
        topo = self.admin.get("/api/topology").json()
        edges = {(edge["source"], edge["target"], edge["planned"]) for edge in topo["edges"]}
        self.assertIn((self.ids["docflow"], self.ids["agentflow"], False), edges)
        self.assertIn((self.ids["chartflow"], self.ids["agentflow"], True), edges)

    def test_every_service_is_told_about_the_others(self):
        recs = self.recs()
        for kind in ("docflow", "chartflow", "agentflow"):
            self.assertTrue(recs[f"peers:hub:{self.ids[kind]}"]["ready"])
        reply = self.admin.post("/api/links/apply-ready", json={})
        self.assertEqual(reply.status_code, 200, reply.text)
        names = {fake.kind: sorted(peer["name"] for peer in fake.peers["peers"]) for fake in (self.doc, self.chart, self.agent)}
        self.assertEqual(names["docflow"], ["AgentFlow", "ChartFlow"])
        self.assertEqual(names["agentflow"], ["ChartFlow", "DocFlow"])
        chart = next(peer for peer in self.doc.peers["peers"] if peer["name"] == "ChartFlow")
        self.assertEqual(chart["mcp_url"], f"{self.chart.url}/mcp")
        self.assertIn("chart.render", chart["provides"])
        self.assertNotIn("token", str(self.doc.peers).lower())

    def test_peer_lists_follow_the_registry(self):
        for kind in ("docflow", "agentflow"):
            self.admin.post("/api/links", json={"key": f"peers:hub:{self.ids[kind]}"})
        extra = FakeService("docflow")
        try:
            added = self.admin.post("/api/services", json={"base_url": extra.url, "token": extra.admin_token, "name": "Policies"}).json()
            self.assertIn("Policies", [peer["name"] for peer in self.agent.peers["peers"]])
            self.admin.post("/api/links", json={"key": f"peers:hub:{added['id']}"})
            self.assertEqual(len(extra.peers["peers"]), 3)
            self.assertEqual(self.admin.delete(f"/api/services/{added['id']}").status_code, 204)
            self.assertNotIn("Policies", [peer["name"] for peer in self.agent.peers["peers"]])
            self.assertEqual(extra.peers["peers"], [])
        finally:
            extra.stop()
        self.agent.peers = {"registry": None, "peers": []}
        link = self.link_for("peers", "hub")
        self.assertEqual(self.admin.post(f"/api/links/{link['id']}/check").json()["status"], "active")
        self.assertEqual(len(self.agent.peers["peers"]), 2)

    def test_reconcile_shares_the_registry_by_itself(self):
        result = self.admin.post("/api/reconcile").json()
        self.assertEqual(len(result["connected"]), 3)
        self.assertEqual(len(self.chart.peers["peers"]), 2)

    def test_a_service_with_links_cannot_be_removed(self):
        self.admin.post("/api/links", json={"key": self.mcp_key("docflow")})
        self.assertEqual(self.admin.delete(f"/api/services/{self.ids['docflow']}").status_code, 400)


if __name__ == "__main__":
    unittest.main()
