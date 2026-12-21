"""Tests for the provider-neutral workspace/memory service."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core.workspaces import WorkspaceService


class WorkspaceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = WorkspaceService(Path(self.temp.name) / "sovereign.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_default_workspaces_are_created_idempotently(self):
        first = self.service.ensure_default_workspaces()
        second = self.service.ensure_default_workspaces()
        self.assertEqual([w.id for w in first], [w.id for w in second])
        self.assertTrue({"General", "Nikolai Creative Studio", "Yard Truths",
                         "SmartFlow BW", "SovereignOS"}.issubset({w.name for w in second}))

    def test_existing_custom_workspace_set_is_not_repopulated_with_defaults(self):
        custom = self.service.create_workspace("My Workspace", "User-created workspace")
        result = self.service.ensure_default_workspaces()
        self.assertEqual([item.id for item in result], [custom.id])
        self.assertEqual([item.name for item in result], ["My Workspace"])

    def test_create_workspace_is_case_insensitive_and_idempotent(self):
        one = self.service.create_workspace("Project X", "First purpose")
        two = self.service.create_workspace("project x", "Ignored duplicate purpose")
        self.assertEqual(one.id, two.id)
        self.assertEqual(len([w for w in self.service.list_workspaces()
                              if w.name.casefold() == "project x"]), 1)

    def test_workspace_archive_is_recoverable_and_preserves_all_scoped_data(self):
        workspace = self.service.create_workspace("Recoverable Project", "Keep this data")
        saved = self.service.remember(workspace.id, "Important project memory")
        task = self.service.tasks.create_problem(
            workspace.id, "Completed task", "Keep task history"
        )
        task_id = task.id
        for status in ("diagnosing", "planned", "running"):
            self.service.tasks.set_problem_status(task_id, status)
        step = self.service.tasks.add_plan_step(
            task_id, 1, "Preserve workspace history"
        )
        self.service.tasks.update_step_status(step.id, "running")
        self.service.tasks.update_step_status(step.id, "verifying")
        self.service.tasks.record_verification(
            step.id, "Workspace history is retained", "Inspect stored task and workspace records",
            True, "workspace-archive-test"
        )
        for status in ("verifying", "completed"):
            self.service.tasks.set_problem_status(task_id, status)

        archived = self.service.delete_workspace(workspace.id)
        self.assertEqual(archived.id, workspace.id)
        self.assertNotIn(workspace.id, {item.id for item in self.service.list_workspaces()})
        self.assertIn(workspace.id, {item.id for item in self.service.list_archived_workspaces()})
        with self.assertRaisesRegex(ValueError, "restore it"):
            self.service.get_workspace(workspace.id)
        with self.assertRaisesRegex(ValueError, "archived or disabled"):
            self.service.tasks.create_problem(
                workspace.id, "Must not start", "Archived workspaces reject new tasks"
            )

        restored = self.service.restore_workspace(workspace.id)
        self.assertEqual(restored.id, workspace.id)
        self.assertIn(workspace.id, {item.id for item in self.service.list_workspaces()})
        self.assertEqual(
            [item.id for item in self.service.search(workspace.id, "Important project")],
            [saved.id],
        )
        self.assertEqual(len(self.service.tasks.list_problems(workspace.id)), 1)

    def test_core_workspaces_and_workspaces_with_active_work_cannot_be_archived(self):
        self.service.ensure_default_workspaces()
        core = next(item for item in self.service.list_workspaces() if item.name == "SovereignOS")
        with self.assertRaisesRegex(ValueError, "Core workspaces"):
            self.service.archive_workspace(core.id)

        active = self.service.create_workspace("Active Project")
        self.service.tasks.create_problem(
            active.id, "Still running", "Do not archive active work"
        )
        with self.assertRaisesRegex(ValueError, "active tasks"):
            self.service.archive_workspace(active.id)
        self.assertEqual(self.service.tasks.get_workspace_metadata(active.id)["status"], "active")

        assignment_workspace = self.service.create_workspace("Assigned Work")
        agent = self.service.tasks.create_agent_identity(
            assignment_workspace.id, "researcher", "Researcher"
        )
        discussion = self.service.tasks.create_agent_discussion(
            assignment_workspace.id, "Open assignment", leader_agent_id=agent["id"]
        )
        self.service.tasks.create_agent_assignment(
            assignment_workspace.id, discussion["id"], agent["id"], "Finish research"
        )
        with self.assertRaisesRegex(ValueError, "active tasks"):
            self.service.archive_workspace(assignment_workspace.id)

    def test_workspace_with_unresolved_execution_receipt_cannot_be_archived(self):
        workspace = self.service.create_workspace("Uncertain External Effect")
        task = self.service.tasks.create_problem(
            workspace.id, "Interrupted publication", "Inspect before retry"
        )
        step = self.service.tasks.add_plan_step(
            task.id, 1, "Publish the approved update"
        )
        receipt = self.service.tasks.claim_step_execution(
            workspace.id, task.id, step.id, "social.publish",
            '{"message":"private content"}', "planned",
        )
        self.assertIsNotNone(receipt)
        self.service.tasks.update_step_execution_receipt(
            workspace.id, step.id, "executing"
        )
        # A terminal task status must not hide an external effect whose outcome
        # remains uncertain from the workspace recovery workflow.
        self.service.tasks.set_problem_status(task.id, "cancelled")
        with self.assertRaisesRegex(ValueError, "reconcile unresolved execution receipts"):
            self.service.archive_workspace(workspace.id)
        self.assertEqual(
            self.service.tasks.get_workspace_metadata(workspace.id)["status"],
            "active",
        )

    def test_archived_workspace_name_cannot_be_reused_and_defaults_do_not_reappear(self):
        workspace = self.service.create_workspace("Reusable Name")
        self.service.archive_workspace(workspace.id)
        with self.assertRaisesRegex(ValueError, "restore it"):
            self.service.create_workspace("Reusable Name")
        self.assertEqual(self.service.ensure_default_workspaces(), [])
        self.assertEqual(len(self.service.list_archived_workspaces()), 1)

    def test_select_options_use_workspace_ids_as_values(self):
        workspaces = self.service.ensure_default_workspaces()
        options = self.service.select_options()
        self.assertEqual(set(options), {workspace.id for workspace in workspaces})
        self.assertEqual(options[next(w.id for w in workspaces if w.name == "SovereignOS")], "SovereignOS")

    def test_memory_is_scoped_to_workspace(self):
        a = self.service.create_workspace("Alpha")
        b = self.service.create_workspace("Beta")
        saved = self.service.remember(a.id, "Alpha uses SQLite", source="user")
        self.assertEqual([m.id for m in self.service.search(a.id, "SQLite")], [saved.id])
        self.assertEqual(self.service.search(b.id, "SQLite"), [])

    def test_correct_history_and_export_stay_in_scope(self):
        a = self.service.create_workspace("Alpha")
        b = self.service.create_workspace("Beta")
        old = self.service.remember(a.id, "Old deployment target")
        new = self.service.correct(a.id, old.id, "New deployment target")
        self.assertEqual(new.supersedes_id, old.id)
        self.assertEqual(len(self.service.history(a.id, old.id)), 2)
        with self.assertRaises(ValueError):
            self.service.history(b.id, old.id)
        self.assertIn('"workspace_id": "' + a.id + '"', self.service.export_json(a.id))

    def test_forget_rejects_cross_workspace_memory_id(self):
        a = self.service.create_workspace("Alpha")
        b = self.service.create_workspace("Beta")
        saved = self.service.remember(a.id, "Private Alpha detail")
        with self.assertRaises(ValueError):
            self.service.forget(b.id, saved.id)
        self.assertIsNotNone(self.service.memory.get(saved.id))

    def test_verify_is_workspace_scoped(self):
        a = self.service.create_workspace("Alpha")
        b = self.service.create_workspace("Beta")
        saved = self.service.remember(a.id, "Confirm this detail")
        verified = self.service.verify(a.id, saved.id)
        self.assertTrue(verified.verified)
        with self.assertRaises(ValueError):
            self.service.verify(b.id, saved.id)

    def test_unknown_workspace_is_rejected(self):
        with self.assertRaises(ValueError):
            self.service.search("not-a-workspace", "anything")


    def test_terminal_task_transition_closes_and_audits_pending_approvals(self):
        workspace = self.service.create_workspace("Approval lifecycle")
        store = self.service.tasks
        problem = store.create_problem(
            workspace.id, "Lifecycle regression", "Exercise terminal approval cleanup"
        )
        store.set_problem_status(problem.id, "diagnosing")
        store.set_problem_status(problem.id, "planned")
        step = store.add_plan_step(
            problem.id, 1, "Create an externally visible change", "external_effect"
        )
        self.assertEqual(step.status, "awaiting_approval")

        store.set_problem_status(problem.id, "awaiting_approval")
        store.set_problem_status(problem.id, "planned")
        store.set_problem_status(problem.id, "running")
        store.set_problem_status(problem.id, "failed")

        self.assertEqual(store.get_step(step.id).status, "cancelled")
        events = store.list_approval_events(workspace.id, problem.id)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["decision"], "cancelled")
        self.assertIn("failed", events[0]["note"])


    def _create_agent_discussion(self, workspace):
        store = self.service.tasks
        agent = store.create_agent_identity(
            workspace.id, "researcher", "Research Agent",
            mission="Research and verify information"
        )
        discussion = store.create_agent_discussion(
            workspace.id, "Assignment test discussion",
            leader_agent_id=agent["id"]
        )
        return agent, discussion

    def test_agent_assignments_persist_and_track_progress(self):
        workspace = self.service.create_workspace("Assignment Alpha")
        agent, discussion = self._create_agent_discussion(workspace)
        store = self.service.tasks

        assignment = store.create_agent_assignment(
            workspace.id, discussion["id"], agent["id"],
            "Research the requested topic"
        )
        self.assertEqual(assignment["status"], "assigned")

        store.update_agent_assignment(
            workspace.id, assignment["id"], "in_progress"
        )
        completed = store.update_agent_assignment(
            workspace.id, assignment["id"], "completed",
            result="Research completed and findings reviewed"
        )
        self.assertEqual(completed["status"], "completed")

        reopened = WorkspaceService(
            Path(self.temp.name) / "sovereign.sqlite3"
        )
        saved = reopened.tasks.list_agent_assignments(
            workspace.id, discussion["id"]
        )
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["id"], assignment["id"])
        self.assertEqual(saved[0]["result"],
                         "Research completed and findings reviewed")

    def test_agent_assignments_reject_cross_workspace_access(self):
        alpha = self.service.create_workspace("Assignment Alpha")
        beta = self.service.create_workspace("Assignment Beta")
        alpha_agent, alpha_discussion = self._create_agent_discussion(alpha)
        beta_agent, _ = self._create_agent_discussion(beta)
        store = self.service.tasks

        assignment = store.create_agent_assignment(
            alpha.id, alpha_discussion["id"], alpha_agent["id"],
            "Private Alpha task"
        )

        with self.assertRaises(ValueError):
            store.create_agent_assignment(
                alpha.id, alpha_discussion["id"], beta_agent["id"],
                "Cross-workspace task"
            )
        with self.assertRaises(ValueError):
            store.update_agent_assignment(
                beta.id, assignment["id"], "in_progress"
            )
        with self.assertRaises(ValueError):
            store.list_agent_assignments(
                beta.id, alpha_discussion["id"]
            )

    def test_discussion_cannot_complete_with_unfinished_assignments(self):
        workspace = self.service.create_workspace("Completion Gate")
        agent, discussion = self._create_agent_discussion(workspace)
        store = self.service.tasks

        assignment = store.create_agent_assignment(
            workspace.id, discussion["id"], agent["id"], "Complete the research"
        )

        with self.assertRaisesRegex(ValueError, "assignments are unfinished"):
            store.set_agent_discussion_status(
                workspace.id, discussion["id"], "completed"
            )

        current = store.get_agent_discussion(workspace.id, discussion["id"])
        self.assertEqual(current["status"], "open")

        store.update_agent_assignment(
            workspace.id, assignment["id"], "in_progress"
        )
        store.update_agent_assignment(
            workspace.id, assignment["id"], "completed", "Research verified"
        )

        completed = store.set_agent_discussion_status(
            workspace.id, discussion["id"], "completed"
        )
        self.assertEqual(completed["status"], "completed")

    def test_completed_agent_assignment_cannot_be_reopened(self):
        workspace = self.service.create_workspace("Assignment Alpha")
        agent, discussion = self._create_agent_discussion(workspace)
        store = self.service.tasks
        assignment = store.create_agent_assignment(
            workspace.id, discussion["id"], agent["id"], "Finish task"
        )
        store.update_agent_assignment(
            workspace.id, assignment["id"], "in_progress"
        )
        store.update_agent_assignment(
            workspace.id, assignment["id"], "completed",
            result="Finished"
        )

        with self.assertRaises(ValueError):
            store.update_agent_assignment(
                workspace.id, assignment["id"], "in_progress"
            )


if __name__ == "__main__":
    unittest.main()
