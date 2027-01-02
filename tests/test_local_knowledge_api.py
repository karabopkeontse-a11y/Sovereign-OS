"""API tests for evidence-grounded, local-only SAI knowledge answers."""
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


class FakeKnowledgeRouter:
    def __init__(self, runtimes=("local",)):
        self.candidates = [
            type("Candidate", (), {
                "info": type("Info", (), {
                    "provider": "Test " + runtime,
                    "model": "tiny-local-test",
                    "runtime": runtime,
                })()
            })()
            for runtime in runtimes
        ]
        self.calls = []

    def invoke(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        class Reply:
            content = "SAI stands for Sovereign Adaptive Intelligence."
        index = kwargs["candidate_indices"][0]
        return Reply(), self.candidates[index].info, index


@unittest.skipIf(TestClient is None or create_app is None, "FastAPI test dependencies unavailable")
class LocalKnowledgeApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name) / "knowledge"
        self.root.mkdir()
        (self.root / "sovereignos-core.txt").write_text(
            "INTELLIGENCE\nSAI means Sovereign Adaptive Intelligence.\n"
            "SAI is the intelligence layer of SovereignOS.\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _client(self, router):
        app = create_app(
            db_path=Path(self.temp_dir.name) / "tasks.sqlite3",
            router=router,
            token="local-test-token",
        )
        return TestClient(app)

    def test_local_answer_uses_retrieved_evidence_and_local_candidate_only(self):
        router = FakeKnowledgeRouter(("cloud", "local"))
        client = self._client(router)
        with patch("sovereign_core.api.resolve_knowledge_dir", return_value=self.root):
            response = client.post(
                "/api/v1/intelligence/local/ask",
                headers={"Authorization": "Bearer local-test-token"},
                json={"question": "What does SAI stand for?"},
            )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "answered")
        self.assertEqual(data["mode"], "local")
        self.assertIn("Sovereign Adaptive Intelligence", data["answer"])
        self.assertFalse(data["cloud_candidates_allowed"])
        self.assertFalse(data["offline_verified"])
        self.assertEqual(data["sources"][0]["file"], "sovereignos-core.txt")
        self.assertEqual(router.calls[0][1]["candidate_indices"], [1])
        self.assertEqual(router.calls[0][1]["max_tokens"], 48)
        client.close()

    def test_unknown_question_returns_insufficient_evidence_without_model_call(self):
        router = FakeKnowledgeRouter()
        client = self._client(router)
        with patch("sovereign_core.api.resolve_knowledge_dir", return_value=self.root):
            response = client.post(
                "/api/v1/intelligence/local/ask",
                headers={"Authorization": "Bearer local-test-token"},
                json={"question": "What is the company launch date?"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "insufficient_evidence")
        self.assertEqual(router.calls, [])
        client.close()

    def test_cloud_only_router_is_rejected(self):
        router = FakeKnowledgeRouter(("cloud",))
        client = self._client(router)
        with patch("sovereign_core.api.resolve_knowledge_dir", return_value=self.root):
            response = client.post(
                "/api/v1/intelligence/local/ask",
                headers={"Authorization": "Bearer local-test-token"},
                json={"question": "What does SAI stand for?"},
            )
        self.assertEqual(response.status_code, 409)
        self.assertIn("Cloud models are never used", response.json()["detail"])
        self.assertEqual(router.calls, [])
        client.close()

    def test_endpoint_requires_authentication(self):
        router = FakeKnowledgeRouter()
        client = self._client(router)
        response = client.post(
            "/api/v1/intelligence/local/ask",
            json={"question": "What does SAI stand for?"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(router.calls, [])
        client.close()


if __name__ == "__main__":
    unittest.main()
