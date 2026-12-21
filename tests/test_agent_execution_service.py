import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from pathlib import Path

from sovereign_core.agent_execution import AgentStepExecutionError, execute_registered_step
from sovereign_core.store import TaskStore
from sovereign_core.mailbox_security import MAILBOX_PLUGIN_ID, MailboxConnectionManager, register_builtin_mailbox_plugin
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginRuntime


class RegisteredAgentExecutionServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "tasks.sqlite3"
        self.store = TaskStore(self.db_path)
        self.workspace = self.store.create_workspace("Workspace A", "Private test workspace")
        self.other_workspace = self.store.create_workspace("Workspace B", "Separate test workspace")
        from sovereign_core.builtin_plugins import (
            WORKSPACE_OPERATIONS_PLUGIN_ID, register_builtin_workspace_plugin,
        )
        self.workspace_operations_plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.store)
        self.assertTrue(register_builtin_workspace_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))
        self.lifecycle.install(self.workspace.id, "sovereign.workspace-files")
        for capability_id in ("workspace.list_files", "workspace.read_file"):
            self.lifecycle.set_permission(
                self.workspace.id, "sovereign.workspace-files", capability_id, True
            )
        self.lifecycle.set_enabled(self.workspace.id, "sovereign.workspace-files", True)
        self.lifecycle.install(self.workspace.id, self.workspace_operations_plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.workspace_operations_plugin_id,
            "workspace.search_files", True,
        )
        self.lifecycle.set_enabled(self.workspace.id, self.workspace_operations_plugin_id, True)

    def run_step(self, *args, **kwargs):
        kwargs.setdefault("plugin_runtime", self.runtime)
        return execute_registered_step(*args, **kwargs)

    def enable_workspace_operation(self, capability_id):
        self.lifecycle.set_permission(
            self.workspace.id, self.workspace_operations_plugin_id, capability_id, True
        )

    def tearDown(self):
        self.temp.cleanup()

    def create_task(self, workspace=None, *, tool="workspace.list_files", arguments=None,
                    permission="read_only"):
        workspace = workspace or self.workspace
        problem = self.store.create_problem(workspace.id, "Test task", "Test registered tool execution")
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        step = self.store.add_plan_step(problem.id, 1, "Run registered workspace tool", permission)
        self.store.add_step_spec(
            step.id, tool, json.dumps(arguments or {}),
            "The scoped workspace tool result is verified.",
        )
        return problem, step

    def test_approved_office_document_handoff_uses_workspace_plugin(self):
        from sovereign_core.agent_tools import execute_workspace_tool, workspace_root
        from sovereign_core.builtin_plugins import (
            DOCUMENTS_PLUGIN_ID, register_builtin_documents_plugin,
        )
        self.assertTrue(register_builtin_documents_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))
        self.lifecycle.install(self.workspace.id, DOCUMENTS_PLUGIN_ID)
        self.lifecycle.set_permission(
            self.workspace.id, DOCUMENTS_PLUGIN_ID, "documents.open_workspace_odt", True
        )
        self.lifecycle.set_enabled(self.workspace.id, DOCUMENTS_PLUGIN_ID, True)
        root = workspace_root(self.db_path, self.workspace.id)
        created = execute_workspace_tool(
            "workspace.create_document",
            {"filename": "desktop-brief.odt", "content": "Approved desktop handoff"},
            root,
        )
        target = root / created["path"]
        import hashlib
        fake_open = {
            "opened": True, "file_name": target.name, "path": created["path"],
            "format": "ODT", "process_id": 731,
            "scope": "Active SovereignOS workspace only",
        }
        problem, step = self.create_task(
            tool="documents.open_workspace_odt",
            arguments={"path": created["path"]},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id, "approved",
            "Open this exact workspace document in LibreOffice.",
        )
        with patch("sovereign_core.api.open_workspace_document", return_value=fake_open) as opener:
            result = self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"]["application"], "LibreOffice Writer")
        self.assertEqual(
            result["tool_result"]["source_sha256"],
            hashlib.sha256(target.read_bytes()).hexdigest(),
        )
        self.assertFalse(result["tool_result"]["workspace_file_access_granted"])
        opener.assert_called_once_with(root, created["path"], launch=True)
        approvals = self.store.list_plugin_approval_requests(
            self.workspace.id, status="consumed"
        )
        self.assertTrue(any(
            item["plugin_id"] == DOCUMENTS_PLUGIN_ID
            and item["capability_id"] == "documents.open_workspace_odt"
            and item["status"] == "consumed"
            for item in approvals
        ))

    def test_approved_paint_handoff_opens_only_a_verified_editable_copy(self):
        import sys
        from sovereign_core.agent_tools import execute_workspace_tool, workspace_root
        from sovereign_core.builtin_plugins import (
            PAINT_PLUGIN_ID, register_builtin_paint_plugin,
        )
        self.assertTrue(register_builtin_paint_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))
        self.lifecycle.install(self.workspace.id, PAINT_PLUGIN_ID)
        self.lifecycle.set_permission(
            self.workspace.id, PAINT_PLUGIN_ID, "paint.open_workspace_image", True
        )
        self.lifecycle.set_enabled(self.workspace.id, PAINT_PLUGIN_ID, True)
        root = workspace_root(self.db_path, self.workspace.id)
        created = execute_workspace_tool(
            "workspace.draw_illustration",
            {
                "filename": "desktop-art.bmp", "width": 128, "height": 96,
                "background": "#10243A",
                "shapes": [{"type": "circle", "cx": 64, "cy": 48, "radius": 12, "fill": "#F2C078"}],
            },
            root,
        )
        problem, step = self.create_task(
            tool="paint.open_workspace_image",
            arguments={"path": created["path"]},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id, "approved",
            "Open this exact image in Microsoft Paint as a separate editable copy.",
        )
        class FakeProcess:
            pid = 732
        with patch("sovereign_core.builtin_plugins.shutil.which", return_value=sys.executable), patch(
            "sovereign_core.builtin_plugins.subprocess.Popen", return_value=FakeProcess()
        ):
            result = self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )
        self.assertTrue(result["verified"])
        output = result["tool_result"]
        self.assertEqual(output["application"], "Microsoft Paint")
        self.assertTrue(output["original_preserved"])
        self.assertFalse(output["workspace_file_access_granted"])
        self.assertNotEqual(output["source_path"], output["editable_copy_path"])
        self.assertTrue((root / output["source_path"]).is_file())
        self.assertTrue((root / output["editable_copy_path"]).is_file())
        self.assertEqual(output["source_sha256"], output["editable_copy_sha256"])

    def test_approved_document_update_runs_through_workspace_plugin_and_archives_old_version(self):
        import hashlib
        from sovereign_core.agent_tools import (
            capture_document_version, capture_document_recovery_version,
            execute_workspace_tool, workspace_root,
        )
        root = workspace_root(self.db_path, self.workspace.id)
        created = execute_workspace_tool(
            "workspace.create_document",
            {"filename": "approved-update.odt", "content": "Original document"},
            root,
        )
        expected = capture_document_version(root, created["path"])
        self.enable_workspace_operation("workspace.update_document")
        problem, step = self.create_task(
            tool="workspace.update_document",
            arguments={
                "path": created["path"], "content": "Approved replacement",
                "expected_sha256": expected,
            },
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id, "approved",
            "Owner approved this exact office document revision.",
        )
        result = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(result["verified"])
        output = result["tool_result"]
        self.assertTrue(output["updated"])
        self.assertEqual(output["previous_sha256"], expected)
        self.assertEqual(
            hashlib.sha256((root / created["path"]).read_bytes()).hexdigest(),
            output["sha256"],
        )
        self.assertTrue((root / output["backup_path"]).is_file())
        activity = self.store.list_task_activity(self.workspace.id, problem.id)
        self.assertNotIn("Approved replacement", json.dumps(activity))
        approvals = self.store.list_plugin_approval_requests(
            self.workspace.id, status="consumed"
        )
        self.assertTrue(any(
            item["plugin_id"] == self.workspace_operations_plugin_id
            and item["capability_id"] == "workspace.update_document"
            and item["status"] == "consumed"
            for item in approvals
        ))

        current_hash = capture_document_version(root, created["path"])
        self.enable_workspace_operation("workspace.archive_document")
        archive_problem, archive_step = self.create_task(
            tool="workspace.archive_document",
            arguments={"path": created["path"], "expected_sha256": current_hash},
            permission="high_impact",
        )
        self.store.update_step_status(archive_step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, archive_problem.id, archive_step.id, "approved",
            "Owner approved moving this document to recoverable workspace trash.",
        )
        archived = self.run_step(
            self.store, self.db_path, self.workspace.id,
            archive_problem.id, archive_step.id,
        )
        self.assertTrue(archived["verified"])
        self.assertTrue(archived["tool_result"]["recoverable"])
        self.assertFalse((root / created["path"]).exists())

        recovery_hash = capture_document_recovery_version(
            root, archived["tool_result"]["trash_path"]
        )
        self.enable_workspace_operation("workspace.restore_document")
        restore_problem, restore_step = self.create_task(
            tool="workspace.restore_document",
            arguments={
                "trash_path": archived["tool_result"]["trash_path"],
                "expected_sha256": recovery_hash,
            },
            permission="high_impact",
        )
        self.store.update_step_status(restore_step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, restore_problem.id, restore_step.id, "approved",
            "Owner approved restoring this exact recovery item.",
        )
        restored = self.run_step(
            self.store, self.db_path, self.workspace.id,
            restore_problem.id, restore_step.id,
        )
        self.assertTrue(restored["verified"])
        self.assertTrue(restored["tool_result"]["restored"])
        self.assertTrue((root / created["path"]).is_file())
        approvals = self.store.list_plugin_approval_requests(
            self.workspace.id, status="consumed"
        )
        self.assertTrue(any(
            item["capability_id"] == "workspace.archive_document" for item in approvals
        ))
        self.assertTrue(any(
            item["capability_id"] == "workspace.restore_document" for item in approvals
        ))

    def test_read_only_tool_uses_shared_workspace_execution_and_verification(self):
        problem, step = self.create_task()
        result = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(result["verified"])
        self.assertEqual(result["step"]["status"], "verified")
        self.assertEqual(result["tool_result"]["tool"], "workspace.list_files")
        self.assertEqual(self.store.get_problem(problem.id).status, "completed")

    def test_filename_search_summary_is_persisted_without_file_contents(self):
        root = Path(self.temp.name) / "agent_workspace" / self.workspace.id
        (root / "Reports").mkdir(parents=True)
        (root / "Reports" / "Annual-Report.md").write_text(
            "private report body must not enter activity summaries", encoding="utf-8"
        )
        problem, step = self.create_task(
            tool="workspace.search_files",
            arguments={"query": "annual", "limit": 10},
        )
        result = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"]["matches"], ["Reports/Annual-Report.md"])
        activity = self.store.list_task_activity(self.workspace.id, problem.id)
        tool_event = next(item for item in activity if item["event_type"] == "tool_run")
        self.assertIn("Reports/Annual-Report.md", tool_event["output_summary"])
        self.assertNotIn("private report body", tool_event["output_summary"])

    def test_interrupted_filename_search_recovers_without_duplicate_side_effect(self):
        root = Path(self.temp.name) / "agent_workspace" / self.workspace.id
        root.mkdir(parents=True)
        (root / "Annual-Report.md").write_text("private body", encoding="utf-8")
        problem, step = self.create_task(
            tool="workspace.search_files",
            arguments={"query": "annual", "limit": 5},
        )
        with patch(
            "sovereign_core.builtin_plugins.execute_workspace_tool",
            side_effect=SystemExit("simulated interruption before read-only search"),
        ):
            with self.assertRaises(SystemExit):
                self.run_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )
        receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(receipt["status"], "executing")
        recovered = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id,
            recover_interrupted=True,
        )
        self.assertTrue(recovered["verified"])
        self.assertEqual(recovered["tool_result"]["matches"], ["Annual-Report.md"])
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "verified",
        )

    def test_mailbox_agent_step_dispatches_through_workspace_plugin_grants(self):
        lifecycle = PluginLifecycleStore(self.db_path)
        manager = MailboxConnectionManager(vault=object())
        runtime = PluginRuntime(lifecycle, approval_store=self.store)
        self.assertTrue(register_builtin_mailbox_plugin(lifecycle, runtime, manager))
        lifecycle.install(self.workspace.id, MAILBOX_PLUGIN_ID)
        lifecycle.set_permission(self.workspace.id, MAILBOX_PLUGIN_ID, "mailbox.search_inbox", True)
        lifecycle.set_permission(self.workspace.id, MAILBOX_PLUGIN_ID, "mailbox.read_message", True)
        lifecycle.set_enabled(self.workspace.id, MAILBOX_PLUGIN_ID, True)
        expected = {
            "provider": "gmail", "count": 1,
            "messages": [{"id": "inbox-message-1", "subject": "Invoice", "snippet": "Invoice attached"}],
            "read_only": True, "content_trust": "untrusted_external_email",
        }
        problem, step = self.create_task(
            tool="mailbox.search_inbox",
            arguments={"provider": "gmail", "query": "subject:invoice", "limit": 5},
        )
        with patch.object(manager, "search", return_value=expected) as search:
            result = self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id,
                plugin_runtime=runtime,
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"], expected)
        search.assert_called_once_with(self.workspace.id, "gmail", "subject:invoice", 5)
        events = lifecycle.audit(self.workspace.id, MAILBOX_PLUGIN_ID)
        self.assertTrue(any(event["event_type"] == "execution_completed" for event in events))

    def test_public_web_reader_agent_step_uses_workspace_plugin_grant(self):
        from sovereign_core.builtin_plugins import (
            BROWSER_READER_PLUGIN_ID, register_builtin_browser_reader_plugin,
        )
        lifecycle = PluginLifecycleStore(self.db_path)
        runtime = PluginRuntime(lifecycle, approval_store=self.store)
        self.assertTrue(register_builtin_browser_reader_plugin(lifecycle, runtime))
        lifecycle.install(self.workspace.id, BROWSER_READER_PLUGIN_ID)
        lifecycle.set_permission(
            self.workspace.id, BROWSER_READER_PLUGIN_ID, "browser.read_public_page", True,
            note="Workspace owner explicitly enabled public web reading",
        )
        lifecycle.set_enabled(self.workspace.id, BROWSER_READER_PLUGIN_ID, True)
        expected = {
            "url": "https://example.com/report", "title": "Public report",
            "text": "Report contents", "truncated": False,
        }
        problem, step = self.create_task(
            tool="browser.read_public_page",
            arguments={"url": "https://example.com/report"},
        )
        with patch(
            "sovereign_core.safe_web_reader.fetch_public_page_text",
            return_value=expected,
        ) as reader:
            result = self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id,
                plugin_runtime=runtime,
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"]["content_trust"], "untrusted_external_web_content")
        reader.assert_called_once_with("https://example.com/report")
        self.assertTrue(any(
            event["event_type"] == "execution_completed"
            for event in lifecycle.audit(self.workspace.id, BROWSER_READER_PLUGIN_ID)
        ))
        activity = self.store.list_task_activity(self.workspace.id, problem.id)
        tool_event = next(item for item in activity if item["event_type"] == "tool_run")
        self.assertIn("Read public page https://example.com/report", tool_event["output_summary"])
        self.assertNotIn("Report contents", tool_event["output_summary"])

    def test_public_web_reader_agent_step_is_denied_without_workspace_grant(self):
        from sovereign_core.builtin_plugins import (
            BROWSER_READER_PLUGIN_ID, register_builtin_browser_reader_plugin,
        )
        lifecycle = PluginLifecycleStore(self.db_path)
        runtime = PluginRuntime(lifecycle, approval_store=self.store)
        self.assertTrue(register_builtin_browser_reader_plugin(lifecycle, runtime))
        problem, step = self.create_task(
            tool="browser.read_public_page",
            arguments={"url": "https://example.com/report"},
        )
        with patch("sovereign_core.safe_web_reader.fetch_public_page_text") as reader:
            with self.assertRaises(AgentStepExecutionError) as denied:
                self.run_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id,
                    plugin_runtime=runtime,
                )
        self.assertIn("Public web reader access was denied", denied.exception.detail)
        reader.assert_not_called()
        self.assertIsNone(
            lifecycle.get_workspace_plugin(self.workspace.id, BROWSER_READER_PLUGIN_ID)
        )

    def test_cross_workspace_task_reference_is_rejected(self):
        problem, step = self.create_task(self.workspace)
        with self.assertRaises(AgentStepExecutionError) as caught:
            self.run_step(
                self.store, self.db_path, self.other_workspace.id, problem.id, step.id
            )
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(self.store.get_step(step.id).status, "planned")

    def test_direct_step_execution_cannot_skip_unverified_predecessor(self):
        problem, first = self.create_task()
        second = self.store.add_plan_step(
            problem.id, 2, "Read a report after listing files", "read_only"
        )
        self.store.add_step_spec(
            second.id, "workspace.list_files", json.dumps({}),
            "The scoped workspace file listing is returned.",
        )

        with self.assertRaises(AgentStepExecutionError) as caught:
            self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, second.id
            )

        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn("Earlier plan steps must be verified", caught.exception.detail)
        self.assertEqual(self.store.get_step(first.id).status, "planned")
        self.assertEqual(self.store.get_step(second.id).status, "planned")
        self.assertIsNone(
            self.store.get_step_execution_receipt(self.workspace.id, second.id)
        )

    def test_execute_next_does_not_skip_a_first_step_without_a_registered_tool(self):
        problem = self.store.create_problem(
            self.workspace.id, "Ordered task", "The first step needs user input."
        )
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        first = self.store.add_plan_step(
            problem.id, 1, "Clarify the goal before using tools", "read_only"
        )
        second = self.store.add_plan_step(
            problem.id, 2, "List workspace files", "read_only"
        )
        self.store.add_step_spec(
            second.id, "workspace.list_files", json.dumps({}),
            "The scoped workspace file listing is returned.",
        )

        with self.assertRaises(AgentStepExecutionError) as caught:
            self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id
            )

        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self.store.get_step(first.id).status, "planned")
        self.assertEqual(self.store.get_step(second.id).status, "planned")

    def test_non_read_only_step_cannot_run_without_persisted_approval(self):
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "approved.md", "content": "Approved content"},
            permission="external_effect",
        )
        with self.assertRaises(AgentStepExecutionError) as caught:
            self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )
        self.assertEqual(caught.exception.status_code, 403)
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "approved.md"
        self.assertFalse(target.exists())

    def test_approved_status_without_persisted_decision_cannot_execute(self):
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "orphan-approval.md", "content": "Must not run"},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "orphan-approval.md"

        with self.assertRaises(AgentStepExecutionError) as caught:
            self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )

        self.assertEqual(caught.exception.status_code, 403)
        self.assertIn("persisted approval decision", caught.exception.detail)
        self.assertFalse(target.exists())
        self.assertIsNone(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)
        )

    def test_approved_note_is_created_and_readback_verified(self):
        self.enable_workspace_operation("workspace.create_note")
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "approved.md", "content": "# Approved\nPersisted safely."},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id, "approved", "Owner approved the draft."
        )
        result = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(result["verified"])
        self.assertTrue(result["tool_result"]["created"])
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "approved.md"
        self.assertEqual(target.read_text(encoding="utf-8"), "# Approved\nPersisted safely.")
        receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(receipt["status"], "verified")
        replay = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(target.read_text(encoding="utf-8"), "# Approved\nPersisted safely.")
        approvals = self.store.list_approval_events(self.workspace.id, problem.id)
        self.assertEqual([event["decision"] for event in approvals], ["approved"])

    def test_approved_document_generation_uses_plugin_runtime_and_is_verified(self):
        import zipfile
        self.enable_workspace_operation("workspace.create_document")
        problem, step = self.create_task(
            tool="workspace.create_document",
            arguments={
                "filename": "business-plan.odt",
                "content": "# Business plan\\nA complete approved work product.",
            },
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id,
            "approved", "Owner approved the document deliverable.",
        )
        result = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id,
        )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"]["path"], "documents/business-plan.odt")
        target = (
            Path(self.temp.name) / "agent_workspace" / self.workspace.id
            / "documents" / "business-plan.odt"
        )
        with zipfile.ZipFile(target) as archive:
            self.assertIn(b"Business plan", archive.read("content.xml"))
        approvals = self.store.list_plugin_approval_requests(
            self.workspace.id, status="consumed"
        )
        self.assertTrue(any(
            item["capability_id"] == "workspace.create_document"
            and item["status"] == "consumed"
            for item in approvals
        ))
        self.assertTrue(any(
            event["event_type"] == "execution_completed"
            for event in self.lifecycle.audit(
                self.workspace.id, self.workspace_operations_plugin_id
            )
        ))

    def test_approved_image_generation_step_uses_free_plugin_and_verifies_provenance(self):
        import hashlib
        import struct
        import zlib
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.image_generation import _write_provenance_manifest, CAPABILITY_ID, PLUGIN_ID
        from sovereign_core.builtin_plugins import register_builtin_ai_image_generation_plugin

        class FakeImageAdapter:
            execution_targets = frozenset({"cloud"})

            def __init__(self, db_path):
                self.db_path = Path(db_path)

            def execute(self, context, payload):
                context.check_cancelled()
                root = workspace_root(self.db_path, context.workspace_id)
                folder = root / "paint" / "ai-generated"
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / payload["filename"]
                def chunk(kind, data):
                    return (
                        struct.pack(">I", len(data)) + kind + data
                        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
                    )
                header = struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)
                image_bytes = (
                    b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                    + chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + bytes(6) for _ in range(3))))
                    + chunk(b"IEND", b"")
                )
                target.write_bytes(image_bytes)
                digest = hashlib.sha256(image_bytes).hexdigest()
                provenance = _write_provenance_manifest(
                    target, root, prompt=payload["prompt"], provider="Qwen",
                    model="Qwen-Image-2512", runtime="cloud", image_format="PNG",
                    width=2, height=3, data=image_bytes,
                    version_context={
                        "asset_id": "agent-image-asset", "version_number": 1,
                        "parent_asset_path": None, "parent_sha256": None,
                    },
                )
                return {
                    "status": "created", "provider": "Qwen", "model": "Qwen-Image-2512",
                    "runtime": "cloud", "path": target.relative_to(root).as_posix(),
                    "format": "PNG", "width": 2, "height": 3, "bytes": len(image_bytes),
                    "sha256": digest, "created": True, "read_back_verified": True,
                    "workspace_scoped": True, "cloud_processing_confirmed": True,
                    "paid_provider_contacted": False, "automatic_retry": False,
                    "parent_asset_path": None, "parent_sha256": None, **provenance,
                }

        from unittest.mock import patch
        with patch("sovereign_core.image_generation.QwenImageGenerationAdapter", FakeImageAdapter):
            self.assertTrue(register_builtin_ai_image_generation_plugin(
                self.lifecycle, self.runtime, self.db_path
            ))
        self.lifecycle.install(self.workspace.id, PLUGIN_ID)
        self.lifecycle.set_permission(self.workspace.id, PLUGIN_ID, CAPABILITY_ID, True)
        self.lifecycle.set_enabled(self.workspace.id, PLUGIN_ID, True)

        problem, step = self.create_task(
            tool="image.generate_cloud",
            arguments={
                "filename": "agent-image.png",
                "prompt": "A blue glass greenhouse",
                "confirm_cloud_processing": True,
            },
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id,
            "approved", "Owner approved hosted image generation and this exact prompt.",
        )
        result = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(result["verified"])
        self.assertTrue(result["tool_result"]["provenance_verified"])
        self.assertEqual(result["tool_result"]["provider"], "Qwen")
        self.assertFalse(result["tool_result"]["paid_provider_contacted"])
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["evidence_reference"],
            "paint/ai-generated/agent-image.png",
        )
        approvals = self.store.list_plugin_approval_requests(
            self.workspace.id, status="consumed"
        )
        self.assertTrue(any(
            item["plugin_id"] == PLUGIN_ID
            and item["capability_id"] == CAPABILITY_ID
            and item["status"] == "consumed"
            for item in approvals
        ))

        activity = self.store.list_task_activity(self.workspace.id, problem.id)
        self.assertNotIn("A blue glass greenhouse", json.dumps(activity))
        self.assertIn("[23 characters]", json.dumps(activity))
    def test_task_deliverables_expose_only_verified_workspace_file_outputs(self):
        self.enable_workspace_operation("workspace.create_note")
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "deliverable.md", "content": "Private body must not be returned."},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id, "approved", "Approved."
        )
        self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        outputs = self.store.list_task_deliverables(self.workspace.id, problem.id)
        self.assertEqual(len(outputs), 1)
        self.assertEqual(outputs[0]["path"], "deliverable.md")
        self.assertTrue(outputs[0]["verified"])
        self.assertTrue(outputs[0]["verification_evidence"])
        self.assertNotIn("content", outputs[0])
        with self.assertRaises(ValueError):
            self.store.list_task_deliverables(self.other_workspace.id, problem.id)

    def test_concurrent_execution_claims_step_only_once(self):
        problem, step = self.create_task()
        entered_tool = Event()
        release_tool = Event()
        calls = []

        def blocking_tool(tool_name, arguments, root):
            calls.append(tool_name)
            entered_tool.set()
            self.assertTrue(release_tool.wait(5), "test did not release the first executor")
            return {"tool": tool_name, "count": 0, "files": []}

        def execute():
            return self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )

        with patch("sovereign_core.builtin_plugins.execute_workspace_tool", side_effect=blocking_tool):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(execute)
                self.assertTrue(entered_tool.wait(5), "first executor never entered the tool")
                second = pool.submit(execute)
                try:
                    with self.assertRaises(AgentStepExecutionError) as caught:
                        second.result(timeout=5)
                    self.assertEqual(caught.exception.status_code, 409)
                finally:
                    release_tool.set()
                result = first.result(timeout=5)

        self.assertTrue(result["verified"])
        self.assertEqual(calls, ["workspace.list_files"])
        self.assertEqual(self.store.get_step(step.id).status, "verified")

    def test_crash_after_note_creation_is_reconciled_without_repeating_tool(self):
        self.enable_workspace_operation("workspace.create_note")
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "recovered.md", "content": "# Recovered\\nCreated before crash."},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(self.workspace.id, problem.id, step.id, "approved")
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "recovered.md"
        calls = []

        def create_then_crash(tool_name, arguments, root):
            calls.append(tool_name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(arguments["content"], encoding="utf-8")
            raise SystemExit("simulated process termination after side effect")

        with patch("sovereign_core.builtin_plugins.execute_workspace_tool", side_effect=create_then_crash):
            with self.assertRaises(SystemExit):
                self.run_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )

        interrupted_receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(interrupted_receipt["status"], "executing")
        self.assertEqual(self.store.get_step(step.id).status, "running")

        recovered = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id,
            recover_interrupted=True,
        )
        self.assertTrue(recovered["reconciled"])
        self.assertTrue(recovered["verified"])
        self.assertEqual(calls, ["workspace.create_note"])
        self.assertEqual(target.read_text(encoding="utf-8"), "# Recovered\\nCreated before crash.")
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "verified",
        )

    def test_receipt_conflict_never_overwrites_existing_file(self):
        self.enable_workspace_operation("workspace.create_note")
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "conflict.md", "content": "Approved original"},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(self.workspace.id, problem.id, step.id, "approved")
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "conflict.md"

        def create_then_crash(tool_name, arguments, root):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(arguments["content"], encoding="utf-8")
            raise SystemExit("simulated process termination")

        with patch("sovereign_core.builtin_plugins.execute_workspace_tool", side_effect=create_then_crash):
            with self.assertRaises(SystemExit):
                self.run_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )
        target.write_text("A different file was placed here.", encoding="utf-8")

        with self.assertRaises(AgentStepExecutionError) as caught:
            self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id,
                recover_interrupted=True,
            )
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(target.read_text(encoding="utf-8"), "A different file was placed here.")
        self.assertEqual(self.store.get_step(step.id).status, "blocked")
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "unknown",
        )

    def test_effect_applied_receipt_recovers_without_rerunning_read_tool(self):
        problem, step = self.create_task()
        with patch(
            "sovereign_core.agent_execution.verify_workspace_tool",
            side_effect=SystemExit("simulated crash before verification"),
        ):
            with self.assertRaises(SystemExit):
                self.run_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )
        receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(receipt["status"], "effect_applied")
        recovered = self.run_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id,
            recover_interrupted=True,
        )
        self.assertTrue(recovered["reconciled"])
        self.assertTrue(recovered["verified"])
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "verified",
        )

    def test_unknown_registered_tool_is_rejected_without_execution(self):
        problem, step = self.create_task(tool="shell.execute", arguments={"command": "whoami"})
        with self.assertRaises(AgentStepExecutionError) as caught:
            self.run_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(self.store.get_step(step.id).status, "planned")


if __name__ == "__main__":
    unittest.main()
