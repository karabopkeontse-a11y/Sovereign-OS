import tempfile
import unittest
from pathlib import Path

from sovereign_core.local_tool_requests import LocalToolIntegrationRequests


class LocalToolIntegrationRequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = LocalToolIntegrationRequests(Path(self.temp.name) / "requests.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_requests_are_durable_workspace_scoped_and_never_enable_execution(self):
        request = self.store.create(
            workspace_id="workspace-a",
            candidate_id="local.unknown.1",
            candidate_name="Unknown Studio",
            requested_workflow="Use this app to edit uploaded images.",
        )
        self.assertEqual(request["status"], "pending_review")
        self.assertEqual(self.store.list_for_workspace("workspace-a"), [request])
        self.assertEqual(self.store.list_for_workspace("workspace-b"), [])
        self.assertNotIn("path", request)
        self.assertNotIn("permissions", request)

    def test_duplicate_pending_request_is_idempotent(self):
        args = dict(
            workspace_id="workspace-a", candidate_id="local.unknown.1",
            candidate_name="Unknown Studio",
            requested_workflow="Use this app to edit uploaded images.",
        )
        first = self.store.create(**args)
        second = self.store.create(**args)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.store.list_for_workspace("workspace-a")), 1)

    def test_rejects_empty_or_short_workflow(self):
        with self.assertRaises(ValueError):
            self.store.create(
                workspace_id="workspace-a", candidate_id="local.unknown.1",
                candidate_name="Unknown Studio", requested_workflow="edit",
            )


if __name__ == "__main__":
    unittest.main()
