"""Authenticated API tests for read-only local intelligence readiness."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app
except ImportError:
    TestClient = None
    create_app = None


@unittest.skipIf(TestClient is None or create_app is None, "FastAPI test dependencies unavailable")
class LocalIntelligenceApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            db_path=Path(self.temp_dir.name) / "sovereign.sqlite3",
            token="local-test-token",
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.temp_dir.cleanup()

    @patch("sovereign_core.api.local_intelligence_snapshot")
    def test_status_requires_bearer_authentication(self, snapshot):
        response = self.client.get("/api/v1/intelligence/local")
        self.assertEqual(response.status_code, 401)
        snapshot.assert_not_called()

    @patch("sovereign_core.api.local_intelligence_snapshot")
    def test_status_returns_read_only_evidence(self, snapshot):
        expected = {
            "mode": "read_only_discovery",
            "hardware": {"assessment": "minimal"},
            "runtimes": [],
            "configured_endpoints": [],
            "model_files": [],
            "summary": {
                "runtime_executable_detected": False,
                "model_or_endpoint_detected": False,
                "local_inference_operational": False,
                "operational_status": "not_configured",
            },
            "safety": {
                "network_requests": 0,
                "processes_started": 0,
                "files_modified": 0,
                "downloads_started": 0,
            },
        }
        snapshot.return_value = expected
        response = self.client.get(
            "/api/v1/intelligence/local",
            headers={"Authorization": "Bearer local-test-token"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        snapshot.assert_called_once()

    @patch("sovereign_core.api.local_intelligence_snapshot", side_effect=RuntimeError("private detail"))
    def test_discovery_error_does_not_leak_exception_message(self, snapshot):
        response = self.client.get(
            "/api/v1/intelligence/local",
            headers={"Authorization": "Bearer local-test-token"},
        )
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private detail", response.text)
        snapshot.assert_called_once()


if __name__ == "__main__":
    unittest.main()
