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


class FakeLocalInferenceRouter:
    def __init__(self, runtime="local"):
        runtimes = (
            ["cloud", "local"] if runtime == "mixed" else [runtime]
        )
        self.candidates = [
            type("Candidate", (), {
                "info": type("Info", (), {
                    "provider": "Test " + item + " runtime",
                    "model": "tiny-test-model-" + item,
                    "runtime": item,
                })()
            })()
            for item in runtimes
        ]
        self.calls = []

    def invoke(self, messages, **kwargs):
        self.calls.append(kwargs)
        class Reply:
            content = "LOCAL_BRAIN_OK"
        index = kwargs["candidate_indices"][0]
        return Reply(), self.candidates[index].info, index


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

    def test_self_test_requires_authentication(self):
        router = FakeLocalInferenceRouter()
        app = create_app(
            db_path=Path(self.temp_dir.name) / "auth.sqlite3",
            router=router,
            token="local-test-token",
        )
        client = TestClient(app)
        response = client.post("/api/v1/intelligence/local/self-test")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(router.calls, [])
        client.close()

    def test_self_test_invokes_only_local_candidate_with_small_output_limit(self):
        router = FakeLocalInferenceRouter(runtime="mixed")
        app = create_app(
            db_path=Path(self.temp_dir.name) / "local.sqlite3",
            router=router,
            token="local-test-token",
        )
        client = TestClient(app)
        response = client.post(
            "/api/v1/intelligence/local/self-test",
            headers={"Authorization": "Bearer local-test-token"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "inference_test_passed")
        self.assertEqual(response.json()["answer"], "LOCAL_BRAIN_OK")
        self.assertFalse(response.json()["cloud_candidates_allowed"])
        self.assertEqual(router.calls[0]["candidate_indices"], [1])
        self.assertEqual(router.calls[0]["max_tokens"], 16)
        with patch("sovereign_core.api.local_intelligence_snapshot") as snapshot:
            snapshot.return_value = {
                "summary": {
                    "local_inference_operational": False,
                    "operational_status": "unverified",
                }
            }
            status = client.get(
                "/api/v1/intelligence/local",
                headers={"Authorization": "Bearer local-test-token"},
            )
        self.assertTrue(status.json()["summary"]["local_inference_operational"])
        self.assertFalse(status.json()["summary"]["offline_verified"])
        self.assertEqual(
            status.json()["summary"]["operational_status"],
            "inference_tested_offline_unverified",
        )
        self.assertEqual(status.json()["last_self_test"]["status"], "inference_test_passed")
        client.close()

    def test_failed_repeat_self_test_clears_previous_pass(self):
        router = FakeLocalInferenceRouter()
        app = create_app(
            db_path=Path(self.temp_dir.name) / "repeat.sqlite3",
            router=router,
            token="local-test-token",
        )
        client = TestClient(app)
        headers = {"Authorization": "Bearer local-test-token"}
        first = client.post("/api/v1/intelligence/local/self-test", headers=headers)
        self.assertEqual(first.status_code, 200)

        def fail_inference(messages, **kwargs):
            raise RuntimeError("local runtime stopped")
        router.invoke = fail_inference
        second = client.post("/api/v1/intelligence/local/self-test", headers=headers)
        self.assertEqual(second.status_code, 503)
        with patch("sovereign_core.api.local_intelligence_snapshot") as snapshot:
            snapshot.return_value = {"summary": {"local_inference_operational": False}}
            status = client.get("/api/v1/intelligence/local", headers=headers)
        self.assertFalse(status.json()["summary"]["local_inference_operational"])
        self.assertIsNone(status.json()["last_self_test"])
        client.close()

    def test_self_test_refuses_cloud_only_candidates(self):
        router = FakeLocalInferenceRouter(runtime="cloud")
        app = create_app(
            db_path=Path(self.temp_dir.name) / "cloud.sqlite3",
            router=router,
            token="local-test-token",
        )
        client = TestClient(app)
        response = client.post(
            "/api/v1/intelligence/local/self-test",
            headers={"Authorization": "Bearer local-test-token"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("cloud models are never used", response.json()["detail"])
        self.assertEqual(router.calls, [])
        client.close()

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
