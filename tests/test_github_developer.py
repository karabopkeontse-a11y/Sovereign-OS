"""Regression tests for the workspace-scoped GitHub developer integration."""
import base64
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from sovereign_core.github_developer import (
    GitHubDeveloperService, GitHubSecurityError, GitHubTokenVault,
    register_builtin_github_developer_plugin, validate_github_tool_input,
)
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginExecutionContext, PluginRuntime
from sovereign_core.store import TaskStore


class FakeVault:
    def __init__(self):
        self.tokens = {}
        self.fail_delete = False

    def put(self, workspace_id, token):
        self.tokens[workspace_id] = token

    def get(self, workspace_id):
        return self.tokens.get(workspace_id)

    def delete(self, workspace_id):
        if self.fail_delete:
            raise GitHubSecurityError("vault unavailable")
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
        if path == "/repos/example/project/git/trees/main?recursive=1":
            return {"tree": [{"type": "blob", "path": "README.md", "size": 5, "sha": "file-sha"}], "truncated": False}
        if path == "/repos/example/project/contents/README.md?ref=main":
            return {"type": "file", "encoding": "base64", "size": 5,
                    "content": base64.b64encode(b"hello").decode("ascii"), "sha": "file-sha"}
        if path == "/repos/example/project/git/refs":
            return {"object": {"sha": "base-sha"}}
        if path == "/repos/example/project/git/ref/heads/sovereignos/task-1":
            return {"object": {"sha": "base-sha"}}
        raise AssertionError("Unexpected GitHub API request: " + method + " " + path)


class WinVaultKeyring:
    __module__ = "keyring.backends.Windows"


class FakeBackend:
    pass


