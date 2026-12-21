"""Tests for the shipped first-party workspace file plugin."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core.builtin_plugins import PLUGIN_ID, register_builtin_workspace_plugin
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginRuntime
from sovereign_core.store import TaskStore
from sovereign_core.workspaces import WorkspaceService


class BuiltinWorkspacePluginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "sovereign.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(
            item for item in self.workspaces.list_workspaces()
            if item.name == "Nikolai Creative Studio"
        )
        self.other_workspace = next(
            item for item in self.workspaces.list_workspaces()
            if item.name == "SmartFlow BW"
        )
        self.assertTrue(
            register_builtin_workspace_plugin(
                self.lifecycle, self.runtime, self.db_path
            )
        )

    def tearDown(self):
        self.temp.cleanup()

    def enable_capability(self, capability_id):
        self.lifecycle.install(self.workspace.id, PLUGIN_ID)
        self.lifecycle.set_permission(
            self.workspace.id, PLUGIN_ID, capability_id, True
        )
        self.lifecycle.set_enabled(self.workspace.id, PLUGIN_ID, True)

    def test_first_party_plugin_is_registered_but_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(PLUGIN_ID)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(
            {item["capability_id"] for item in metadata["capabilities"]},
            {"workspace.list_files", "workspace.read_file"},
        )
        self.assertIsNone(
            self.lifecycle.get_workspace_plugin(self.workspace.id, PLUGIN_ID)
        )

    def test_workspace_operations_plugin_is_separate_and_not_auto_installed(self):
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        metadata = self.lifecycle.get_registry_plugin(WORKSPACE_OPERATIONS_PLUGIN_ID)
        self.assertEqual(metadata["source_type"], "builtin")
        capabilities = {item["capability_id"]: item for item in metadata["capabilities"]}
        self.assertEqual(
            set(capabilities),
            {
                "workspace.search_files", "workspace.list_recovery_items", "workspace.list_document_versions",
                "workspace.create_note", "workspace.create_document", "workspace.update_note",
                "workspace.delete_note", "workspace.restore_note",
                "workspace.update_document", "workspace.delete_document", "workspace.restore_document",
                "workspace.restore_document_version",
                "workspace.draw_illustration", "workspace.pencil_sketch",
            },
        )
        self.assertEqual(capabilities["workspace.search_files"]["risk_level"], "low")
        self.assertEqual(capabilities["workspace.create_document"]["risk_level"], "medium")
        self.assertEqual(capabilities["workspace.delete_note"]["risk_level"], "high")
        self.assertIsNone(
            self.lifecycle.get_workspace_plugin(self.workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID)
        )

    def test_recovery_inventory_is_workspace_scoped_and_read_only(self):
        from sovereign_core.agent_tools import execute_workspace_tool, workspace_root
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID

        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, "workspace.list_recovery_items", True
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        root = workspace_root(self.db_path, self.workspace.id)
        note = root / "recoverable.md"
        note.write_text("private body is not returned", encoding="utf-8")
        import hashlib
        digest = hashlib.sha256(note.read_bytes()).hexdigest()
        execute_workspace_tool(
            "workspace.delete_note",
            {"path": "recoverable.md", "expected_sha256": digest},
            root,
        )
        items = self.runtime.invoke(
            self.workspace.id, plugin_id, "workspace.list_recovery_items", {},
            actor="test",
        )
        self.assertEqual(items["count"], 1)
        self.assertEqual(items["items"][0]["original_filename"], "recoverable.md")
        self.assertEqual(items["items"][0]["original_path"], "recoverable.md")
        self.assertNotIn("content", items["items"][0])
        # An uninstalled plugin is rejected before capability dispatch; no
        # workspace-local installation or permission is inferred from another
        # workspace's grant.
        with self.assertRaisesRegex(ValueError, "Plugin is not installed"):
            self.runtime.invoke(
                self.other_workspace.id, plugin_id, "workspace.list_recovery_items", {},
                actor="test",
            )

    def test_office_document_restore_rejects_symlinked_documents_directory(self):
        from pathlib import Path
        from unittest.mock import patch
        from sovereign_core.agent_tools import (
            _inside_workspace_office_document, workspace_root,
        )

        root = workspace_root(self.db_path, self.workspace.id)
        documents = root / "documents"
        documents.mkdir(exist_ok=True)
        target = documents / "brief.docx"
        target.write_bytes(b"workspace document")
        original_is_symlink = Path.is_symlink

        def report_documents_symlink(path):
            if path == documents:
                return True
            return original_is_symlink(path)

        with patch.object(Path, "is_symlink", report_documents_symlink):
            with self.assertRaisesRegex(ValueError, "documents folder cannot be a symbolic link"):
                _inside_workspace_office_document(root, "documents/brief.docx")

    def test_document_history_inventory_is_workspace_scoped_integrity_checked_and_metadata_only(self):
        import hashlib
        import json
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID

        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, "workspace.list_document_versions", True
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        root = workspace_root(self.db_path, self.workspace.id)
        history = root / ".history"
        history.mkdir(exist_ok=True)
        original_path = "documents/brief.docx"
        prior_bytes = b"private historical document bytes"
        stamp = "1790000000000000000"
        backup = history / (stamp + "-1234abcd-brief.docx")
        backup.write_bytes(prior_bytes)
        (history / (backup.name + ".meta.json")).write_text(json.dumps({
            "original_path": original_path,
            "sha256": hashlib.sha256(prior_bytes).hexdigest(),
            "format": "sovereign-workspace-document-history-v1",
        }), encoding="utf-8")
        # Corrupt backups and another document's history are never exposed.
        corrupt = history / (stamp + "-abcd1234-corrupt.docx")
        corrupt.write_bytes(b"tampered")
        (history / (corrupt.name + ".meta.json")).write_text(json.dumps({
            "original_path": original_path,
            "sha256": "0" * 64,
            "format": "sovereign-workspace-document-history-v1",
        }), encoding="utf-8")
        other = history / (stamp + "-deadbeef-other.docx")
        other.write_bytes(prior_bytes)
        (history / (other.name + ".meta.json")).write_text(json.dumps({
            "original_path": "documents/other.docx",
            "sha256": hashlib.sha256(prior_bytes).hexdigest(),
            "format": "sovereign-workspace-document-history-v1",
        }), encoding="utf-8")
        malformed = history / (stamp + "-facefeed-malformed.docx")
        malformed.write_bytes(prior_bytes)
        (history / (malformed.name + ".meta.json")).write_text("[]", encoding="utf-8")
        result = self.runtime.invoke(
            self.workspace.id, plugin_id, "workspace.list_document_versions",
            {"path": original_path}, actor="test",
        )
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["versions"][0]["history_path"], ".history/" + backup.name)
        self.assertEqual(result["versions"][0]["sha256"], hashlib.sha256(prior_bytes).hexdigest())
        self.assertNotIn("content", result["versions"][0])
        self.assertNotIn("data", result["versions"][0])
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(
                self.other_workspace.id, plugin_id, "workspace.list_document_versions",
                {"path": original_path}, actor="test",
            )

    def test_document_history_inventory_verifier_checks_bounded_metadata(self):
        from sovereign_core.agent_tools import verify_workspace_tool, workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        arguments = {"path": "documents/brief.docx"}
        valid = {
            "path": arguments["path"],
            "count": 1,
            "versions": [{
                "history_path": ".history/1790000000000000000-1234abcd-brief.docx",
                "original_path": arguments["path"],
                "bytes": 128,
                "saved_at": 1790000000.0,
                "sha256": "a" * 64,
            }],
        }
        passed, _, _ = verify_workspace_tool(
            "workspace.list_document_versions", arguments, valid, root
        )
        self.assertTrue(passed)
        invalid = dict(valid)
        invalid["versions"] = [dict(valid["versions"][0], history_path="../outside.docx")]
        passed, _, _ = verify_workspace_tool(
            "workspace.list_document_versions", arguments, invalid, root
        )
        self.assertFalse(passed)

    def test_restore_document_version_requires_approval_and_preserves_replaced_version(self):
        import hashlib
        import json
        from sovereign_core.agent_tools import (
            capture_document_history_version, execute_workspace_tool, workspace_root,
        )
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        from sovereign_core.plugin_runtime import PluginApprovalRequired

        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, "workspace.update_document", True
        )
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, "workspace.restore_document_version", True
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        root = workspace_root(self.db_path, self.workspace.id)
        created = execute_workspace_tool(
            "workspace.create_document",
            {"filename": "brief.docx", "content": "Original approved version"},
            root,
        )
        target = root / "documents" / "brief.docx"
        original = target.read_bytes()
        updated = execute_workspace_tool(
            "workspace.update_document",
            {
                "path": "documents/brief.docx",
                "content": "Current version before restore",
                "expected_sha256": hashlib.sha256(original).hexdigest(),
            },
            root,
        )
        current = target.read_bytes()
        history_path = updated["backup_path"]
        payload = {
            "history_path": history_path,
            "expected_sha256": capture_document_history_version(root, history_path),
        }
        with self.assertRaises(PluginApprovalRequired) as pending:
            self.runtime.invoke(
                self.workspace.id, plugin_id, "workspace.restore_document_version",
                payload, actor="test",
            )
        approval_id = pending.exception.approval_id
        request = self.tasks.get_plugin_approval_request(self.workspace.id, approval_id)
        self.assertEqual(request["risk_level"], "high")
        self.tasks.decide_plugin_approval_request(
            self.workspace.id, approval_id, "approved", decided_by="workspace_owner",
            note="Restore this exact historical document version.",
        )
        restored = self.runtime.invoke(
            self.workspace.id, plugin_id, "workspace.restore_document_version",
            payload, actor="test", approval_request_id=approval_id,
        )
        self.assertTrue(restored["restored"])
        self.assertTrue(restored["current_version_preserved"])
        self.assertTrue(restored["historical_version_retained"])
        self.assertEqual(target.read_bytes(), original)
        self.assertTrue((root / history_path).is_file())
        self.assertEqual((root / restored["backup_path"]).read_bytes(), current)
        self.assertEqual(self.tasks.get_plugin_approval_request(
            self.workspace.id, approval_id
        )["status"], "consumed")

    def test_restore_document_version_rejects_history_tampering_and_bad_packages(self):
        import hashlib
        import json
        from sovereign_core.agent_tools import (
            capture_document_history_version, execute_workspace_tool, workspace_root,
        )
        root = workspace_root(self.db_path, self.workspace.id)
        execute_workspace_tool(
            "workspace.create_document",
            {"filename": "tamper.docx", "content": "Original version"},
            root,
        )
        target = root / "documents" / "tamper.docx"
        original = target.read_bytes()
        updated = execute_workspace_tool(
            "workspace.update_document",
            {
                "path": "documents/tamper.docx", "content": "Current version",
                "expected_sha256": hashlib.sha256(original).hexdigest(),
            },
            root,
        )
        current = target.read_bytes()
        history_path = updated["backup_path"]
        expected = capture_document_history_version(root, history_path)
        historical = root / history_path
        historical.write_bytes(b"tampered package")
        with self.assertRaisesRegex(ValueError, "changed after approval"):
            execute_workspace_tool(
                "workspace.restore_document_version",
                {"history_path": history_path, "expected_sha256": expected},
                root,
            )
        self.assertEqual(target.read_bytes(), current)
        historical.write_bytes(original)
        metadata_path = historical.with_name(historical.name + ".meta.json")
        metadata_path.write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "must be an object"):
            capture_document_history_version(root, history_path)
        metadata_path.write_text(json.dumps({
            "original_path": "documents/redirected.docx",
            "sha256": hashlib.sha256(original).hexdigest(),
            "format": "sovereign-workspace-document-history-v1",
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "filename does not match"):
            capture_document_history_version(root, history_path)
        self.assertEqual(target.read_bytes(), current)
        bad_package = b"not a valid office package"
        historical.write_bytes(bad_package)
        metadata = {
            "original_path": "documents/tamper.docx",
            "sha256": hashlib.sha256(bad_package).hexdigest(),
            "format": "sovereign-workspace-document-history-v1",
        }
        metadata_path.write_text(json.dumps(metadata, sort_keys=True), encoding="utf-8")
        bad_package_approval = capture_document_history_version(root, history_path)
        with self.assertRaisesRegex(ValueError, "not a valid supported package"):
            execute_workspace_tool(
                "workspace.restore_document_version",
                {"history_path": history_path, "expected_sha256": bad_package_approval},
                root,
            )
        self.assertEqual(target.read_bytes(), current)

        # A ZIP with the required DOCX members is still unsafe if it carries VBA.
        import io
        import zipfile
        macro_buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original), "r") as source_archive:
            with zipfile.ZipFile(macro_buffer, "w", zipfile.ZIP_DEFLATED) as unsafe_archive:
                for member in source_archive.infolist():
                    unsafe_archive.writestr(member, source_archive.read(member.filename))
                unsafe_archive.writestr("word/vbaProject.bin", b"macro payload")
        macro_package = macro_buffer.getvalue()
        historical.write_bytes(macro_package)
        metadata["sha256"] = hashlib.sha256(macro_package).hexdigest()
        metadata_path.write_text(json.dumps(metadata, sort_keys=True), encoding="utf-8")
        macro_approval = capture_document_history_version(root, history_path)
        with self.assertRaisesRegex(ValueError, "Macro-bearing"):
            execute_workspace_tool(
                "workspace.restore_document_version",
                {"history_path": history_path, "expected_sha256": macro_approval},
                root,
            )
        self.assertEqual(target.read_bytes(), current)

    def test_restore_document_version_rejects_changed_current_document_after_approval_capture(self):
        import hashlib
        from sovereign_core.agent_tools import (
            capture_document_history_version, execute_workspace_tool, workspace_root,
        )
        root = workspace_root(self.db_path, self.workspace.id)
        execute_workspace_tool(
            "workspace.create_document",
            {"filename": "stale.docx", "content": "Prior version"},
            root,
        )
        target = root / "documents" / "stale.docx"
        original = target.read_bytes()
        updated = execute_workspace_tool(
            "workspace.update_document",
            {
                "path": "documents/stale.docx", "content": "Current version",
                "expected_sha256": hashlib.sha256(original).hexdigest(),
            },
            root,
        )
        history_path = updated["backup_path"]
        expected = capture_document_history_version(root, history_path)
        current = target.read_bytes()
        target.write_bytes(current + b"changed after approval")
        changed = target.read_bytes()
        with self.assertRaisesRegex(ValueError, "current document changed after approval"):
            execute_workspace_tool(
                "workspace.restore_document_version",
                {"history_path": history_path, "expected_sha256": expected},
                root,
            )
        self.assertEqual(target.read_bytes(), changed)

    def test_restore_document_version_rejects_unsafe_history_path(self):
        from sovereign_core.agent_tools import validate_tool_input
        with self.assertRaisesRegex(ValueError, "Choose one supported office document version"):
            validate_tool_input(
                "workspace.restore_document_version",
                {"history_path": ".history/1790000000000000000-1234abcd-../escape.docx"},
            )

    def test_workspace_operations_plugin_upgrades_13_to_15_without_new_grants(self):
        from sovereign_core.builtin_plugins import (
            WORKSPACE_OPERATIONS_CAPABILITIES, WORKSPACE_OPERATIONS_PLUGIN_ID,
            register_builtin_workspace_operations_plugin,
        )
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "workspace-operations-13.sqlite3"
            workspaces = WorkspaceService(db_path)
            workspaces.ensure_default_workspaces()
            lifecycle = PluginLifecycleStore(db_path)
            tasks = TaskStore(db_path)
            legacy_ids = {
                "workspace.search_files", "workspace.list_recovery_items",
                "workspace.create_note", "workspace.create_document",
                "workspace.update_note", "workspace.delete_note", "workspace.restore_note",
                "workspace.update_document", "workspace.delete_document", "workspace.restore_document",
                "workspace.draw_illustration", "workspace.pencil_sketch",
            }
            legacy_capabilities = [
                item for item in WORKSPACE_OPERATIONS_CAPABILITIES
                if item["capability_id"] in legacy_ids
            ]
            lifecycle.register(
                plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
                name="Sovereign Workspace Operations",
                version="1.3.0",
                source_type="builtin",
                capabilities=legacy_capabilities,
                manifest={"publisher": "SovereignOS", "trust": "first_party"},
            )
            workspace = workspaces.list_workspaces()[0]
            lifecycle.install(workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID)
            lifecycle.set_permission(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID,
                "workspace.create_note", True,
            )
            runtime = PluginRuntime(lifecycle, approval_store=tasks)
            self.assertTrue(register_builtin_workspace_operations_plugin(
                lifecycle, runtime, db_path
            ))
            registry = lifecycle.get_registry_plugin(WORKSPACE_OPERATIONS_PLUGIN_ID)
            installed = lifecycle.get_workspace_plugin(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID
            )
            self.assertEqual(registry["version"], "1.5.0")
            self.assertEqual(installed["installed_version"], "1.5.0")
            self.assertIs(installed["permissions"]["workspace.create_note"], True)
            self.assertIsNone(installed["permissions"].get("workspace.list_document_versions"))
            self.assertIsNone(installed["permissions"].get("workspace.restore_document_version"))

    def test_workspace_operations_plugin_upgrades_14_to_15_without_restore_grant(self):
        from sovereign_core.builtin_plugins import (
            WORKSPACE_OPERATIONS_CAPABILITIES, WORKSPACE_OPERATIONS_PLUGIN_ID,
            register_builtin_workspace_operations_plugin,
        )
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "workspace-operations-14.sqlite3"
            workspaces = WorkspaceService(db_path)
            workspaces.ensure_default_workspaces()
            lifecycle = PluginLifecycleStore(db_path)
            tasks = TaskStore(db_path)
            previous_ids = {
                item["capability_id"] for item in WORKSPACE_OPERATIONS_CAPABILITIES
                if item["capability_id"] != "workspace.restore_document_version"
            }
            previous_capabilities = [
                item for item in WORKSPACE_OPERATIONS_CAPABILITIES
                if item["capability_id"] in previous_ids
            ]
            lifecycle.register(
                plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
                name="Sovereign Workspace Operations",
                version="1.4.0",
                source_type="builtin",
                capabilities=previous_capabilities,
                manifest={"publisher": "SovereignOS", "trust": "first_party"},
            )
            workspace = workspaces.list_workspaces()[0]
            lifecycle.install(workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID)
            lifecycle.set_permission(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID,
                "workspace.list_document_versions", True,
            )
            runtime = PluginRuntime(lifecycle, approval_store=tasks)
            self.assertTrue(register_builtin_workspace_operations_plugin(
                lifecycle, runtime, db_path
            ))
            registry = lifecycle.get_registry_plugin(WORKSPACE_OPERATIONS_PLUGIN_ID)
            installed = lifecycle.get_workspace_plugin(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID
            )
            self.assertEqual(registry["version"], "1.5.0")
            self.assertEqual(installed["installed_version"], "1.5.0")
            self.assertIs(installed["permissions"]["workspace.list_document_versions"], True)
            self.assertIsNone(installed["permissions"].get("workspace.restore_document_version"))

    def test_restore_note_requires_exact_high_risk_approval_and_never_overwrites(self):
        import hashlib
        from sovereign_core.agent_tools import (
            capture_recovery_version, execute_workspace_tool, workspace_root,
        )
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        from sovereign_core.plugin_runtime import PluginApprovalRequired

        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, "workspace.restore_note", True
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        root = workspace_root(self.db_path, self.workspace.id)
        trash = root / ".trash"
        trash.mkdir(exist_ok=True)
        source = root / "Reports" / "recovered-brief.md"
        source.parent.mkdir()
        source.write_text("Original approved content", encoding="utf-8")
        original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        deleted = execute_workspace_tool(
            "workspace.delete_note",
            {"path": "Reports/recovered-brief.md", "expected_sha256": original_hash},
            root,
        )
        payload = {
            "trash_path": deleted["trash_path"],
            "expected_sha256": capture_recovery_version(root, deleted["trash_path"]),
        }
        with self.assertRaises(PluginApprovalRequired) as pending:
            self.runtime.invoke(
                self.workspace.id, plugin_id, "workspace.restore_note",
                payload, actor="test",
            )
        approval_id = pending.exception.approval_id
        request = self.tasks.get_plugin_approval_request(self.workspace.id, approval_id)
        self.assertEqual(request["risk_level"], "high")
        self.tasks.decide_plugin_approval_request(
            self.workspace.id, approval_id, "approved", decided_by="workspace_owner",
            note="Approve recovery of this exact note.",
        )
        restored = self.runtime.invoke(
            self.workspace.id, plugin_id, "workspace.restore_note",
            payload, actor="test", approval_request_id=approval_id,
        )
        target = root / "Reports" / "recovered-brief.md"
        self.assertTrue(restored["restored"])
        self.assertEqual(restored["path"], "Reports/recovered-brief.md")
        self.assertEqual(target.read_text(encoding="utf-8"), "Original approved content")
        self.assertFalse((root / deleted["trash_path"]).exists())
        self.assertEqual(self.tasks.get_plugin_approval_request(
            self.workspace.id, approval_id
        )["status"], "consumed")

    def test_restore_note_rejects_changed_recovery_metadata_after_approval_capture(self):
        import hashlib
        import json
        from sovereign_core.agent_tools import (
            capture_recovery_version, execute_workspace_tool, workspace_root,
        )

        root = workspace_root(self.db_path, self.workspace.id)
        source = root / "Reports" / "metadata-brief.md"
        source.parent.mkdir()
        source.write_text("approved bytes", encoding="utf-8")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        deleted = execute_workspace_tool(
            "workspace.delete_note",
            {"path": "Reports/metadata-brief.md", "expected_sha256": digest},
            root,
        )
        expected = capture_recovery_version(root, deleted["trash_path"])
        trash_file = root / deleted["trash_path"]
        metadata_file = trash_file.with_name(trash_file.name + ".meta.json")
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
        metadata["original_path"] = "Other/redirected.md"
        metadata_file.write_text(json.dumps(metadata, sort_keys=True), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "metadata changed after approval"):
            execute_workspace_tool(
                "workspace.restore_note",
                {"trash_path": deleted["trash_path"], "expected_sha256": expected},
                root,
            )
        self.assertFalse((root / "Other" / "redirected.md").exists())
        self.assertTrue(trash_file.is_file())

    def test_restore_note_refuses_to_overwrite_existing_file(self):
        import hashlib
        from sovereign_core.agent_tools import (
            capture_recovery_version, execute_workspace_tool, workspace_root,
        )

        root = workspace_root(self.db_path, self.workspace.id)
        source = root / "duplicate.md"
        source.write_text("recover me", encoding="utf-8")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        deleted = execute_workspace_tool(
            "workspace.delete_note",
            {"path": "duplicate.md", "expected_sha256": digest},
            root,
        )
        (root / "duplicate.md").write_text("newer file", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            execute_workspace_tool(
                "workspace.restore_note",
                {
                    "trash_path": deleted["trash_path"],
                    "expected_sha256": capture_recovery_version(root, deleted["trash_path"]),
                },
                root,
            )
        self.assertEqual((root / "duplicate.md").read_text(encoding="utf-8"), "newer file")
        self.assertTrue((root / deleted["trash_path"]).is_file())

    def test_existing_workspace_operations_plugin_upgrades_additively_without_new_grants(self):
        from sovereign_core.builtin_plugins import (
            WORKSPACE_OPERATIONS_CAPABILITIES, WORKSPACE_OPERATIONS_PLUGIN_ID,
            register_builtin_workspace_plugin,
        )

        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "legacy.sqlite3"
            workspaces = WorkspaceService(db_path)
            workspaces.ensure_default_workspaces()
            lifecycle = PluginLifecycleStore(db_path)
            tasks = TaskStore(db_path)
            legacy_ids = {
                "workspace.search_files", "workspace.create_note",
                "workspace.create_document", "workspace.update_note",
                "workspace.delete_note", "workspace.draw_illustration",
                "workspace.pencil_sketch",
            }
            legacy_capabilities = [
                item for item in WORKSPACE_OPERATIONS_CAPABILITIES
                if item["capability_id"] in legacy_ids
            ]
            lifecycle.register(
                plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
                name="Sovereign Workspace Operations",
                version="1.0.0",
                source_type="builtin",
                capabilities=legacy_capabilities,
                manifest={"publisher": "SovereignOS", "trust": "first_party"},
            )
            workspace = next(
                item for item in workspaces.list_workspaces()
                if item.name == "Nikolai Creative Studio"
            )
            lifecycle.install(workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID)
            lifecycle.set_permission(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID,
                "workspace.create_note", True,
            )
            runtime = PluginRuntime(lifecycle, approval_store=tasks)
            self.assertTrue(register_builtin_workspace_plugin(
                lifecycle, runtime, db_path
            ))
            registry = lifecycle.get_registry_plugin(WORKSPACE_OPERATIONS_PLUGIN_ID)
            installed = lifecycle.get_workspace_plugin(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID
            )
            self.assertEqual(registry["version"], "1.5.0")
            self.assertEqual(installed["installed_version"], "1.5.0")
            self.assertIs(installed["permissions"]["workspace.create_note"], True)
            self.assertIsNone(installed["permissions"].get("workspace.restore_note"))
            self.assertIsNone(installed["permissions"].get("workspace.list_recovery_items"))

    def test_workspace_operations_11_upgrade_adds_office_formats_without_grant_changes(self):
        from sovereign_core.builtin_plugins import (
            WORKSPACE_OPERATIONS_CAPABILITIES, WORKSPACE_OPERATIONS_PLUGIN_ID,
            register_builtin_workspace_operations_plugin,
        )
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "workspace-operations-11.sqlite3"
            workspaces = WorkspaceService(db_path)
            workspaces.ensure_default_workspaces()
            lifecycle = PluginLifecycleStore(db_path)
            tasks = TaskStore(db_path)
            legacy_ids = {
                "workspace.search_files", "workspace.list_recovery_items",
                "workspace.create_note", "workspace.create_document",
                "workspace.update_note", "workspace.delete_note", "workspace.restore_note",
                "workspace.draw_illustration", "workspace.pencil_sketch",
            }
            legacy_capabilities = [
                item for item in WORKSPACE_OPERATIONS_CAPABILITIES
                if item["capability_id"] in legacy_ids
            ]
            lifecycle.register(
                plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
                name="Sovereign Workspace Operations",
                version="1.1.0",
                source_type="builtin",
                capabilities=legacy_capabilities,
                manifest={"publisher": "SovereignOS", "trust": "first_party"},
            )
            workspace = workspaces.list_workspaces()[0]
            lifecycle.install(workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID)
            lifecycle.set_permission(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID,
                "workspace.create_note", True,
            )
            runtime = PluginRuntime(lifecycle, approval_store=tasks)
            self.assertTrue(register_builtin_workspace_operations_plugin(
                lifecycle, runtime, db_path
            ))
            registry = lifecycle.get_registry_plugin(WORKSPACE_OPERATIONS_PLUGIN_ID)
            installed = lifecycle.get_workspace_plugin(
                workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID
            )
            self.assertEqual(registry["version"], "1.5.0")
            self.assertEqual(installed["installed_version"], "1.5.0")
            self.assertIs(installed["permissions"]["workspace.create_note"], True)
            self.assertIsNone(installed["permissions"].get("workspace.create_document"))
            self.assertTrue(runtime.has_adapter(
                WORKSPACE_OPERATIONS_PLUGIN_ID, "workspace.create_document"
            ))

    def test_document_creation_requires_workspace_grant_and_exact_plugin_approval(self):
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, "workspace.create_document", True
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        payload = {"filename": "brief.odt", "content": "Approved document body"}
        with self.assertRaises(PluginApprovalRequired) as pending:
            self.runtime.invoke(
                self.workspace.id, plugin_id, "workspace.create_document", payload,
                actor="test",
            )
        approval_id = pending.exception.approval_id
        self.assertTrue(approval_id)
        request = self.tasks.get_plugin_approval_request(self.workspace.id, approval_id)
        self.assertEqual(request["status"], "pending")
        self.tasks.decide_plugin_approval_request(
            self.workspace.id, approval_id, "approved", decided_by="workspace_owner",
            note="Approved this exact document output.",
        )
        result = self.runtime.invoke(
            self.workspace.id, plugin_id, "workspace.create_document", payload,
            actor="test", approval_request_id=approval_id,
        )
        self.assertEqual(result["path"], "documents/brief.odt")
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "documents" / "brief.odt"
        self.assertTrue(target.is_file())
        self.assertEqual(self.tasks.get_plugin_approval_request(self.workspace.id, approval_id)["status"], "consumed")

    def test_docx_document_creation_is_approved_and_read_back_verified(self):
        import zipfile
        from sovereign_core.agent_tools import validate_tool_input
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        from sovereign_core.plugin_runtime import PluginApprovalRequired

        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, "workspace.create_document", True
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        payload = {
            "filename": "client-brief.docx",
            "content": "First paragraph & safe XML\nSecond paragraph",
        }
        self.assertEqual(
            validate_tool_input("workspace.create_document", payload), payload
        )
        with self.assertRaisesRegex(ValueError, r"odt, .docx, .xlsx or .pptx"):
            validate_tool_input(
                "workspace.create_document",
                {"filename": "unsafe.docm", "content": "not macro-enabled"},
            )
        with self.assertRaises(PluginApprovalRequired) as pending:
            self.runtime.invoke(
                self.workspace.id, plugin_id, "workspace.create_document", payload,
                actor="test",
            )
        approval_id = pending.exception.approval_id
        self.tasks.decide_plugin_approval_request(
            self.workspace.id, approval_id, "approved", decided_by="workspace_owner",
            note="Approve this exact DOCX output.",
        )
        result = self.runtime.invoke(
            self.workspace.id, plugin_id, "workspace.create_document", payload,
            actor="test", approval_request_id=approval_id,
        )
        self.assertEqual(result["format"], "DOCX")
        self.assertEqual(result["path"], "documents/client-brief.docx")
        target = (
            Path(self.temp.name) / "agent_workspace" / self.workspace.id
            / "documents" / "client-brief.docx"
        )
        with zipfile.ZipFile(target) as archive:
            document_xml = archive.read("word/document.xml").decode("utf-8")
            self.assertIn("First paragraph &amp; safe XML", document_xml)
            self.assertIn("Second paragraph", document_xml)
            self.assertIsNone(archive.testzip())
        self.assertEqual(
            self.tasks.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "consumed",
        )

    def test_xlsx_spreadsheet_creation_is_approved_and_verified(self):
        import zipfile
        from sovereign_core.agent_tools import validate_tool_input
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(self.workspace.id, plugin_id, "workspace.create_document", True)
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        payload = {"filename": "monthly-report.xlsx", "content": "Metric,Value\\nRevenue,1250\\nCosts,430"}
        self.assertEqual(validate_tool_input("workspace.create_document", payload), payload)
        with self.assertRaises(PluginApprovalRequired) as pending:
            self.runtime.invoke(self.workspace.id, plugin_id, "workspace.create_document", payload, actor="test")
        approval_id = pending.exception.approval_id
        self.tasks.decide_plugin_approval_request(self.workspace.id, approval_id, "approved", decided_by="workspace_owner", note="Approve this exact spreadsheet output.")
        result = self.runtime.invoke(self.workspace.id, plugin_id, "workspace.create_document", payload, actor="test", approval_request_id=approval_id)
        self.assertEqual(result["format"], "XLSX")
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "documents" / "monthly-report.xlsx"
        with zipfile.ZipFile(target) as archive:
            self.assertIsNone(archive.testzip())
            sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("Revenue", sheet)
            self.assertIn("1250", sheet)
        from sovereign_core.api import open_workspace_document
        verified = open_workspace_document(target.parent.parent, "documents/monthly-report.xlsx", launch=False)
        self.assertEqual(verified["format"], "XLSX")
        from sovereign_core.agent_tools import verify_workspace_tool
        self.assertTrue(verify_workspace_tool(
            "workspace.create_document", payload, result, target.parent.parent
        )[0])
        self.assertFalse(verified["opened"])

    def test_pptx_presentation_creation_is_approved_and_verified(self):
        import zipfile
        from sovereign_core.agent_tools import validate_tool_input
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(self.workspace.id, plugin_id, "workspace.create_document", True)
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        payload = {"filename": "project-brief.pptx", "content": "SovereignOS\\nReliable local-first execution\\nWorkspace-safe delivery"}
        self.assertEqual(validate_tool_input("workspace.create_document", payload), payload)
        with self.assertRaises(PluginApprovalRequired) as pending:
            self.runtime.invoke(self.workspace.id, plugin_id, "workspace.create_document", payload, actor="test")
        approval_id = pending.exception.approval_id
        self.tasks.decide_plugin_approval_request(self.workspace.id, approval_id, "approved", decided_by="workspace_owner", note="Approve this exact presentation.")
        result = self.runtime.invoke(self.workspace.id, plugin_id, "workspace.create_document", payload, actor="test", approval_request_id=approval_id)
        self.assertEqual(result["format"], "PPTX")
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "documents" / "project-brief.pptx"
        with zipfile.ZipFile(target) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("ppt/presentation.xml", archive.namelist())
            slide = archive.read("ppt/slides/slide1.xml").decode("utf-8")
            self.assertIn("SovereignOS", slide)
            self.assertIn("Workspace-safe delivery", slide)
        from sovereign_core.api import open_workspace_document
        verified = open_workspace_document(target.parent.parent, "documents/project-brief.pptx", launch=False)
        self.assertEqual(verified["format"], "PPTX")
        from sovereign_core.agent_tools import verify_workspace_tool
        self.assertTrue(verify_workspace_tool(
            "workspace.create_document", payload, result, target.parent.parent
        )[0])
        self.assertFalse(verified["opened"])

    def test_workspace_file_listing_and_read_are_scoped_and_permissioned(self):
        from sovereign_core.agent_tools import workspace_root

        root = workspace_root(self.db_path, self.workspace.id)
        (root / "brief.md").write_text("Private workspace brief", encoding="utf-8")
        self.enable_capability("workspace.list_files")
        listed = self.runtime.invoke(
            self.workspace.id, PLUGIN_ID, "workspace.list_files", {}
        )
        self.assertEqual(listed["files"], ["brief.md"])

        # Listing permission does not silently grant the separate read capability.
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, PLUGIN_ID, "workspace.read_file",
                {"path": "brief.md"},
            )

        self.lifecycle.set_permission(
            self.workspace.id, PLUGIN_ID, "workspace.read_file", True
        )
        read = self.runtime.invoke(
            self.workspace.id, PLUGIN_ID, "workspace.read_file",
            {"path": "brief.md"},
        )
        self.assertEqual(read["content"], "Private workspace brief")

        other_root = workspace_root(self.db_path, self.other_workspace.id)
        (other_root / "other.md").write_text("Other workspace", encoding="utf-8")
        other_files = [item.name for item in other_root.rglob("*.md")]
        self.assertEqual(other_files, ["other.md"])
        self.assertNotIn("brief.md", other_files)

    def test_adapter_rejects_path_traversal_and_oversized_plugin_reads(self):
        self.enable_capability("workspace.read_file")
        with self.assertRaises(ValueError):
            self.runtime.invoke(
                self.workspace.id, PLUGIN_ID, "workspace.read_file",
                {"path": "../outside.md"},
            )

        from sovereign_core.agent_tools import workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        (root / "large.md").write_text("x" * 48_001, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "48 KB"):
            self.runtime.invoke(
                self.workspace.id, PLUGIN_ID, "workspace.read_file",
                {"path": "large.md"},
            )

    def test_reserved_plugin_collision_does_not_activate_untrusted_metadata(self):
        temp = Path(self.temp.name) / "collision.sqlite3"
        workspaces = WorkspaceService(temp)
        workspaces.ensure_default_workspaces()
        tasks = TaskStore(temp)
        lifecycle = PluginLifecycleStore(temp)
        lifecycle.register(
            plugin_id=PLUGIN_ID,
            name="Operator Supplied Collision",
            version="9.9.9",
            source_type="external",
            capabilities=[{
                "capability_id": "workspace.read_file",
                "execution_target": "local",
                "risk_level": "low",
                "contract": {},
            }],
        )
        runtime = PluginRuntime(lifecycle, approval_store=tasks)
        self.assertFalse(
            register_builtin_workspace_plugin(lifecycle, runtime, temp)
        )
        self.assertEqual(
            lifecycle.get_registry_plugin(PLUGIN_ID)["name"],
            "Operator Supplied Collision",
        )
        self.assertFalse(runtime.has_adapter(PLUGIN_ID, "workspace.read_file"))


if __name__ == "__main__":
    unittest.main()


    def test_office_document_update_preserves_previous_bytes_and_checks_version(self):
        import hashlib
        from sovereign_core.agent_tools import execute_workspace_tool, workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        created = execute_workspace_tool("workspace.create_document",
            {"filename": "brief.docx", "content": "Original brief"}, root)
        path = root / created["path"]
        original = path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        updated = execute_workspace_tool("workspace.update_document",
            {"path": created["path"], "content": "Revised brief", "expected_sha256": digest}, root)
        backup = root / updated["backup_path"]
        self.assertTrue(updated["updated"])
        self.assertTrue(updated["previous_version_preserved"])
        from sovereign_core.agent_tools import verify_workspace_tool
        self.assertTrue(verify_workspace_tool(
            "workspace.update_document",
            {"path": created["path"], "content": "Revised brief", "expected_sha256": digest},
            updated, root,
        )[0])
        self.assertEqual(backup.read_bytes(), original)
        self.assertNotEqual(path.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "changed after approval"):
            execute_workspace_tool("workspace.update_document",
                {"path": created["path"], "content": "Stale edit", "expected_sha256": digest}, root)

    def test_office_document_delete_and_restore_are_recoverable_and_never_overwrite(self):
        from sovereign_core.agent_tools import (
            capture_document_version, capture_document_recovery_version,
            execute_workspace_tool, workspace_root,
        )
        root = workspace_root(self.db_path, self.workspace.id)
        created = execute_workspace_tool("workspace.create_document",
            {"filename": "restore-me.xlsx", "content": "Name,Value\nAlpha,1"}, root)
        original = (root / created["path"]).read_bytes()
        digest = capture_document_version(root, created["path"])
        delete_arguments = {"path": created["path"], "expected_sha256": digest}
        deleted = execute_workspace_tool("workspace.delete_document", delete_arguments, root)
        from sovereign_core.agent_tools import verify_workspace_tool
        self.assertTrue(verify_workspace_tool(
            "workspace.delete_document", delete_arguments, deleted, root
        )[0])
        self.assertFalse((root / created["path"]).exists())
        self.assertEqual((root / deleted["trash_path"]).read_bytes(), original)
        recovery_digest = capture_document_recovery_version(root, deleted["trash_path"])
        (root / created["path"]).write_bytes(b"newer file")
        with self.assertRaises(FileExistsError):
            execute_workspace_tool("workspace.restore_document",
                {"trash_path": deleted["trash_path"], "expected_sha256": recovery_digest}, root)
        self.assertEqual((root / created["path"]).read_bytes(), b"newer file")
        self.assertTrue((root / deleted["trash_path"]).is_file())
        (root / created["path"]).unlink()
        restore_arguments = {"trash_path": deleted["trash_path"], "expected_sha256": recovery_digest}
        restored = execute_workspace_tool("workspace.restore_document", restore_arguments, root)
        self.assertTrue(verify_workspace_tool(
            "workspace.restore_document", restore_arguments, restored, root
        )[0])
        self.assertTrue(restored["restored"])
        self.assertEqual((root / created["path"]).read_bytes(), original)
        self.assertFalse((root / deleted["trash_path"]).exists())

    def test_office_document_crud_capabilities_require_individual_grants_and_approval(self):
        from sovereign_core.builtin_plugins import WORKSPACE_OPERATIONS_PLUGIN_ID
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        plugin_id = WORKSPACE_OPERATIONS_PLUGIN_ID
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        for capability_id, payload in (
            ("workspace.update_document", {"path": "documents/brief.docx", "content": "replacement"}),
            ("workspace.delete_document", {"path": "documents/brief.docx"}),
            ("workspace.restore_document", {"trash_path": ".trash/12345678-abcdef12-brief.docx"}),
        ):
            with self.subTest(capability=capability_id):
                with self.assertRaises((ValueError, PermissionError)):
                    self.runtime.invoke(self.workspace.id, plugin_id, capability_id, payload, actor="test")
                self.lifecycle.set_permission(self.workspace.id, plugin_id, capability_id, True)
                with self.assertRaises(PluginApprovalRequired):
                    self.runtime.invoke(self.workspace.id, plugin_id, capability_id, payload, actor="test")
                self.lifecycle.set_permission(self.workspace.id, plugin_id, capability_id, False)


    def test_recovery_inventory_includes_office_documents_without_exposing_contents(self):
        from sovereign_core.agent_tools import execute_workspace_tool, workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        created = execute_workspace_tool("workspace.create_document",
            {"filename": "inventory.docx", "content": "Confidential document body"}, root)
        import hashlib
        execute_workspace_tool("workspace.delete_document",
            {"path": created["path"], "expected_sha256": hashlib.sha256((root / created["path"]).read_bytes()).hexdigest()}, root)
        items = execute_workspace_tool("workspace.list_recovery_items", {}, root)
        office_items = [item for item in items["items"] if item.get("kind") == "office_document"]
        self.assertEqual(len(office_items), 1)
        self.assertEqual(office_items[0]["original_path"], created["path"])
        self.assertNotIn("content", office_items[0])

    def test_workspace_operations_12_upgrade_adds_document_crud_without_new_grants(self):
        from sovereign_core.builtin_plugins import (
            WORKSPACE_OPERATIONS_CAPABILITIES, WORKSPACE_OPERATIONS_PLUGIN_ID,
            register_builtin_workspace_operations_plugin,
        )
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "workspace-operations-12.sqlite3"
            workspaces = WorkspaceService(db_path)
            workspaces.ensure_default_workspaces()
            lifecycle = PluginLifecycleStore(db_path)
            tasks = TaskStore(db_path)
            old_ids = {
                "workspace.search_files", "workspace.list_recovery_items",
                "workspace.create_note", "workspace.create_document",
                "workspace.update_note", "workspace.delete_note", "workspace.restore_note",
                "workspace.draw_illustration", "workspace.pencil_sketch",
            }
            old_capabilities = [item for item in WORKSPACE_OPERATIONS_CAPABILITIES
                                if item["capability_id"] in old_ids]
            lifecycle.register(plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
                name="Sovereign Workspace Operations", version="1.2.0",
                source_type="builtin", capabilities=old_capabilities,
                manifest={"publisher": "SovereignOS", "trust": "first_party"})
            workspace = workspaces.list_workspaces()[0]
            lifecycle.install(workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID)
            lifecycle.set_permission(workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID,
                "workspace.create_note", True)
            runtime = PluginRuntime(lifecycle, approval_store=tasks)
            self.assertTrue(register_builtin_workspace_operations_plugin(lifecycle, runtime, db_path))
            registry = lifecycle.get_registry_plugin(WORKSPACE_OPERATIONS_PLUGIN_ID)
            installed = lifecycle.get_workspace_plugin(workspace.id, WORKSPACE_OPERATIONS_PLUGIN_ID)
            self.assertEqual(registry["version"], "1.5.0")
            self.assertEqual(installed["installed_version"], "1.5.0")
            self.assertIs(installed["permissions"]["workspace.create_note"], True)
            for capability in ("workspace.update_document", "workspace.delete_document", "workspace.restore_document"):
                self.assertIsNone(installed["permissions"].get(capability))
                self.assertTrue(runtime.has_adapter(WORKSPACE_OPERATIONS_PLUGIN_ID, capability))


class BuiltinBrowserPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import (
            BROWSER_PLUGIN_ID, register_builtin_browser_plugin,
        )
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "browser.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = self.workspaces.list_workspaces()[0]
        self.plugin_id = BROWSER_PLUGIN_ID
        self.assertTrue(register_builtin_browser_plugin(self.lifecycle, self.runtime))

    def tearDown(self):
        self.temp.cleanup()

    def test_public_web_reader_is_separately_registered_and_workspace_granted(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import (
            BROWSER_READER_PLUGIN_ID, register_builtin_browser_reader_plugin,
        )
        from sovereign_core.plugin_runtime import PluginExecutionContext
        self.assertTrue(register_builtin_browser_reader_plugin(self.lifecycle, self.runtime))
        metadata = self.lifecycle.get_registry_plugin(BROWSER_READER_PLUGIN_ID)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "low")
        self.assertIsNone(
            self.lifecycle.get_workspace_plugin(self.workspace.id, BROWSER_READER_PLUGIN_ID)
        )
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=BROWSER_READER_PLUGIN_ID,
            capability_id="browser.read_public_page", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="low", contract={},
        )
        expected = {
            "url": "https://example.com", "title": "Example",
            "text": "Public page", "truncated": False,
        }
        with patch("sovereign_core.safe_web_reader.fetch_public_page_text", return_value=expected) as reader:
            result = self.runtime._adapters[(BROWSER_READER_PLUGIN_ID, "browser.read_public_page")].execute(
                context, {"url": "https://example.com"}
            )
        reader.assert_called_once_with("https://example.com")
        self.assertEqual(result["content_trust"], "untrusted_external_web_content")
        self.assertFalse(result["cookies_sent"])
        self.assertFalse(result["scripts_executed"])

    def test_browser_plugin_is_first_party_medium_risk_and_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(self.plugin_id)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(metadata["capabilities"][0]["capability_id"], "browser.open_url")
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
        self.assertIsNone(self.lifecycle.get_workspace_plugin(self.workspace.id, self.plugin_id))

    def test_browser_url_validation_and_open_are_narrow(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import BrowserOpenUrlAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="browser.open_url", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium",
            contract={},
        )
        adapter = BrowserOpenUrlAdapter()
        with patch("webbrowser.open_new_tab", return_value=True) as opened:
            result = adapter.execute(context, {"url": "https://example.com/path?q=1"})
        self.assertEqual(result["status"], "opened")
        self.assertFalse(result["page_access"])
        opened.assert_called_once_with("https://example.com/path?q=1")
        for url in (
            "javascript:alert(1)", "file:///C:/secret.txt",
            "https://user:password@example.com", "https://example.com\\n",
            "https://", "ftp://example.com",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                adapter.execute(context, {"url": url})
        with self.assertRaises(ValueError):
            adapter.execute(context, {"url": "https://example.com", "extra": "ignored"})


    def test_browser_read_only_mode_uses_safe_text_reader_without_launching_browser(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import BrowserOpenUrlAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="browser.open_url", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        expected = {"url": "https://example.com", "title": "Example", "text": "Read-only page", "truncated": False}
        with patch("sovereign_core.safe_web_reader.fetch_public_page_text", return_value=expected) as reader, patch("webbrowser.open_new_tab") as opened:
            result = BrowserOpenUrlAdapter().execute(context, {"url": "https://example.com", "mode": "read_only"})
        reader.assert_called_once_with("https://example.com")
        opened.assert_not_called()
        self.assertTrue(result["read_only"])
        self.assertFalse(result["browser_credentials_accessed"])
        self.assertFalse(result["cookies_sent"])
        self.assertEqual(result["text"], "Read-only page")
        self.assertEqual(result["content_trust"], "untrusted_external_web_content")


    def test_browser_invocation_is_blocked_without_workspace_grant(self):
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(
                self.workspace.id, self.plugin_id, "browser.open_url",
                {"url": "https://example.com"},
            )

    def test_browser_launch_creates_durable_approval_after_workspace_grant(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.plugin_id, "browser.open_url", True,
            note="Workspace owner granted browser URL opening",
        )
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired) as raised:
            self.runtime.invoke(
                self.workspace.id, self.plugin_id, "browser.open_url",
                {"url": "https://example.com"},
            )
        self.assertTrue(raised.exception.approval_id)



class BuiltinPaintPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import PAINT_PLUGIN_ID, register_builtin_paint_plugin
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "paint.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(item for item in self.workspaces.list_workspaces()
                              if item.name == "Nikolai Creative Studio")
        self.plugin_id = PAINT_PLUGIN_ID
        self.assertTrue(register_builtin_paint_plugin(self.lifecycle, self.runtime, self.db_path))

    def tearDown(self):
        self.temp.cleanup()

    def test_paint_plugin_is_first_party_medium_risk_and_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(self.plugin_id)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(metadata["capabilities"][0]["capability_id"], "paint.open_workspace_image")
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
        self.assertIsNone(self.lifecycle.get_workspace_plugin(self.workspace.id, self.plugin_id))

    def test_paint_adapter_creates_safe_editable_copy_and_preserves_original(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        paint_dir = root / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        source_file = paint_dir / "source.bmp"
        original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        source_file.write_bytes(original)
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
            with patch("subprocess.Popen", return_value=type("Process", (), {"pid": 123})()) as launch:
                result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                    context, {"path": "paint/source.bmp"})
        self.assertEqual(result["status"], "opened")
        self.assertEqual(result["application"], "Microsoft Paint")
        self.assertTrue(result["original_preserved"])
        self.assertEqual(source_file.read_bytes(), original)
        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), original)
        self.assertTrue(result["editable_copy_path"].startswith("paint/source-paint-edit-"))
        self.assertFalse(launch.call_args.kwargs["shell"])
        with self.assertRaises(ValueError):
            PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                context, {"path": "../outside.bmp"})

    def test_paint_adapter_accepts_png_and_jpeg_without_modifying_originals(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct
        import zlib
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        png_header = (
            b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", 2, 3) + bytes([8, 2, 0, 0, 0])
        )
        png_bytes = png_header + struct.pack(">I", zlib.crc32(png_header[12:]) & 0xFFFFFFFF)
        jpeg_bytes = (
            b"\xff\xd8\xff\xc0" + struct.pack(">H", 17)
            + bytes([8]) + struct.pack(">HH", 3, 2) + bytes([3, 1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
            + b"\xff\xd9"
        )
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
            with patch("subprocess.Popen", return_value=type("Process", (), {"pid": 123})()):
                for name, content, image_format in (
                    ("photo.png", png_bytes, "PNG"), ("photo.jpg", jpeg_bytes, "JPG")
                ):
                    with self.subTest(name=name):
                        source = folder / name
                        source.write_bytes(content)
                        result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                            context, {"path": "paint/" + name}
                        )
                        self.assertEqual(result["image_format"], image_format)
                        self.assertEqual(source.read_bytes(), content)
                        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), content)

    def test_paint_open_requires_workspace_grant_and_durable_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(self.workspace.id, self.plugin_id,
                                "paint.open_workspace_image", {"path": "paint/source.bmp"})
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(self.workspace.id, self.plugin_id,
                                      "paint.open_workspace_image", True,
                                      note="Workspace owner approved Paint integration")
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired) as raised:
            self.runtime.invoke(self.workspace.id, self.plugin_id,
                                "paint.open_workspace_image", {"path": "paint/source.bmp"})
        self.assertTrue(raised.exception.approval_id)





class BuiltinEmailPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import EMAIL_PLUGIN_ID, register_builtin_email_plugin
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "email.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = self.workspaces.list_workspaces()[0]
        self.plugin_id = EMAIL_PLUGIN_ID
        self.assertTrue(register_builtin_email_plugin(self.lifecycle, self.runtime))

    def tearDown(self):
        self.temp.cleanup()

    def test_email_plugin_is_draft_only_and_requires_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(self.workspace.id, self.plugin_id, "email.compose_draft", True)
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired):
            self.runtime.invoke(self.workspace.id, self.plugin_id, "email.compose_draft", {
                "to": "person@example.com", "subject": "Hello", "body": "Draft only"
            })

    def test_email_adapter_opens_draft_without_sending(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import EmailComposeDraftAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="email.compose_draft", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        with patch("webbrowser.open", return_value=True) as opened:
            result = EmailComposeDraftAdapter().execute(context, {
                "to": "Person <person@example.com>", "subject": "Hello", "body": "A draft\nWith a second line"
            })
        self.assertEqual(result["status"], "draft_opened")
        self.assertFalse(result["message_sent"])
        self.assertFalse(result["inbox_accessed"])
        self.assertFalse(result["credentials_accessed"])
        self.assertIn("mailto:person@example.com", opened.call_args.args[0])

    def test_email_adapter_rejects_invalid_and_oversized_payloads(self):
        from sovereign_core.builtin_plugins import EmailComposeDraftAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="email.compose_draft", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        for payload in (
            {"to": "not-an-email", "subject": "Hi", "body": "Body"},
            {"to": "person@example.com", "subject": "Hi", "body": "x" * 4001},
            {"to": "person@example.com" + chr(13) + chr(10) + "Bcc:evil@example.com", "subject": "Hi", "body": "Body"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                EmailComposeDraftAdapter().execute(context, payload)


class BuiltinDocumentsPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import (
            DOCUMENTS_PLUGIN_ID, register_builtin_documents_plugin,
        )
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "documents.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(item for item in self.workspaces.list_workspaces()
                              if item.name == "Nikolai Creative Studio")
        self.plugin_id = DOCUMENTS_PLUGIN_ID
        self.assertTrue(register_builtin_documents_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))

    def tearDown(self):
        self.temp.cleanup()

    def test_document_helper_accepts_valid_macro_free_ooxml_formats(self):
        import zipfile
        import sovereign_core.api
        from sovereign_core.api import open_workspace_document
        root = self.temp.name
        documents = Path(root) / "documents"
        documents.mkdir(exist_ok=True)
        fixtures = {
            "report.docx": ("word/document.xml", b"<document/>"),
            "budget.xlsx": ("xl/workbook.xml", b"<workbook/>"),
            "slides.pptx": ("ppt/presentation.xml", b"<presentation/>"),
        }
        for filename, (member, payload) in fixtures.items():
            target = documents / filename
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr("[Content_Types].xml", b"<Types/>")
                archive.writestr(member, payload)
            with self.subTest(filename=filename):
                result = open_workspace_document(Path(root), "documents/" + filename, launch=False)
                self.assertFalse(result["opened"])
                self.assertEqual(result["format"], filename.rsplit(".", 1)[1].upper())

    def test_document_helper_rejects_macro_enabled_and_invalid_office_files(self):
        from sovereign_core.api import open_workspace_document
        with self.assertRaisesRegex(ValueError, "Supported formats"):
            open_workspace_document(Path(self.temp.name), "documents/macro.docm", launch=False)
        with self.assertRaisesRegex(ValueError, "Supported formats"):
            open_workspace_document(Path(self.temp.name), "documents/legacy.doc", launch=False)

    def test_document_helper_rejects_macro_payloads_and_archive_traversal(self):
        import zipfile
        from sovereign_core.api import open_workspace_document
        root = Path(self.temp.name)
        documents = root / "documents"
        documents.mkdir(exist_ok=True)
        macro = documents / "macro.docx"
        with zipfile.ZipFile(macro, "w") as archive:
            archive.writestr("[Content_Types].xml", b"<Types/>")
            archive.writestr("word/document.xml", b"<document/>")
            archive.writestr("word/vbaProject.bin", b"macro")
        with self.assertRaisesRegex(ValueError, "Macro-bearing"):
            open_workspace_document(root, "documents/macro.docx", launch=False)
        traversal = documents / "traversal.docx"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("[Content_Types].xml", b"<Types/>")
            archive.writestr("word/document.xml", b"<document/>")
            archive.writestr("../outside.txt", b"outside")
        with self.assertRaisesRegex(ValueError, "unsafe archive path"):
            open_workspace_document(root, "documents/traversal.docx", launch=False)


    def test_documents_plugin_is_first_party_medium_risk_and_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(self.plugin_id)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(
            metadata["capabilities"][0]["capability_id"],
            "documents.open_workspace_odt",
        )
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
        self.assertIsNone(self.lifecycle.get_workspace_plugin(
            self.workspace.id, self.plugin_id
        ))

    def test_document_adapter_uses_workspace_confined_integrity_checked_helper(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import OpenWorkspaceOdtAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="documents.open_workspace_odt", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        expected = {"opened": True, "file_name": "brief.odt",
                    "path": "agent_workspace/brief.odt", "process_id": 123}
        with patch("sovereign_core.api.open_workspace_document",
                   return_value=expected) as opener:
            result = OpenWorkspaceOdtAdapter(self.db_path).execute(
                context, {"path": "agent_workspace/brief.odt"}
            )
        self.assertEqual(result["status"], "opened")
        self.assertEqual(result["application"], "LibreOffice Writer")
        self.assertFalse(result["workspace_file_access_granted"])
        opener.assert_called_once()
        self.assertEqual(opener.call_args.args[1], "agent_workspace/brief.odt")
        for payload in (
            {"path": "../outside.odt"},
            {"path": "agent_workspace/secret.docx"},
            {"path": "agent_workspace/brief.odt", "extra": True},
        ):
            with self.subTest(payload=payload):
                with patch("sovereign_core.api.open_workspace_document",
                           side_effect=ValueError("invalid path")):
                    with self.assertRaises(ValueError):
                        OpenWorkspaceOdtAdapter(self.db_path).execute(
                            context, payload
                        )

    def test_document_open_requires_workspace_grant_and_durable_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(
                self.workspace.id, self.plugin_id,
                "documents.open_workspace_odt",
                {"path": "agent_workspace/brief.odt"},
            )
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.plugin_id,
            "documents.open_workspace_odt", True,
            note="Workspace owner approved single ODT opening",
        )
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired) as raised:
            self.runtime.invoke(
                self.workspace.id, self.plugin_id,
                "documents.open_workspace_odt",
                {"path": "agent_workspace/brief.odt"},
            )
        self.assertTrue(raised.exception.approval_id)



class BuiltinImageEditorPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import (
            register_builtin_gimp_plugin, register_builtin_krita_plugin,
        )
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "image-editors.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(item for item in self.workspaces.list_workspaces()
                              if item.name == "Nikolai Creative Studio")
        self.assertTrue(register_builtin_gimp_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))
        self.assertTrue(register_builtin_krita_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))

    def tearDown(self):
        self.temp.cleanup()

    def test_image_editors_are_fixed_first_party_medium_risk_and_not_auto_installed(self):
        for plugin_id, capability_id in (
            ("sovereign.gimp", "gimp.open_workspace_image"),
            ("sovereign.krita", "krita.open_workspace_image"),
        ):
            with self.subTest(plugin_id=plugin_id):
                metadata = self.lifecycle.get_registry_plugin(plugin_id)
                self.assertEqual(metadata["source_type"], "builtin")
                self.assertEqual(metadata["capabilities"][0]["capability_id"], capability_id)
                self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
                self.assertIsNone(self.lifecycle.get_workspace_plugin(
                    self.workspace.id, plugin_id
                ))

    def test_gimp_adapter_opens_only_verified_workspace_copy_and_preserves_original(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.gimp",
            capability_id="gimp.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        from sovereign_core.agent_tools import workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        original = folder / "sample.bmp"
        import struct
        bmp_header = struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
        dib_header = struct.pack(
            "<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0
        )
        original_bytes = bmp_header + dib_header + bytes(4)
        original.write_bytes(original_bytes)
        fake_process = type("Process", (), {"pid": 321})()
        with patch.object(WorkspaceImageEditorAdapter, "_executable",
                          return_value="C:/Program Files/GIMP/bin/gimp.exe"):
            with patch("subprocess.Popen", return_value=fake_process) as launch:
                result = WorkspaceImageEditorAdapter(
                    self.db_path, "gimp"
                ).execute(context, {"path": "paint/sample.bmp"})
        self.assertEqual(result["status"], "opened")
        self.assertEqual(result["application"], "GIMP")
        self.assertTrue(result["original_preserved"])
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertTrue((root / result["editable_copy_path"]).is_file())
        launch.assert_called_once()
        self.assertFalse(launch.call_args.kwargs["shell"])
        with self.assertRaises(ValueError):
            WorkspaceImageEditorAdapter(self.db_path, "gimp").execute(
                context, {"path": "../outside.bmp"}
            )


    def test_gimp_adapter_accepts_png_and_jpeg_and_preserves_exact_original_bytes(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.gimp",
            capability_id="gimp.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        import struct
        import zlib
        png_header = (
            b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", 2, 3) + bytes([8, 2, 0, 0, 0])
        )
        png_bytes = png_header + struct.pack(">I", zlib.crc32(png_header[12:]) & 0xFFFFFFFF)
        jpeg_bytes = (
            b"\xff\xd8\xff\xc0" + struct.pack(">H", 17)
            + bytes([8]) + struct.pack(">HH", 3, 2) + bytes([3, 1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
            + b"\xff\xd9"
        )
        with patch.object(WorkspaceImageEditorAdapter, "_executable",
                          return_value="C:/Program Files/GIMP/bin/gimp.exe"):
            with patch("subprocess.Popen", return_value=type("Process", (), {"pid": 321})()):
                for filename, payload_bytes, expected_format in (
                    ("photo.png", png_bytes, "PNG"),
                    ("photo.jpg", jpeg_bytes, "JPG"),
                ):
                    with self.subTest(filename=filename):
                        original = folder / filename
                        original.write_bytes(payload_bytes)
                        result = WorkspaceImageEditorAdapter(
                            self.db_path, "gimp"
                        ).execute(context, {"path": "paint/" + filename})
                        self.assertEqual(result["image_format"], expected_format)
                        self.assertTrue(result["original_preserved"])
                        self.assertEqual(original.read_bytes(), payload_bytes)
                        self.assertEqual(
                            (root / result["editable_copy_path"]).read_bytes(),
                            payload_bytes,
                        )

    def test_image_editor_rejects_mismatched_extension_and_oversized_dimensions(self):
        from sovereign_core.builtin_plugins import _verified_workspace_editor_image
        from sovereign_core.agent_tools import workspace_root
        import struct
        import zlib
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        fake_png = folder / "fake.png"
        fake_png.write_bytes(b"not a png file")
        with self.assertRaises(ValueError):
            _verified_workspace_editor_image(self.db_path, self.workspace.id, "paint/fake.png")
        png_header = (
            b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", 20001, 1) + bytes([8, 2, 0, 0, 0])
        )
        oversized = png_header + struct.pack(">I", zlib.crc32(png_header[12:]) & 0xFFFFFFFF)
        (folder / "oversized.png").write_bytes(oversized)
        with self.assertRaises(ValueError):
            _verified_workspace_editor_image(
                self.db_path, self.workspace.id, "paint/oversized.png"
            )


    def test_image_editor_requires_workspace_install_permission_and_action_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        plugin_id = "sovereign.krita"
        capability_id = "krita.open_workspace_image"
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(
                self.workspace.id, plugin_id, capability_id,
                {"path": "paint/example.bmp"},
            )
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, capability_id, True,
            note="Workspace owner approved single-image editing",
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        with self.assertRaises(PluginApprovalRequired):
            self.runtime.invoke(
                self.workspace.id, plugin_id, capability_id,
                {"path": "paint/example.bmp"},
            )
