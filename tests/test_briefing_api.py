"""Authenticated API tests for the workspace Morning Intelligence endpoint."""
import tempfile
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app
except ImportError:
    TestClient = None
    create_app = None


@unittest.skipIf(TestClient is None, "Install requirements-api.txt to run REST API tests")
class WorkspaceBriefingAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app(
            Path(self.temp.name) / "briefing.sqlite3",
            router=None,
            token="briefing-test-token",
        )
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()
        self.headers = {"Authorization": "Bearer briefing-test-token"}
        self.state = self.client.app.state.sovereign

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.temp.cleanup()

    def test_briefing_reads_only_the_requested_workspace_records(self):
        workspaces = self.state.workspaces.list_workspaces()
        workspace = workspaces[0]
        other = workspaces[1]
        tasks = self.state.workspaces.tasks
        tasks.create_mission_job(
            workspace.id, "Queued local task", {"kind": "briefing_test"},
            idempotency_key="briefing-test-one",
        )
        tasks.create_mission_job(
            other.id, "Other workspace private task", {"kind": "briefing_test"},
            idempotency_key="briefing-test-two",
        )

        response = self.client.get(
            f"/api/v1/workspaces/{workspace.id}/briefing",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["workspace_id"], workspace.id)
        self.assertEqual(data["summary"]["missions_total"], 1)
        self.assertEqual(data["recent_missions"][0]["title"], "Queued local task")
        self.assertNotIn("Other workspace private task", repr(data))

    def test_briefing_requires_authentication_and_valid_workspace(self):
        workspace = self.state.workspaces.list_workspaces()[0]
        denied = self.client.get(f"/api/v1/workspaces/{workspace.id}/briefing")
        self.assertEqual(denied.status_code, 401)
        missing = self.client.get(
            "/api/v1/workspaces/not-a-workspace/briefing",
            headers=self.headers,
        )
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()
