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
from sovereign_core.github_developer import GitHubDeveloperService, register_builtin_github_developer_plugin
from sovereign_core.builtin_plugins import (
    register_builtin_documents_plugin, register_builtin_gimp_plugin,
    WorkspaceImageEditorAdapter,
)
from sovereign_core.agent_tools import execute_workspace_tool, workspace_root


class MemoryGitHubVault:
    def __init__(self):
        self.tokens = {}

    def put(self, workspace_id, token):
        self.tokens[workspace_id] = token

    def get(self, workspace_id):
        return self.tokens.get(workspace_id)

    def delete(self, workspace_id):
        self.tokens.pop(workspace_id, None)


class RegisteredAgentExecutionServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "tasks.sqlite3"
        self.store = TaskStore(self.db_path)
        self.workspace = self.store.create_workspace("Workspace A", "Private test workspace")
        self.other_workspace = self.store.create_workspace("Workspace B", "Separate test workspace")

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

    def test_read_only_tool_uses_shared_workspace_execution_and_verification(self):
        problem, step = self.create_task()
        result = execute_registered_step(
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
        result = execute_registered_step(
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
            "sovereign_core.agent_execution.execute_workspace_tool",
            side_effect=SystemExit("simulated interruption before read-only search"),
        ):
            with self.assertRaises(SystemExit):
                execute_registered_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )
        receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(receipt["status"], "executing")
        recovered = execute_registered_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id,
            recover_interrupted=True,
        )
        self.assertTrue(recovered["verified"])
        self.assertEqual(recovered["tool_result"]["matches"], ["Annual-Report.md"])
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "verified",
        )

    def test_approved_document_editor_handoff_uses_workspace_plugin_and_verifies_window(self):
        lifecycle = PluginLifecycleStore(self.db_path)
        runtime = PluginRuntime(lifecycle, approval_store=self.store)
        register_builtin_documents_plugin(lifecycle, runtime, self.db_path)
        lifecycle.install(self.workspace.id, "sovereign.documents")
        lifecycle.set_permission(
            self.workspace.id, "sovereign.documents",
            "documents.open_workspace_odt", True,
        )
        lifecycle.set_enabled(self.workspace.id, "sovereign.documents", True)
        root = workspace_root(self.db_path, self.workspace.id)
        execute_workspace_tool("workspace.create_document", {
            "filename": "brief.odt", "content": "# Approved brief\\nLocal document",
        }, root)
        problem, step = self.create_task(
            tool="documents.open_workspace_odt",
            arguments={"path": "documents/brief.odt"},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id,
            "approved", "Owner approved this local editor handoff.",
        )
        fake_process = type("FakeProcess", (), {"pid": 4321})()
        with (
            patch("sovereign_core.api.resolve_office_application",
                  return_value=("LibreOffice Writer", "/usr/bin/soffice")),
            patch("sovereign_core.api.subprocess.Popen", return_value=fake_process),
            patch("sovereign_core.api._wait_for_editor_document_window",
                  return_value="LibreOffice Writer - brief.odt"),
        ):
            result = execute_registered_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id,
                plugin_runtime=runtime,
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"]["status"], "opened")
        self.assertTrue(result["tool_result"]["window_verified"])
        self.assertFalse(result["tool_result"]["workspace_file_access_granted"])
        self.assertEqual(result["tool_result"]["path"], "documents/brief.odt")
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "verified",
        )

    def test_approved_gimp_handoff_preserves_source_and_verifies_editable_copy(self):
        from PIL import Image
        import hashlib

        lifecycle = PluginLifecycleStore(self.db_path)
        runtime = PluginRuntime(lifecycle, approval_store=self.store)
        register_builtin_gimp_plugin(lifecycle, runtime, self.db_path)
        lifecycle.install(self.workspace.id, "sovereign.gimp")
        lifecycle.set_permission(
            self.workspace.id, "sovereign.gimp", "gimp.open_workspace_image", True,
        )
        lifecycle.set_enabled(self.workspace.id, "sovereign.gimp", True)
        root = Path(self.temp.name) / "agent_workspace" / self.workspace.id
        images = root / "images"
        images.mkdir(parents=True)
        source = images / "source.png"
        Image.new("RGB", (12, 10), (20, 80, 160)).save(source, format="PNG")
        original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        problem, step = self.create_task(
            tool="gimp.open_workspace_image",
            arguments={"path": "images/source.png"},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id,
            "approved", "Owner approved opening this image in GIMP.",
        )
        fake_process = type("FakeProcess", (), {"pid": 5432})()
        with (
            patch.object(WorkspaceImageEditorAdapter, "_executable", return_value="/usr/bin/gimp"),
            patch("sovereign_core.builtin_plugins.subprocess.Popen", return_value=fake_process),
            patch("sovereign_core.builtin_plugins._wait_for_editor_document_window",
                  return_value="GIMP - source-gimp-edit"),
        ):
            result = execute_registered_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id,
                plugin_runtime=runtime,
            )
        receipt = result["tool_result"]
        self.assertTrue(result["verified"])
        self.assertEqual(receipt["status"], "opened")
        self.assertTrue(receipt["window_verified"])
        self.assertTrue(receipt["original_preserved"])
        self.assertEqual(receipt["source_sha256"], original_hash)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), original_hash)
        editable = root / receipt["editable_copy_path"]
        self.assertTrue(editable.is_file())
        self.assertEqual(
            hashlib.sha256(editable.read_bytes()).hexdigest(),
            receipt["editable_copy_sha256"],
        )
        self.assertFalse(receipt["workspace_file_access_granted"])

    def test_github_read_only_repository_inspection_runs_through_workspace_plugin_grants(self):
        lifecycle = PluginLifecycleStore(self.db_path)
        runtime = PluginRuntime(lifecycle, approval_store=self.store)
        service = GitHubDeveloperService(lifecycle, MemoryGitHubVault())
        register_builtin_github_developer_plugin(lifecycle, runtime, service)
        responses = {
            ("GET", "/user"): {"login": "sovereign-builder"},
            ("GET", "/repos/example/project"): {
                "default_branch": "main", "private": True,
                "description": "Test repository", "html_url": "https://github.com/example/project",
            },
        }
        with patch.object(
            GitHubDeveloperService, "_request",
            side_effect=lambda token, method, path, payload=None: responses[(method, path)],
        ):
            service.connect(self.workspace.id, "github_pat_" + "a" * 40, ["example/project"])
            lifecycle.set_permission(
                self.workspace.id, "sovereign.github.developer",
                "github.repository.inspect", True,
            )
            lifecycle.set_enabled(self.workspace.id, "sovereign.github.developer", True)
            problem, step = self.create_task(
                tool="github.repository.inspect",
                arguments={"repository": "example/project"},
            )
            result = execute_registered_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id,
                plugin_runtime=runtime,
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"]["default_branch"], "main")
        self.assertEqual(self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"], "verified")

    def test_agent_approved_github_branch_creation_uses_a_durable_plugin_approval(self):
        lifecycle = PluginLifecycleStore(self.db_path)
        runtime = PluginRuntime(lifecycle, approval_store=self.store)
        service = GitHubDeveloperService(lifecycle, MemoryGitHubVault())
        register_builtin_github_developer_plugin(lifecycle, runtime, service)
        responses = {
            ("GET", "/user"): {"login": "sovereign-builder"},
            ("GET", "/repos/example/project"): {
                "default_branch": "main", "private": True,
                "description": "Test repository", "html_url": "https://github.com/example/project",
            },
            ("GET", "/repos/example/project/commits/main"): {"sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
            ("POST", "/repos/example/project/git/refs"): {"object": {"sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}},
            ("GET", "/repos/example/project/git/ref/heads/sovereignos/task-1"): {
                "object": {"sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
            },
        }
        with patch.object(
            GitHubDeveloperService, "_request",
            side_effect=lambda token, method, path, payload=None: responses[(method, path)],
        ):
            service.connect(self.workspace.id, "github_pat_" + "b" * 40, ["example/project"])
            lifecycle.set_permission(
                self.workspace.id, "sovereign.github.developer",
                "github.branch.create", True,
            )
            lifecycle.set_enabled(self.workspace.id, "sovereign.github.developer", True)
            problem, step = self.create_task(
                tool="github.branch.create",
                arguments={
                    "repository": "example/project",
                    "branch": "sovereignos/task-1",
                    "base_ref": "main",
                },
                permission="external_effect",
            )
            self.store.update_step_status(step.id, "approved")
            self.store.record_approval_event(
                self.workspace.id, problem.id, step.id,
                "approved", "Owner approved this GitHub branch creation.",
            )
            result = execute_registered_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id,
                plugin_runtime=runtime,
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["tool_result"]["branch"], "sovereignos/task-1")
        receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(receipt["status"], "verified")
        requests = self.store.list_plugin_approval_requests(
            self.workspace.id, status="consumed"
        )
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["capability_id"], "github.branch.create")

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
            result = execute_registered_step(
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
            result = execute_registered_step(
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
                execute_registered_step(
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
            execute_registered_step(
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
            execute_registered_step(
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
            execute_registered_step(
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
            execute_registered_step(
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
            execute_registered_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )

        self.assertEqual(caught.exception.status_code, 403)
        self.assertIn("persisted approval decision", caught.exception.detail)
        self.assertFalse(target.exists())
        self.assertIsNone(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)
        )

    def test_approved_note_is_created_and_readback_verified(self):
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "approved.md", "content": "# Approved\nPersisted safely."},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id, "approved", "Owner approved the draft."
        )
        result = execute_registered_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(result["verified"])
        self.assertTrue(result["tool_result"]["created"])
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "approved.md"
        self.assertEqual(target.read_text(encoding="utf-8"), "# Approved\nPersisted safely.")
        receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(receipt["status"], "verified")
        replay = execute_registered_step(
            self.store, self.db_path, self.workspace.id, problem.id, step.id
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(target.read_text(encoding="utf-8"), "# Approved\nPersisted safely.")
        approvals = self.store.list_approval_events(self.workspace.id, problem.id)
        self.assertEqual([event["decision"] for event in approvals], ["approved"])

    def test_task_deliverables_expose_only_verified_workspace_file_outputs(self):
        problem, step = self.create_task(
            tool="workspace.create_note",
            arguments={"filename": "deliverable.md", "content": "Private body must not be returned."},
            permission="external_effect",
        )
        self.store.update_step_status(step.id, "approved")
        self.store.record_approval_event(
            self.workspace.id, problem.id, step.id, "approved", "Approved."
        )
        execute_registered_step(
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
            return execute_registered_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )

        with patch("sovereign_core.agent_execution.execute_workspace_tool", side_effect=blocking_tool):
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

        with patch("sovereign_core.agent_execution.execute_workspace_tool", side_effect=create_then_crash):
            with self.assertRaises(SystemExit):
                execute_registered_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )

        interrupted_receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(interrupted_receipt["status"], "executing")
        self.assertEqual(self.store.get_step(step.id).status, "running")

        recovered = execute_registered_step(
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

        with patch("sovereign_core.agent_execution.execute_workspace_tool", side_effect=create_then_crash):
            with self.assertRaises(SystemExit):
                execute_registered_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )
        target.write_text("A different file was placed here.", encoding="utf-8")

        with self.assertRaises(AgentStepExecutionError) as caught:
            execute_registered_step(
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
                execute_registered_step(
                    self.store, self.db_path, self.workspace.id, problem.id, step.id
                )
        receipt = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(receipt["status"], "effect_applied")
        recovered = execute_registered_step(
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
            execute_registered_step(
                self.store, self.db_path, self.workspace.id, problem.id, step.id
            )
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(self.store.get_step(step.id).status, "planned")


if __name__ == "__main__":
    unittest.main()
