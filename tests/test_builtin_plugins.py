"""Tests for the shipped first-party workspace file plugin."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core.builtin_plugins import (
    PLUGIN_ID,
    WorkspaceFilesAdapter,
    register_builtin_workspace_plugin,
)
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginExecutionDenied, PluginRuntime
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
        self.assertNotIn("brief.md", [
            item for item in workspace_root(
                self.db_path, self.other_workspace.id
            ).rglob("*.md")
        ])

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
        TaskStore(temp)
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
        runtime = PluginRuntime(lifecycle)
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
