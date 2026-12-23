"""Regression tests for workspace-scoped plugin lifecycle and permissions."""
import sqlite3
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

    def test_registration_rejects_secrets_in_manifest_and_capability_contract(self):
        with self.assertRaisesRegex(ValueError, "secret references"):
            self.store.register(
                plugin_id="manifest.secret",
                name="Unsafe Manifest",
                version="1.0.0",
                source_type="local",
                capabilities=[],
                manifest={"settings": {"client_secret": "must-not-persist"}},
            )

        with self.assertRaisesRegex(ValueError, "secret references"):
            self.store.register(
                plugin_id="contract.secret",
                name="Unsafe Contract",
                version="1.0.0",
                source_type="local",
                capabilities=[
                    {
                        "capability_id": "records.read",
                        "contract": {"headers": {"access_token": "must-not-persist"}},
                    }
                ],
            )

    def test_capability_authorization_is_workspace_scoped_and_revocation_blocks_it(self):
        self.store.install(self.workspace_a.id, "notes.connector")
        with self.assertRaises(PermissionError):
            self.store.authorize_capability(
                self.workspace_a.id, "notes.connector", "notes.read"
            )
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.store.authorize_capability(
                self.workspace_b.id, "notes.connector", "notes.read"
            )

        self.store.set_permission(
            self.workspace_a.id, "notes.connector", "notes.read", True
        )
        self.store.set_enabled(self.workspace_a.id, "notes.connector", True)
        policy = self.store.authorize_capability(
            self.workspace_a.id, "notes.connector", "notes.read"
        )
        self.assertEqual(policy["workspace_id"], self.workspace_a.id)
        self.assertEqual(policy["execution_target"], "local")
        self.assertEqual(policy["risk_level"], "low")

        self.store.set_permission(
            self.workspace_a.id, "notes.connector", "notes.read", False
        )
        with self.assertRaises(PermissionError):
            self.store.authorize_capability(
                self.workspace_a.id, "notes.connector", "notes.read"
            )

    def test_disabled_registry_capability_cannot_be_granted_or_authorized(self):
        self.store.install(self.workspace_a.id, "notes.connector")
        self.store.set_permission(
            self.workspace_a.id, "notes.connector", "notes.read", True
        )
        self.store.set_enabled(self.workspace_a.id, "notes.connector", True)
        db = sqlite3.connect(self.db_path)
        try:
            db.execute(
                "UPDATE plugin_capabilities SET enabled=0 "
                "WHERE plugin_id=? AND capability_id=?",
                ("notes.connector", "notes.read"),
            )
            db.commit()
        finally:
            db.close()
        with self.assertRaisesRegex(ValueError, "Capability is disabled"):
            self.store.set_permission(
                self.workspace_a.id, "notes.connector", "notes.read", True
            )
        with self.assertRaises(PermissionError):
            self.store.authorize_capability(
                self.workspace_a.id, "notes.connector", "notes.read"
            )

    def test_corrupt_capability_risk_and_target_metadata_fail_closed(self):
        self.store.install(self.workspace_a.id, "notes.connector")
        self.store.set_permission(self.workspace_a.id, "notes.connector", "notes.read", True)
        self.store.set_enabled(self.workspace_a.id, "notes.connector", True)
        db = sqlite3.connect(self.db_path)
        try:
            db.execute("PRAGMA ignore_check_constraints=ON")
            db.execute(
                "UPDATE plugin_capabilities SET risk_level=? WHERE plugin_id=? AND capability_id=?",
                ("unrecognized", "notes.connector", "notes.read"),
            )
            db.commit()
        finally:
            db.close()
        with self.assertRaisesRegex(PermissionError, "policy metadata"):
            self.store.authorize_capability(
                self.workspace_a.id, "notes.connector", "notes.read"
            )

    def test_unknown_permission_entry_cannot_enable_plugin(self):
        self.store.install(self.workspace_a.id, "notes.connector")
        db = sqlite3.connect(self.db_path)
        try:
            db.execute(
                "UPDATE workspace_plugins SET permissions_json=? "
                "WHERE workspace_id=? AND plugin_id=?",
                ('{"not.declared":true}', self.workspace_a.id, "notes.connector"),
            )
            db.commit()
        finally:
            db.close()
        with self.assertRaisesRegex(ValueError, "enabled declared capability"):
            self.store.set_enabled(self.workspace_a.id, "notes.connector", True)


