"""Offline tests for task lifecycle, workspace separation and approval gates."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core import ProblemEngine, TaskStore
from sovereign_core.models import PermissionLevel


class ProblemEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = TaskStore(Path(self.temp.name) / "tasks.sqlite3")
        self.engine = ProblemEngine(self.store)
        self.ncs = self.store.create_workspace("NCS", "Creative Studio operations")
        self.smartflow = self.store.create_workspace("SmartFlow BW", "Thothi and water intelligence")

    def tearDown(self):
        self.temp.cleanup()

    def test_problem_is_scoped_to_workspace(self):
        problem = self.engine.intake(self.ncs.id, "Prepare blog post", "Create a useful draft")
        self.assertEqual(problem.workspace_id, self.ncs.id)
        self.assertEqual(len(self.store.list_problems(self.smartflow.id)), 0)

    def test_external_action_requires_approval(self):
        problem = self.engine.intake(self.ncs.id, "Publish", "Publish approved content")
        step = self.engine.add_step(problem.id, 1, "Publish post", PermissionLevel.EXTERNAL_EFFECT.value)
        self.assertEqual(step.status, "awaiting_approval")
        with self.assertRaises(ValueError):
            self.engine.start_step(step.id)
        self.engine.approve_step(step.id)
        self.engine.start_step(step.id)
        self.engine.verify_step(step.id, "Post is visible", "Open published URL", True, "https://example.invalid/post")
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        self.store.set_problem_status(problem.id, "running")
        completed = self.engine.complete(problem.id)
        self.assertEqual(completed.status, "completed")

    def test_completion_requires_verification(self):
        problem = self.engine.intake(self.smartflow.id, "Investigate alert", "Check alert data")
        self.engine.add_step(problem.id, 1, "Inspect sensor event")
        with self.assertRaises(ValueError):
            self.engine.complete(problem.id)

    def test_invalid_problem_transition_is_rejected(self):
        problem = self.engine.intake(self.ncs.id, "Test", "Test state guard")
        with self.assertRaises(ValueError):
            self.store.set_problem_status(problem.id, "completed")


    def test_task_activity_records_creation_and_status_transitions(self):
        problem = self.engine.intake(self.ncs.id, "Timeline", "Track task lifecycle")
        created = self.store.list_task_activity(self.ncs.id, problem.id)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["event_type"], "task_created")
        self.assertEqual(created[0]["to_status"], "new")

        self.store.set_problem_status(problem.id, "diagnosing")
        activity = self.store.list_task_activity(self.ncs.id, problem.id)
        self.assertEqual([event["event_type"] for event in activity],
                         ["task_created", "status_changed"])
        self.assertEqual(activity[-1]["from_status"], "new")
        self.assertEqual(activity[-1]["to_status"], "diagnosing")

    def test_task_activity_exposes_verification_method_and_evidence(self):
        problem = self.engine.intake(self.ncs.id, "Verify result", "Retain proof of completion")
        step = self.engine.add_step(problem.id, 1, "Inspect published result")
        self.engine.start_step(step.id)
        self.engine.verify_step(
            step.id, "Result is available", "Open the resulting resource",
            True, "evidence://workspace/result-123",
        )

        activity = self.store.list_task_activity(self.ncs.id, problem.id)
        verification = next(event for event in activity if event["source"] == "verification")
        self.assertEqual(verification["method"], "Open the resulting resource")
        self.assertEqual(verification["evidence_reference"], "evidence://workspace/result-123")
        self.assertEqual(verification["to_status"], "passed")

    def test_invalid_transition_does_not_write_task_activity(self):
        problem = self.engine.intake(self.ncs.id, "Invalid transition", "Preserve timeline integrity")
        before = self.store.list_task_activity(self.ncs.id, problem.id)
        with self.assertRaises(ValueError):
            self.store.set_problem_status(problem.id, "completed")
        after = self.store.list_task_activity(self.ncs.id, problem.id)
        self.assertEqual(after, before)

    def test_task_activity_is_workspace_scoped_and_persistent(self):
        problem = self.engine.intake(self.ncs.id, "Isolation", "Keep activity private")
        self.store.set_problem_status(problem.id, "diagnosing")
        with self.assertRaises(ValueError):
            self.store.list_task_activity(self.smartflow.id, problem.id)

        reopened = TaskStore(Path(self.temp.name) / "tasks.sqlite3")
        activity = reopened.list_task_activity(self.ncs.id, problem.id)
        self.assertEqual(len(activity), 2)
        self.assertEqual(activity[-1]["to_status"], "diagnosing")


if __name__ == "__main__":
    unittest.main()
