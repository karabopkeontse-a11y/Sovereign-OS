"""Tests for the provider-neutral workspace/memory service."""
import tempfile
import sqlite3
from contextlib import closing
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

    def test_seeded_workspace_purposes_keep_opportunity_and_lead_hunter_distinct(self):
        workspaces = {
            item.name: item
            for item in self.service.ensure_default_workspaces()
        }
        opportunity = workspaces["Opportunity Finder"].purpose.lower()
        leads = workspaces["Social Lead Hunter"].purpose.lower()
        self.assertIn("feasibility validation", opportunity)
        self.assertIn("business prospect research", leads)
        self.assertIn("lead qualification", leads)
        self.assertNotEqual(opportunity, leads)

    def test_existing_first_party_workspaces_migrate_from_legacy_to_plugin_kind(self):
        workspaces = {
            item.name: item
            for item in self.service.ensure_default_workspaces()
        }
        workspace_id = workspaces["Opportunity Finder"].id
        db_path = Path(self.temp.name) / "sovereign.sqlite3"
        with closing(sqlite3.connect(db_path)) as db:
            db.execute(
                "UPDATE workspace_metadata SET kind='legacy' WHERE workspace_id=?",
                (workspace_id,),
            )
            db.commit()
        WorkspaceService(db_path)
        with closing(sqlite3.connect(db_path)) as db:
            kind = db.execute(
                "SELECT kind FROM workspace_metadata WHERE workspace_id=?",
                (workspace_id,),
            ).fetchone()[0]
        self.assertEqual(kind, "plugin")

    def test_seeded_workspaces_keep_registry_kinds(self):
        workspaces = self.service.ensure_default_workspaces()
        with closing(sqlite3.connect(self.service.tasks.db_path)) as db:
            rows = dict(db.execute(
                "SELECT w.name, m.kind FROM workspaces w "
                "JOIN workspace_metadata m ON m.workspace_id=w.id"
            ).fetchall())
        self.assertEqual(rows["General"], "core")
        self.assertEqual(rows["SovereignOS"], "core")
        self.assertEqual(rows["Nikolai Creative Studio"], "placeholder")
        self.assertEqual(rows["Yard Truths"], "placeholder")
        self.assertEqual(rows["Opportunity Finder"], "plugin")
        self.assertEqual(rows["Social Lead Hunter"], "plugin")

    def test_existing_custom_workspace_set_is_not_repopulated_with_defaults(self):
        custom = self.service.create_workspace("My Workspace", "User-created workspace")
        result = self.service.ensure_default_workspaces()
        self.assertEqual([item.id for item in result], [custom.id])
        self.assertEqual([item.name for item in result], ["My Workspace"])

    def test_new_workspace_receives_active_user_metadata(self):
        workspace = self.service.create_workspace(
            "Research Lab", "Independent research"
        )
        with closing(sqlite3.connect(self.service.tasks.db_path)) as db:
            row = db.execute(
                "SELECT kind, status FROM workspace_metadata WHERE workspace_id=?",
                (workspace.id,),
            ).fetchone()
        self.assertEqual(row, ("user", "active"))

    def test_create_workspace_is_case_insensitive_and_idempotent(self):
        one = self.service.create_workspace("Project X", "First purpose")
        two = self.service.create_workspace("project x", "Ignored duplicate purpose")
        self.assertEqual(one.id, two.id)
        self.assertEqual(len([w for w in self.service.list_workspaces()
                              if w.name.casefold() == "project x"]), 1)

    def test_select_options_use_workspace_ids_as_values(self):
        workspaces = self.service.ensure_default_workspaces()
        options = self.service.select_options()
        self.assertEqual(set(options), {workspace.id for workspace in workspaces})
        self.assertEqual(options[next(w.id for w in workspaces if w.name == "SovereignOS")], "SovereignOS")

    def test_workspace_archive_hides_but_preserves_data_and_restore_recovers_identity(self):
        self.service.ensure_default_workspaces()
        workspace = self.service.create_workspace("Recoverable Project", "Keep this work safe")
        saved = self.service.remember(workspace.id, "A private project decision")
        archived = self.service.archive_workspace(workspace.id)
        self.assertEqual(archived.id, workspace.id)
        self.assertNotIn(workspace.id, {item.id for item in self.service.list_workspaces()})
        self.assertEqual(self.service.list_archived_workspaces()[0].id, workspace.id)
        with self.assertRaises(ValueError):
            self.service.get_workspace(workspace.id)
        restored = self.service.restore_workspace(workspace.id)
        self.assertEqual(restored.id, workspace.id)
        self.assertEqual(self.service.get_workspace(workspace.id).name, "Recoverable Project")
        self.assertEqual(self.service.search(workspace.id, "private")[0].id, saved.id)

    def test_core_workspace_cannot_be_archived_and_last_active_workspace_is_protected(self):
        self.service.ensure_default_workspaces()
        general = next(item for item in self.service.list_workspaces() if item.name == "General")
        with self.assertRaisesRegex(ValueError, "Core workspaces"):
            self.service.archive_workspace(general.id)

    def test_archived_workspace_pauses_queued_missions_until_restored(self):
        self.service.ensure_default_workspaces()
        workspace = self.service.create_workspace("Paused Mission Workspace")
        mission = self.service.tasks.create_mission_job(
            workspace.id, "Queued development task", {"kind": "agent_task"}
        )
        self.service.archive_workspace(workspace.id)
        self.assertIsNone(self.service.tasks.claim_mission_job(workspace.id, "worker-paused"))
        self.service.restore_workspace(workspace.id)
        claimed = self.service.tasks.claim_mission_job(workspace.id, "worker-restored")
        self.assertEqual(claimed["id"], mission["id"])

    def test_workspace_with_running_mission_cannot_be_archived(self):
        self.service.ensure_default_workspaces()
        workspace = self.service.create_workspace("Running Mission Workspace")
        mission = self.service.tasks.create_mission_job(
            workspace.id, "Active task", {"kind": "agent_task"}
        )
        claimed = self.service.tasks.claim_mission_job(workspace.id, "worker-active")
        self.assertEqual(claimed["id"], mission["id"])
        with self.assertRaisesRegex(ValueError, "active execution"):
            self.service.archive_workspace(workspace.id)
        self.assertEqual(self.service.get_workspace(workspace.id).id, workspace.id)

    def test_last_active_workspace_cannot_be_archived(self):
        isolated = WorkspaceService(Path(self.temp.name) / "single.sqlite3")
        only = isolated.create_workspace("Only Workspace")
        with self.assertRaisesRegex(ValueError, "last active workspace"):
            isolated.archive_workspace(only.id)
        self.assertEqual([item.id for item in isolated.list_workspaces()], [only.id])

    def test_archived_workspace_name_cannot_be_recreated_until_restored(self):
        self.service.ensure_default_workspaces()
        workspace = self.service.create_workspace("Archived Name")
        self.service.archive_workspace(workspace.id)
        with self.assertRaisesRegex(ValueError, "in recovery"):
            self.service.create_workspace("Archived Name")
        restored = self.service.restore_workspace(workspace.id)
        self.assertEqual(restored.id, workspace.id)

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
