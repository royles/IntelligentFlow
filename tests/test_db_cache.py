"""The in-memory copies of the services and links tables follow every write."""

import os
import tempfile
import unittest

os.environ.setdefault("INTELLIGENTFLOW_DATA_DIR", tempfile.mkdtemp(prefix="intelligentflow-test-"))

from backend import db, links, services


class TableCacheTest(unittest.TestCase):
    def setUp(self):
        self.ids = []

    def tearDown(self):
        with db.connection() as conn:
            for service_id in self.ids:
                conn.execute("DELETE FROM services WHERE id = ?", (service_id,))

    def add(self, name: str) -> str:
        created = services.create({"base_url": f"http://{name}.invalid", "name": name}, probe_now=False)
        self.ids.append(created["id"])
        return created["id"]

    def test_reads_do_not_query_again_until_something_is_written(self):
        service_id = self.add("cached")
        services.rows()
        seen = db.generation()
        for _ in range(5):
            services.row(service_id)
            links.find("peers", links.HUB, service_id)
        self.assertEqual(db.generation(), seen)

    def test_a_write_anywhere_is_seen_by_the_next_read(self):
        service_id = self.add("before")
        self.assertEqual(services.row(service_id)["name"], "before")
        with db.connection() as conn:
            conn.execute("UPDATE services SET name = 'after' WHERE id = ?", (service_id,))
        self.assertEqual(services.row(service_id)["name"], "after")
        self.assertEqual(services.row("AFTER")["id"], service_id)
        with db.connection() as conn:
            conn.execute("DELETE FROM services WHERE id = ?", (service_id,))
        self.assertIsNone(services.by_url("http://before.invalid"))
        self.assertNotIn(service_id, [row["id"] for row in services.rows()])

    def test_a_failed_write_changes_nothing(self):
        seen = db.generation()
        with self.assertRaises(RuntimeError), db.connection() as conn:
            conn.execute("UPDATE services SET name = 'x'")
            raise RuntimeError("stop")
        self.assertEqual(db.generation(), seen)


if __name__ == "__main__":
    unittest.main()
