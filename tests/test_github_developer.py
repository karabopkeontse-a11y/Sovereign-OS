"""Regression tests for the workspace-scoped GitHub developer integration."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core.github_developer import (
    GitHubDeveloperService, GitHubSecurityError, GitHubTokenVault,
    register_builtin_github_developer_plugin,
)
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginExecutionContext, PluginRuntime
from sovereign_core.store import TaskStore


class FakeVault:
    def __init__(self):
        self.tokens = {}

    def put(self, workspace_id, token):
        self.tokens[workspace_id] = token

    def get(self, workspace_id):
        return self.tokens.get(workspace_id)

    def delete(self, workspace_id):
        self.tokens.pop(workspace_id, None)


class FakeGitHubService(GitHubDeveloperService):
    calls = []

    @staticmethod
    def _request(token, method, path, payload=None):
        FakeGitHubService.calls.append((method, path, payload))
        if path == "/user":
            return {"login": "sovereign-builder"}
        if path == "/repos/example/project":
            return {"default_branch": "main", "private": True,
                    "description": "Test repository", "html_url": "https://github.com/example/project"}
        if path == "/repos/example/project/commits/main":
            return {"sha": "base-sha"}
        if path == "/repos/example/project/git/refs":
            return {"object": {"sha": "base-sha"}}
        if path == "/repos/example/project/git/ref/heads/sovereignos/task-1":
            return {"object": {"sha": "base-sha"}}
        raise AssertionError("Unexpected GitHub API request: " + method + " " + path)


class FakeBackend:
    __module__ = "keyring.backends.Windows"

    class WinVaultKeyring:
        pass


class FakeKeyring:
    class errors:
        class PasswordDeleteError(Exception):
            pass

    def __init__(self):
        self.values = {}

    def get_keyring(self):
        return FakeBackend.WinVaultKeyring()

    def set_password(self, service, account, value):
        self.values[(service, account)] = value

    def get_password(self, service, account):
        return self.values.get((service, account))

    def delete_password(self, service, account):
        if (service, account) not in self.values:
            raise self.errors.PasswordDeleteError()
        del self.values[(service, account)]


class GitHubDeveloperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "github.sqlite3"
        self.tasks = TaskStore(self.db_path)
        self.workspace = self.tasks.create_workspace("Engineering", "SovereignOS engineering")
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle)
        self.vault = FakeVault()
        FakeGitHubService.calls = []
        self.service = FakeGitHubService(self.lifecycle, self.vault)
        register_builtin_github_developer_plugin(
            self.lifecycle, self.runtime, self.service
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_all_declared_github_capabilities_have_trusted_adapters(self):
        plugin = self.lifecycle.get_registry_plugin("sovereign.github.developer")
        self.assertEqual(len(plugin["capabilities"]), 5)
        for capability in plugin["capabilities"]:
            self.assertTrue(self.runtime.has_adapter(
                "sovereign.github.developer", capability["capability_id"]
            ))

    def test_connection_verifies_account_and_allowlisted_repositories_without_persisting_token_in_metadata(self):
        token = "github_pat_" + "a" * 40
        result = self.service.connect(
            self.workspace.id, token, ["example/project"]
        )
        self.assertTrue(result["connected"])
        self.assertEqual(result["account"], "sovereign-builder")
        self.assertEqual(result["repositories"], ["example/project"])
        self.assertEqual(self.vault.get(self.workspace.id), token)
        config = self.lifecycle.get_workspace_plugin_config(
            self.workspace.id, "sovereign.github.developer"
        )
        self.assertNotIn("token", config)
        self.assertNotIn(token, str(config))
        self.assertTrue(self.service.status(self.workspace.id)["connected"])

    def test_connection_rejects_invalid_or_duplicate_repository_allowlists(self):
        token = "github_pat_" + "a" * 40
        with self.assertRaises(ValueError):
            self.service.connect(self.workspace.id, token, ["example/project", "../outside"])
        with self.assertRaises(ValueError):
            self.service.connect(self.workspace.id, token, ["example/project", "example/project"])

    def test_repository_inspection_is_limited_to_workspace_allowlist(self):
        token = "github_pat_" + "a" * 40
        self.service.connect(self.workspace.id, token, ["example/project"])
        context = PluginExecutionContext(
            workspace_id=self.workspace.id,
            plugin_id="sovereign.github.developer",
            capability_id="github.repository.inspect",
            actor="test", request_id="request-1", version="1",
            execution_target="cloud", risk_level="low", contract={},
        )
        result = self.service.execute(
            context, {"repository": "example/project"}
        )
        self.assertTrue(result["verified"])
        self.assertEqual(result["default_branch"], "main")
        with self.assertRaises(PermissionError):
            self.service.execute(context, {"repository": "another/private-repo"})

    def test_branch_creation_is_restricted_to_isolated_sovereignos_prefix_and_verified(self):
        token = "github_pat_" + "a" * 40
        self.service.connect(self.workspace.id, token, ["example/project"])
        context = PluginExecutionContext(
            workspace_id=self.workspace.id,
            plugin_id="sovereign.github.developer",
            capability_id="github.branch.create",
            actor="test", request_id="request-2", version="1",
            execution_target="cloud", risk_level="medium", contract={},
        )
        result = self.service.execute(context, {
            "repository": "example/project",
            "branch": "sovereignos/task-1",
            "base_ref": "main",
        })
        self.assertTrue(result["verified"])
        self.assertEqual(result["commit_sha"], "base-sha")
        with self.assertRaises(ValueError):
            self.service.execute(context, {
                "repository": "example/project",
                "branch": "main",
                "base_ref": "main",
            })

    def test_disconnect_removes_vault_token_revokes_grants_and_disables_plugin(self):
        token = "github_pat_" + "a" * 40
        self.service.connect(self.workspace.id, token, ["example/project"])
        installation = self.lifecycle.get_workspace_plugin(
            self.workspace.id, "sovereign.github.developer"
        )
        self.assertIsNotNone(installation)
        self.lifecycle.set_permission(
            self.workspace.id, "sovereign.github.developer",
            "github.repository.inspect", True,
        )
        self.lifecycle.set_enabled(
            self.workspace.id, "sovereign.github.developer", True,
        )
        result = self.service.disconnect(self.workspace.id)
        self.assertFalse(result["connected"])
        self.assertIsNone(self.vault.get(self.workspace.id))
        installation = self.lifecycle.get_workspace_plugin(
            self.workspace.id, "sovereign.github.developer"
        )
        self.assertEqual(installation["status"], "disabled")
        self.assertFalse(installation["permissions"].get("github.repository.inspect", False))

    def test_native_vault_scopes_tokens_by_workspace_and_deletes_idempotently(self):
        keyring = FakeKeyring()
        vault = GitHubTokenVault(keyring)
        token = "github_pat_" + "b" * 40
        vault.put("workspace-a", token)
        self.assertEqual(vault.get("workspace-a"), token)
        self.assertIsNone(vault.get("workspace-b"))
        vault.delete("workspace-a")
        vault.delete("workspace-a")
        self.assertIsNone(vault.get("workspace-a"))


if __name__ == "__main__":
    unittest.main()
