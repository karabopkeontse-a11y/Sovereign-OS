"""Tests for deterministic offline agent planning."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core.local_planner import build_deterministic_plan

try:
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app
except ImportError:
    TestClient = None
    create_app = None


class DeterministicPlannerTests(unittest.TestCase):
    def test_workspace_goal_produces_bounded_scoped_read_only_plan(self):
        goal = (
            "Create a local-only diagnostic task in the General workspace. "
            "Verify workspace identity, directory availability and task-engine readiness."
        )
        first = build_deterministic_plan(goal, "General")
        second = build_deterministic_plan(goal, "General")
        self.assertEqual(first, second)
        title, description, actions, questions = first
        self.assertTrue(title.startswith("Plan:"))
        self.assertIn("offline", description)
        self.assertEqual(questions, [])
        self.assertGreaterEqual(len(actions), 2)
        self.assertLessEqual(len(actions), 4)
        self.assertTrue(all(item[1] == "read_only" for item in actions))
        tool_steps = [item for item in actions if item[2] is not None]
        self.assertEqual(
            [(item[2], item[3]) for item in tool_steps],
            [("workspace.list_files", {})],
        )
        self.assertTrue(all(item[4] for item in actions))

    def test_generic_goal_does_not_invent_workspace_or_external_actions(self):
        _, _, actions, questions = build_deterministic_plan(
            "Compare two approaches and explain their trade-offs.", "General"
        )
        self.assertEqual(questions, [])
        self.assertEqual(len(actions), 3)
        self.assertTrue(all(item[2] is None for item in actions))
        self.assertTrue(all(item[1] == "read_only" for item in actions))

    def test_invalid_goal_is_rejected(self):
        for goal in ("", "short", "x" * 4001):
            with self.assertRaises(ValueError):
                build_deterministic_plan(goal, "General")


@unittest.skipIf(TestClient is None, "Install requirements-api.txt to run REST API tests")
class DeterministicPlannerAPITests(unittest.TestCase):
    def test_cloud_only_router_is_not_called_and_plan_is_saved_locally(self):
        class CloudOnlyRouter:
            configuration_warnings = []
            candidates = [
                type("Candidate", (), {
                    "info": type("Info", (), {
                        "provider": "Cloud provider",
                        "model": "cloud-only-model",
                        "runtime": "cloud",
                    })()
                })()
            ]

            def invoke(self, *args, **kwargs):
                raise AssertionError("The deterministic fallback must not invoke a model.")

            def health_snapshot(self):
                return []

        with tempfile.TemporaryDirectory() as temp:
            client = TestClient(
                create_app(Path(temp) / "api.sqlite3", router=CloudOnlyRouter(), token="test-secret")
            )
            headers = {"Authorization": "Bearer test-secret"}
            workspace_response = client.get("/api/v1/workspaces", headers=headers)
            self.assertEqual(workspace_response.status_code, 200)
            workspace_id = workspace_response.json()["workspaces"][0]["id"]

            response = client.post(
                f"/api/v1/workspaces/{workspace_id}/agent/plan",
                headers=headers,
                json={
                    "goal": "Inspect the workspace file inventory and define completion evidence.",
                    "allow_cloud_processing": False,
                    "intake_only": False,
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertFalse(body["execution_started"])
            self.assertEqual(body["planner"]["provider"], "SovereignOS")
            self.assertEqual(body["planner"]["model"], "deterministic-local-v1")
            self.assertEqual(body["planner"]["runtime"], "local")
            self.assertEqual(body["planner"]["strategy"], "deterministic")
            self.assertEqual(body["planner"]["fallback_reason"], "no_permitted_local_model")
            self.assertGreaterEqual(len(body["steps"]), 2)
            self.assertLessEqual(len(body["steps"]), 4)
            self.assertEqual(body["task"]["status"], "planned")
            self.assertTrue(all(step["status"] in {"planned", "awaiting_approval"} for step in body["steps"]))
            task_snapshot = client.get(
                f"/api/v1/workspaces/{workspace_id}/agent/tasks/{body['task']['id']}",
                headers=headers,
            )
            self.assertEqual(task_snapshot.status_code, 200)
            self.assertEqual(task_snapshot.json()["tool_specs"][0]["tool_name"], "workspace.list_files")
            self.assertEqual(task_snapshot.json()["steps"][0]["status"], "planned")

            # Only the first registered read-only inventory step can run. The
            # deterministic review placeholders remain an explicit boundary.
            safe_run = client.post(
                f"/api/v1/workspaces/{workspace_id}/agent/tasks/{body['task']['id']}/run-safe",
                headers=headers,
            )
            self.assertEqual(safe_run.status_code, 200, safe_run.text)
            self.assertEqual(safe_run.json()["executed_count"], 1)
            self.assertTrue(safe_run.json()["verified"])
            self.assertIn("no registered tool", safe_run.json()["stop_reason"].lower())
            client.close()

    def test_intake_only_returns_deterministic_plan_without_saving_task(self):
        class CloudOnlyRouter:
            configuration_warnings = []
            candidates = [
                type("Candidate", (), {
                    "info": type("Info", (), {
                        "provider": "Cloud provider",
                        "model": "cloud-only-model",
                        "runtime": "cloud",
                    })()
                })()
            ]

            def invoke(self, *args, **kwargs):
                raise AssertionError("No model call is permitted.")

            def health_snapshot(self):
                return []

        with tempfile.TemporaryDirectory() as temp:
            client = TestClient(
                create_app(Path(temp) / "api.sqlite3", router=CloudOnlyRouter(), token="test-secret")
            )
            headers = {"Authorization": "Bearer test-secret"}
            workspace_id = client.get("/api/v1/workspaces", headers=headers).json()["workspaces"][0]["id"]
            response = client.post(
                f"/api/v1/workspaces/{workspace_id}/agent/plan",
                headers=headers,
                json={
                    "goal": "Prepare a local workspace review plan with clear evidence.",
                    "allow_cloud_processing": False,
                    "intake_only": True,
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], "ready")
            self.assertEqual(response.json()["planner"]["model"], "deterministic-local-v1")
            self.assertFalse(response.json()["execution_started"])
            tasks = client.get(
                f"/api/v1/workspaces/{workspace_id}/agent/tasks",
                headers=headers,
            ).json()["tasks"]
            self.assertEqual(tasks, [])
            client.close()
