"""Regression tests for workspace-scoped plugin lifecycle and permissions."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core.store import TaskStore
from sovereign_core.workspaces import WorkspaceService
from sovereign_core.plugin_lifecycle import PluginLifecycleStore


class PluginLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "sovereign.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.store = PluginLifecycleStore(self.db_path)
        self.workspace_a = next(w for w in self.workspaces.list_workspaces()
                                 if w.name == "Nikolai Creative Studio")
        self.workspace_b = next(w for w in self.workspaces.list_workspaces()
                                 if w.name == "SmartFlow BW")
        self.store.register(
            plugin_id="notes.connector",
            name="Notes Connector",
            version="1.0.0",
            source_type="builtin",
            capabilities=[
                {"capability_id": "notes.read", "execution_target": "local",
                 "risk_level": "low", "contract": {"input": "object"}},
                {"capability_id": "notes.publish", "execution_target": "cloud",
                 "risk_level": "high", "contract": {"input": "object"}},
            ],
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_install_is_workspace_scoped_disabled_and_ungranted(self):
        installed = self.store.install(self.workspace_a.id, "notes.connector")
        self.assertEqual(installed["status"], "disabled")
        self.assertEqual(installed["permissions"], {})
        self.assertEqual(self.store.list_workspace_plugins(self.workspace_b.id), [])
        with self.assertRaisesRegex(ValueError, "Grant at least one"):
            self.store.set_enabled(self.workspace_a.id, "notes.connector", True)

    def test_permission_grant_enable_revoke_and_audit_are_workspace_local(self):
        self.store.install(self.workspace_a.id, "notes.connector")
        self.store.set_permission(self.workspace_a.id, "notes.connector", "notes.read", True)
        enabled = self.store.set_enabled(self.workspace_a.id, "notes.connector", True)
        self.assertEqual(enabled["status"], "enabled")
        self.assertEqual(self.store.list_workspace_plugins(self.workspace_b.id), [])
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.store.set_permission(
                self.workspace_b.id, "notes.connector", "notes.read", True
            )
        revoked = self.store.set_permission(
            self.workspace_a.id, "notes.connector", "notes.read", False,
            note="No longer required",
        )
        self.assertFalse(revoked["granted"])
        current = self.store.get_workspace_plugin(self.workspace_a.id, "notes.connector")
        self.assertEqual(current["status"], "disabled")
        events = self.store.audit(self.workspace_a.id, "notes.connector")
        self.assertEqual(
            [event["event_type"] for event in events[:3]],
            ["disabled", "permission_revoked", "enabled"],
        )

    def test_install_configuration_never_returns_values_and_rejects_secrets(self):
        with self.assertRaisesRegex(ValueError, "secret references"):
            self.store.install(
                self.workspace_a.id, "notes.connector",
                config={"api_token": "do-not-store-this"},
            )
        self.store.install(
            self.workspace_a.id, "notes.connector",
            config={"folder": "drafts", "mode": "read-only"},
        )
        result = self.store.get_workspace_plugin(self.workspace_a.id, "notes.connector")
        self.assertNotIn("config", result)
        updated = self.store.update_config(
            self.workspace_a.id, "notes.connector", {"folder": "approved"}
        )
        self.assertEqual(updated["config_keys"], ["folder"])

    def test_uninstall_removes_only_workspace_install_and_keeps_audit(self):
        self.store.install(self.workspace_a.id, "notes.connector")
        result = self.store.uninstall(self.workspace_a.id, "notes.connector")
        self.assertTrue(result["uninstalled"])
        self.assertIsNone(
            self.store.get_workspace_plugin(self.workspace_a.id, "notes.connector")
        )
        self.assertIsNone(
            self.store.get_workspace_plugin(self.workspace_b.id, "notes.connector")
        )
        events = self.store.audit(self.workspace_a.id, "notes.connector")
        self.assertEqual(events[0]["event_type"], "uninstalled")
        self.assertEqual(events[1]["event_type"], "installed")

    def test_registration_does_not_install_into_any_workspace(self):
        self.assertEqual(self.store.list_workspace_plugins(self.workspace_a.id), [])
        self.assertEqual(self.store.list_workspace_plugins(self.workspace_b.id), [])
        plugin = self.store.get_registry_plugin("notes.connector")
        self.assertEqual(plugin["status"], "registered")
        self.assertEqual(len(plugin["capabilities"]), 2)


if __name__ == "__main__":
    unittest.main()
