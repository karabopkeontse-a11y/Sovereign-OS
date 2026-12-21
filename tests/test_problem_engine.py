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

    def test_direct_completion_cannot_bypass_passing_verification(self):
        problem = self.engine.intake(
            self.smartflow.id, "Verify before completion", "Require durable evidence"
        )
        step = self.engine.add_step(problem.id, 1, "Inspect the result")
        self.store.update_step_status(step.id, "running")
        self.store.update_step_status(step.id, "verifying")
        # Simulate a stale or manually reconciled step status with no verification
        # record. The task-level transition must still reject completion.
        self.store.update_step_status(step.id, "verified")
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        self.store.set_problem_status(problem.id, "running")
        self.store.set_problem_status(problem.id, "verifying")
        with self.assertRaisesRegex(ValueError, "passing verification"):
            self.store.set_problem_status(problem.id, "completed")
        self.assertEqual(self.store.get_problem(problem.id).status, "verifying")

    def test_unresolved_execution_queue_is_workspace_scoped_and_payload_safe(self):
        problem = self.engine.intake(self.ncs.id, "Interrupted publish", "Check before retry")
        step = self.engine.add_step(problem.id, 1, "Publish the approved update")
        receipt = self.store.claim_step_execution(
            self.ncs.id, problem.id, step.id, "social.publish",
            '{"message":"private content"}', "planned"
        )
        self.assertIsNotNone(receipt)
        self.store.update_step_execution_receipt(
            self.ncs.id, step.id, "executing"
        )

        items = self.store.list_unresolved_execution_receipts(self.ncs.id)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["receipt_status"], "executing")
        self.assertEqual(items[0]["tool_name"], "social.publish")
        self.assertNotIn("input_json", items[0])
        self.assertNotIn("result_json", items[0])
        self.assertEqual(self.store.list_unresolved_execution_receipts(self.smartflow.id), [])

    def test_human_reconciliation_verifies_unknown_receipt_atomically(self):
        problem = self.engine.intake(self.ncs.id, "Interrupted action", "Inspect external outcome")
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        step = self.store.add_plan_step(problem.id, 1, "Confirm published result")
        self.store.claim_step_execution(
            self.ncs.id, problem.id, step.id, "social.publish",
            '{"message":"private"}', "planned",
        )
        self.store.set_problem_status(problem.id, "running")
        self.store.update_step_execution_receipt(self.ncs.id, step.id, "executing")
        self.store.update_step_execution_receipt(self.ncs.id, step.id, "unknown")
        mission = self.store.create_mission_job(
            self.ncs.id, "Resume registered step",
            {"kind": "registered_agent_step", "problem_id": problem.id, "step_id": step.id},
            idempotency_key="reconcile-success-" + step.id,
        )
        claimed = self.store.claim_mission_job(
            self.ncs.id, "test-worker", mission_id=mission["id"],
            payload_kind="registered_agent_step",
        )
        self.assertIsNotNone(claimed)
        with self.assertRaisesRegex(ValueError, "active lease"):
            self.store.reconcile_execution_receipt(
                self.ncs.id, problem.id, step.id, "verified",
                "Published item is visible", "Inspect the external item",
                "evidence://audit/active-lease",
            )
        with self.store._connection() as db:
            db.execute(
                "UPDATE mission_jobs SET lease_expires_at=? WHERE id=?",
                ("2000-01-01T00:00:00+00:00", mission["id"]),
            )

        result = self.store.reconcile_execution_receipt(
            self.ncs.id, problem.id, step.id, "verified",
            "Published item is visible", "Open the public item and inspect its content",
            "evidence://audit/published-item-123",
        )
        self.assertEqual(result["receipt"]["status"], "verified")
        self.assertEqual(result["step_status"], "verified")
        self.assertTrue(result["verification"]["passed"])
        self.assertFalse(result["tool_invoked"])
        self.assertEqual(self.store.get_step(step.id).status, "verified")
        self.assertEqual(self.store.get_problem(problem.id).status, "completed")
        self.assertEqual(result["task_status"], "completed")
        self.assertEqual(self.store.get_step_execution_receipt(self.ncs.id, step.id)["status"], "verified")
        self.assertEqual(self.store.get_mission_job(self.ncs.id, mission["id"])["status"], "completed")
        events = self.store.list_task_activity(self.ncs.id, problem.id)
        self.assertEqual(sum(event["event_type"] == "execution_reconciled" for event in events), 1)
        with self.assertRaisesRegex(ValueError, "no longer unresolved"):
            self.store.reconcile_execution_receipt(
                self.ncs.id, problem.id, step.id, "verified",
                "Still visible", "Inspect again", "evidence://audit/replay",
            )
        self.assertEqual(
            sum(event["event_type"] == "execution_reconciled" for event in self.store.list_task_activity(self.ncs.id, problem.id)),
            1,
        )

    def test_human_reconciliation_records_confirmed_failure_and_requires_evidence(self):
        problem = self.engine.intake(self.ncs.id, "Failed interrupted action", "Inspect failure")
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        step = self.store.add_plan_step(problem.id, 1, "Confirm failed action")
        self.store.claim_step_execution(
            self.ncs.id, problem.id, step.id, "social.publish", "{}", "planned",
        )
        self.store.set_problem_status(problem.id, "running")
        self.store.update_step_execution_receipt(self.ncs.id, step.id, "unknown")
        mission = self.store.create_mission_job(
            self.ncs.id, "Resume failed registered step",
            {"kind": "registered_agent_step", "problem_id": problem.id, "step_id": step.id},
            idempotency_key="reconcile-failure-" + step.id,
        )
        with self.assertRaisesRegex(ValueError, "evidence reference are required"):
            self.store.reconcile_execution_receipt(
                self.ncs.id, problem.id, step.id, "failed",
                "Action did not occur", "Inspect external system", "",
            )
        with self.assertRaisesRegex(ValueError, "not found"):
            self.store.reconcile_execution_receipt(
                self.smartflow.id, problem.id, step.id, "failed",
                "Action did not occur", "Inspect external system", "evidence://audit/failure",
            )
        result = self.store.reconcile_execution_receipt(
            self.ncs.id, problem.id, step.id, "failed",
            "Action did not occur", "Inspect external system",
            "evidence://audit/confirmed-failure", "Provider confirms no publication",
        )
        self.assertEqual(result["receipt"]["status"], "failed")
        self.assertEqual(result["step_status"], "failed")
        self.assertFalse(result["verification"]["passed"])
        self.assertEqual(self.store.get_step(step.id).status, "failed")
        self.assertEqual(self.store.get_problem(problem.id).status, "failed")
        self.assertEqual(result["task_status"], "failed")
        self.assertEqual(self.store.get_mission_job(self.ncs.id, mission["id"])["status"], "failed")

    def test_cancelled_task_with_unresolved_effect_can_be_reconciled_without_reopening(self):
        problem = self.engine.intake(
            self.ncs.id, "Cancelled interrupted action", "Resolve the external outcome"
        )
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        step = self.store.add_plan_step(problem.id, 1, "Inspect interrupted publication")
        self.store.claim_step_execution(
            self.ncs.id, problem.id, step.id, "social.publish",
            '{"message":"private"}', "planned",
        )
        self.store.set_problem_status(problem.id, "running")
        self.store.update_step_execution_receipt(self.ncs.id, step.id, "executing")
        self.store.set_problem_status(problem.id, "cancelled")

        result = self.store.reconcile_execution_receipt(
            self.ncs.id, problem.id, step.id, "verified",
            "The publication exists exactly once",
            "Inspect the external publication and confirm its identifier",
            "evidence://audit/cancelled-publication-456",
        )

        self.assertEqual(result["receipt"]["status"], "verified")
        self.assertEqual(result["step_status"], "verified")
        self.assertEqual(result["task_status"], "cancelled")
        self.assertEqual(self.store.get_problem(problem.id).status, "cancelled")
        self.assertEqual(self.store.get_step(step.id).status, "verified")
        self.assertEqual(
            self.store.get_step_execution_receipt(self.ncs.id, step.id)["status"],
            "verified",
        )
        self.assertFalse(result["tool_invoked"])

    def test_startup_reconciles_legacy_approvals_on_terminal_tasks(self):
        problem = self.engine.intake(self.ncs.id, "Legacy task", "Repair old pending approval")
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        step = self.engine.add_step(
            problem.id, 1, "Perform approved external action",
            PermissionLevel.EXTERNAL_EFFECT.value,
        )
        self.store.set_problem_status(problem.id, "awaiting_approval")

        # Simulate a database left inconsistent by an older application version.
        with self.store._connection() as db:
            db.execute("UPDATE problems SET status='blocked' WHERE id=?", (problem.id,))

        reopened = TaskStore(self.store.db_path)

        self.assertEqual(reopened.get_step(step.id).status, "cancelled")
        events = reopened.list_approval_events(self.ncs.id, problem.id)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["decision"], "cancelled")
        self.assertIn("already blocked", events[0]["note"])


    def test_source_collaboration_event_is_idempotent_and_workspace_scoped(self):
        problem = self.engine.intake(self.ncs.id, "Council handoff", "Track the source mission")
        self.store.record_task_event(
            self.ncs.id, problem.id, "source_collaboration_run", "council-run-123"
        )
        self.store.record_task_event(
            self.ncs.id, problem.id, "source_collaboration_run", "council-run-123"
        )
        activity = self.store.list_task_activity(self.ncs.id, problem.id)
        linked = [event for event in activity if event["event_type"] == "source_collaboration_run"]
        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0]["detail"], "council-run-123")
        with self.assertRaises(ValueError):
            self.store.record_task_event(
                self.smartflow.id, problem.id, "source_collaboration_run", "council-run-123"
            )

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
    def test_agent_identities_are_scoped_to_workspace(self):
        agent = self.store.create_agent_identity(
            self.ncs.id, "researcher", "NCS Researcher", "Find evidence"
        )
        self.assertEqual(agent["workspace_id"], self.ncs.id)
        self.assertEqual(len(self.store.list_agent_identities(self.ncs.id)), 1)
        self.assertEqual(self.store.list_agent_identities(self.smartflow.id), [])
        self.assertIsNone(
            self.store.get_agent_identity(self.smartflow.id, agent["id"])
        )

    def test_discussion_and_messages_are_persisted_in_order(self):
        agent = self.store.create_agent_identity(
            self.ncs.id, "leader", "NCS Leader"
        )
        discussion = self.store.create_agent_discussion(
            self.ncs.id, "Review the campaign", leader_agent_id=agent["id"]
        )
        first = self.store.append_agent_message(
            self.ncs.id, discussion["id"], "leader", "I will coordinate.",
            agent_id=agent["id"]
        )
        second = self.store.append_agent_message(
            self.ncs.id, discussion["id"], "user", "Check the evidence."
        )
        messages = self.store.list_agent_messages(self.ncs.id, discussion["id"])
        self.assertEqual([m["sequence"] for m in messages], [1, 2])
        self.assertEqual(first["id"], messages[0]["id"])
        self.assertEqual(second["id"], messages[1]["id"])

    def test_agent_from_another_workspace_cannot_lead_discussion(self):
        agent = self.store.create_agent_identity(
            self.ncs.id, "leader", "NCS Leader"
        )
        with self.assertRaises(ValueError):
            self.store.create_agent_discussion(
                self.smartflow.id, "Foreign leader", leader_agent_id=agent["id"]
            )

    def test_agent_from_another_workspace_cannot_post_message(self):
        agent = self.store.create_agent_identity(
            self.ncs.id, "researcher", "NCS Researcher"
        )
        discussion = self.store.create_agent_discussion(
            self.smartflow.id, "SmartFlow discussion"
        )
        with self.assertRaises(ValueError):
            self.store.append_agent_message(
                self.smartflow.id, discussion["id"], "agent",
                "This must be rejected.", agent_id=agent["id"]
            )

    def test_discussion_cannot_be_read_from_another_workspace(self):
        discussion = self.store.create_agent_discussion(
            self.ncs.id, "Private NCS discussion"
        )
        with self.assertRaises(ValueError):
            self.store.list_agent_messages(self.smartflow.id, discussion["id"])
        self.assertIsNone(
            self.store.get_agent_discussion(self.smartflow.id, discussion["id"])
        )


    def test_agent_migration_is_idempotent_and_preserves_records(self):
        agent = self.store.create_agent_identity(
            self.ncs.id, "researcher", "Persistent Researcher"
        )
        discussion = self.store.create_agent_discussion(
            self.ncs.id, "Persistent discussion", leader_agent_id=agent["id"]
        )
        self.store.append_agent_message(
            self.ncs.id, discussion["id"], "agent",
            "Evidence review started.", agent_id=agent["id"]
        )

        reopened = TaskStore(self.store.db_path)

        self.assertEqual(
            reopened.get_agent_identity(self.ncs.id, agent["id"])["name"],
            "Persistent Researcher"
        )
        self.assertEqual(
            len(reopened.list_agent_messages(self.ncs.id, discussion["id"])), 1
        )

        with reopened._connection() as db:
            versions = [
                row["version"] for row in db.execute(
                    "SELECT version FROM schema_migrations ORDER BY version"
                ).fetchall()
            ]
            tables = {
                row["name"] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }

        self.assertIn(1, versions)
        self.assertIn(2, versions)
        self.assertEqual(versions.count(2), 1)
        self.assertIn("plugins", tables)
        self.assertIn("plugin_capabilities", tables)
        self.assertIn("workspace_plugins", tables)


if __name__ == "__main__":
    unittest.main()