class FakeKeyring:
    class errors:
        class PasswordDeleteError(Exception):
            pass

    def __init__(self):
        self.values = {}

    def get_keyring(self):
        return WinVaultKeyring()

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
        self.assertEqual(len(plugin["capabilities"]), 7)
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

    def test_repository_tree_and_file_read_are_bounded_and_allowlisted(self):
        token = "github_pat_" + "a" * 40
        self.service.connect(self.workspace.id, token, ["example/project"])
        tree_context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.github.developer",
            capability_id="github.repository.tree", actor="test", request_id="tree-1",
            version="1", execution_target="cloud", risk_level="low", contract={},
        )
        tree = self.service.execute(tree_context, {
            "repository": "example/project", "ref": "main",
        })
        self.assertTrue(tree["verified"])
        self.assertEqual(tree["entries"][0]["path"], "README.md")

        read_context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.github.developer",
            capability_id="github.file.read", actor="test", request_id="read-1",
            version="1", execution_target="cloud", risk_level="low", contract={},
        )
        result = self.service.execute(read_context, {
            "repository": "example/project", "path": "README.md", "ref": "main",
        })
        self.assertEqual(result["content"], "hello")
        with self.assertRaises(ValueError):
            validate_github_tool_input("github.file.read", {
                "repository": "example/project", "path": ".env", "ref": "main",
            })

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

    def test_archived_workspace_cannot_claim_an_approved_github_action_until_restored(self):
        other = self.tasks.create_workspace("Other Workspace", "Keep one active")
        token = "github_pat_" + "f" * 40
        self.service.connect(self.workspace.id, token, ["example/project"])
        self.lifecycle.set_permission(
            self.workspace.id, "sovereign.github.developer",
            "github.branch.create", True,
        )
        self.lifecycle.set_enabled(self.workspace.id, "sovereign.github.developer", True)
        policy = self.lifecycle.authorize_capability(
            self.workspace.id, "sovereign.github.developer", "github.branch.create"
        )
        request = self.tasks.create_plugin_approval_request(
            self.workspace.id, "sovereign.github.developer", "github.branch.create",
            policy["plugin_version"], policy["execution_target"], policy["risk_level"],
            {"repository": "example/project", "branch": "sovereignos/test", "base_ref": "main"},
            policy["contract"], "Approved branch creation test",
        )
        approved = self.tasks.decide_plugin_approval_request(
            self.workspace.id, request["id"], "approved", "test_owner",
            "Human-approved before archive",
        )
        self.tasks.archive_workspace(self.workspace.id)
        with self.assertRaisesRegex(PermissionError, "archived"):
            self.tasks.claim_plugin_approval_request(
                self.workspace.id, request["id"], "sovereign.github.developer",
                "github.branch.create", policy["plugin_version"],
                policy["execution_target"], policy["risk_level"],
                approved["payload_sha256"], approved["contract_sha256"],
            )
        self.tasks.restore_workspace(self.workspace.id)
        claimed = self.tasks.claim_plugin_approval_request(
            self.workspace.id, request["id"], "sovereign.github.developer",
            "github.branch.create", policy["plugin_version"],
            policy["execution_target"], policy["risk_level"],
            approved["payload_sha256"], approved["contract_sha256"],
        )
        self.assertEqual(claimed["status"], "executing")
        self.tasks.finish_plugin_approval_request(
            self.workspace.id, request["id"], "failed", error_type="test_cleanup",
        )

    def test_checks_read_returns_bounded_check_run_summaries(self):
        responses = {
            ("GET", "/user"): {"login": "sovereign-builder"},
            ("GET", "/repos/example/project"): {"default_branch": "main"},
            ("GET", "/repos/example/project/commits/main/check-runs?per_page=50"): {
                "total_count": 1,
                "check_runs": [{
                    "name": "CI", "status": "completed", "conclusion": "success",
                    "html_url": "https://github.com/example/project/actions/runs/1",
                }],
            },
        }
        with patch.object(
            FakeGitHubService, "_request",
            side_effect=lambda token, method, path, payload=None: responses[(method, path)],
        ):
            self.service.connect(self.workspace.id, "github_pat_" + "1" * 40, ["example/project"])
            context = PluginExecutionContext(
                workspace_id=self.workspace.id, plugin_id="sovereign.github.developer",
                capability_id="github.checks.read", actor="test", request_id="checks-1",
                version="1", execution_target="cloud", risk_level="low", contract={},
            )
            result = self.service.execute(context, {
                "repository": "example/project", "ref": "main",
            })
        self.assertTrue(result["verified"])
        self.assertEqual(result["checks"][0]["conclusion"], "success")

    def test_commit_create_uses_non_force_update_and_verifies_branch_head(self):
        responses = {
            ("GET", "/user"): {"login": "sovereign-builder"},
            ("GET", "/repos/example/project"): {"default_branch": "main"},
            ("GET", "/repos/example/project/git/ref/heads/sovereignos/task-1"): {
                "object": {"sha": "a" * 40},
            },
            ("GET", "/repos/example/project/git/commits/" + "a" * 40): {
                "tree": {"sha": "b" * 40},
            },
            ("GET", "/repos/example/project/git/commits/" + "e" * 40): {
                "tree": {"sha": "d" * 40},
            },
            ("POST", "/repos/example/project/git/blobs"): {"sha": "c" * 40},
            ("POST", "/repos/example/project/git/trees"): {"sha": "d" * 40},
            ("POST", "/repos/example/project/git/commits"): {"sha": "e" * 40},
            ("PATCH", "/repos/example/project/git/refs/heads/sovereignos/task-1"): {
                "object": {"sha": "e" * 40},
            },
            ("GET", "/repos/example/project/git/ref/heads/sovereignos/task-1"): {
                "object": {"sha": "e" * 40},
            },
        }
        calls = []
        def fake_request(token, method, path, payload=None):
            calls.append((method, path, payload))
            if method == "POST" and path.endswith("/git/blobs"):
                return responses[(method, path)]
            if method == "POST" and path.endswith("/git/trees"):
                return responses[(method, path)]
            if method == "POST" and path.endswith("/git/commits"):
                return responses[(method, path)]
            return responses[(method, path)]
        with patch.object(FakeGitHubService, "_request", side_effect=fake_request):
            self.service.connect(self.workspace.id, "github_pat_" + "2" * 40, ["example/project"])
            context = PluginExecutionContext(
                workspace_id=self.workspace.id, plugin_id="sovereign.github.developer",
                capability_id="github.commit.create", actor="test", request_id="commit-1",
                version="1", execution_target="cloud", risk_level="high", contract={},
            )
            result = self.service.execute(context, {
                "repository": "example/project", "branch": "sovereignos/task-1",
                "message": "Add a verified file",
                "files": [{"path": "notes/verified.txt", "content": "verified"}],
            })
        self.assertTrue(result["verified"])
        self.assertEqual(result["commit_sha"], "e" * 40)
        update = next(item for item in calls if item[0] == "PATCH")
        self.assertFalse(update[2]["force"])

    def test_pull_request_create_always_opens_and_verifies_a_draft(self):
        responses = {
            ("GET", "/user"): {"login": "sovereign-builder"},
            ("GET", "/repos/example/project"): {"default_branch": "main"},
            ("POST", "/repos/example/project/pulls"): {
                "number": 12, "draft": True,
                "html_url": "https://github.com/example/project/pull/12",
            },
        }
        with patch.object(
            FakeGitHubService, "_request",
            side_effect=lambda token, method, path, payload=None: responses[(method, path)],
        ):
            self.service.connect(self.workspace.id, "github_pat_" + "3" * 40, ["example/project"])
            context = PluginExecutionContext(
                workspace_id=self.workspace.id, plugin_id="sovereign.github.developer",
                capability_id="github.pull_request.create", actor="test", request_id="pr-1",
                version="1", execution_target="cloud", risk_level="medium", contract={},
            )
            result = self.service.execute(context, {
                "repository": "example/project", "head": "sovereignos/task-1",
                "base": "main", "title": "Review my changes",
            })
        self.assertTrue(result["verified"])
        self.assertTrue(result["draft"])
        self.assertEqual(result["number"], 12)

    def test_reconnecting_revokes_previous_grants_and_disables_plugin(self):
        self.service.connect(self.workspace.id, "github_pat_" + "c" * 40, ["example/project"])
        self.lifecycle.set_permission(
            self.workspace.id, "sovereign.github.developer",
            "github.repository.inspect", True,
        )
        self.lifecycle.set_enabled(self.workspace.id, "sovereign.github.developer", True)
        self.service.connect(self.workspace.id, "github_pat_" + "d" * 40, ["example/project"])
        status = self.service.status(self.workspace.id)
        self.assertTrue(status["connected"])
        self.assertEqual(status["plugin_status"], "disabled")
        installation = self.lifecycle.get_workspace_plugin(
            self.workspace.id, "sovereign.github.developer"
        )
        self.assertFalse(installation["permissions"].get("github.repository.inspect", False))

    def test_disconnect_revokes_grants_even_when_native_vault_delete_fails(self):
        self.service.connect(self.workspace.id, "github_pat_" + "e" * 40, ["example/project"])
        self.lifecycle.set_permission(
            self.workspace.id, "sovereign.github.developer",
            "github.repository.inspect", True,
        )
        self.lifecycle.set_enabled(self.workspace.id, "sovereign.github.developer", True)
        self.vault.fail_delete = True
        result = self.service.disconnect(self.workspace.id)
        self.assertFalse(result["credential_deleted"])
        self.assertTrue(result["permissions_revoked"])
        self.assertTrue(result["plugin_disabled"])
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