try:
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app
except ImportError:
    TestClient = None
    create_app = None


@unittest.skipIf(TestClient is None, "Install requirements-api.txt to run API tests")
class PluginLifecycleAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(
            Path(self.temp.name) / "api.sqlite3", token="plugin-test-token"
        ))
        self.headers = {"Authorization": "Bearer plugin-test-token"}

    def tearDown(self):
        self.temp.cleanup()

    def test_authenticated_workspace_plugin_lifecycle_endpoints(self):
        denied = self.client.get("/api/v1/plugins")
        self.assertEqual(denied.status_code, 401)

        registered = self.client.post(
            "/api/v1/plugins/register",
            headers=self.headers,
            json={
                "plugin_id": "demo.connector",
                "name": "Demo Connector",
                "version": "1.0.0",
                "source_type": "builtin",
                "capabilities": [
                    {"capability_id": "demo.read", "execution_target": "local",
                     "risk_level": "low", "contract": {}}
                ],
            },
        )
        self.assertEqual(registered.status_code, 200, registered.text)
        self.assertFalse(registered.json()["runtime_available"])

        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers)
        self.assertEqual(workspaces.status_code, 200, workspaces.text)
        workspace_id = next(
            item["id"] for item in workspaces.json()["workspaces"]
            if item["name"] == "Nikolai Creative Studio"
        )
        install = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/demo.connector/install",
            headers=self.headers, json={"config": {"folder": "drafts"}},
        )
        self.assertEqual(install.status_code, 200, install.text)
        self.assertEqual(install.json()["installation"]["status"], "disabled")

        catalog = self.client.get("/api/v1/plugins", headers=self.headers)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertFalse(next(
            item for item in catalog.json()["plugins"]
            if item["plugin_id"] == "demo.connector"
        )["runtime_available"])
        workspace_catalog = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/plugins", headers=self.headers
        )
        self.assertFalse(workspace_catalog.json()["plugins"][0]["runtime_available"])

        enable_without_grant = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/demo.connector/enable",
            headers=self.headers,
        )
        self.assertEqual(enable_without_grant.status_code, 409)

        grant = self.client.put(
            f"/api/v1/workspaces/{workspace_id}/plugins/demo.connector/permissions/demo.read",
            headers=self.headers, json={"granted": True, "note": "Test grant"},
        )
        self.assertEqual(grant.status_code, 200, grant.text)
        enabled = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/demo.connector/enable",
            headers=self.headers,
        )
        self.assertEqual(enabled.status_code, 409, enabled.text)
        self.assertIn("No trusted adapter", enabled.json()["detail"])
        still_disabled = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/plugins", headers=self.headers
        )
        self.assertEqual(still_disabled.json()["plugins"][0]["status"], "disabled")

        audit = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/plugins/demo.connector/audit",
            headers=self.headers,
        )
        self.assertEqual(audit.status_code, 200, audit.text)
        self.assertGreaterEqual(len(audit.json()["events"]), 2)

        uninstall = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/demo.connector/uninstall",
            headers=self.headers,
        )
        self.assertEqual(uninstall.status_code, 200, uninstall.text)
        audit_after_uninstall = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/plugins/demo.connector/audit",
            headers=self.headers,
        )
        self.assertEqual(audit_after_uninstall.status_code, 200, audit_after_uninstall.text)
        self.assertGreaterEqual(len(audit_after_uninstall.json()["events"]), 3)


if __name__ == "__main__":
    unittest.main()
