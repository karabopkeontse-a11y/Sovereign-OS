import tempfile
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "Install requirements-api.txt to run REST API tests")
class ResponsibilityAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(Path(self.temp.name) / "api.sqlite3",
                                             token="responsibility-test-token"))
        self.client.__enter__()
        self.headers = {"Authorization": "Bearer responsibility-test-token"}
        self.workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        self.workspace_id = self.workspaces[0]["id"]

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def payload(self):
        return {
            "owner": "Workspace owner",
            "agent": "Researcher",
            "responsibility": "Maintain the qualified opportunity pipeline",
            "operations_scope": "Read approved public sources and update this workspace tracker only.",
            "cadence": "Weekdays at 09:00",
            "triggers": ["New opportunity is discovered"],
            "key_results": ["Every lead has source, owner, status and next step"],
            "engagement": "Escalate deadlines, uncertainty and all external actions.",
            "term_start": "2026-12-28T00:00:00+00:00",
            "term_end": "2027-03-31T23:59:00+00:00",
            "allowed_sources": ["Approved public websites"],
            "allowed_tools": ["workspace.search_files"],
        }

    def test_endpoints_require_authentication_and_are_workspace_scoped(self):
        denied = self.client.get(f"/api/v1/workspaces/{self.workspace_id}/responsibilities")
        self.assertEqual(denied.status_code, 401)
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        self.assertEqual(created.status_code, 201, created.text)
        item = created.json()["responsibility"]
        self.assertFalse(created.json()["execution_authorized"])
        other = self.workspaces[-1]["id"]
        listed = self.client.get(f"/api/v1/workspaces/{other}/responsibilities", headers=self.headers)
        self.assertEqual(listed.json()["responsibilities"], [])
        wrong_scope = self.client.patch(
            f"/api/v1/workspaces/{other}/responsibilities/{item['id']}",
            headers=self.headers, json={"status": "paused"})
        self.assertEqual(wrong_scope.status_code, 404)

    def test_deterministic_review_never_grants_execution(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        review = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/review",
            headers=self.headers, json={"evidence": []})
        self.assertEqual(review.status_code, 200, review.text)
        self.assertEqual(review.json()["review"]["status"], "needs_evidence")
        self.assertFalse(review.json()["review"]["execution_authorized"])

    def test_status_lifecycle_is_validated(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        paused = self.client.patch(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}",
            headers=self.headers, json={"status": "paused"})
        self.assertEqual(paused.status_code, 200, paused.text)
        self.assertEqual(paused.json()["responsibility"]["status"], "paused")
        invalid = self.client.patch(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}",
            headers=self.headers, json={"status": "running"})
        self.assertEqual(invalid.status_code, 422)


if __name__ == "__main__":
    unittest.main()
