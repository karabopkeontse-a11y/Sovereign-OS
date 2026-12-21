import tempfile
import unittest
from pathlib import Path

from sovereign_core.local_developer import execute_local_developer_tool, _project_root
from sovereign_core.agent_tools import validate_tool_input, verify_workspace_tool, workspace_root


class LocalDeveloperToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "projects" / "sample"
        self.project.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def check(self):
        return None

    def test_python_syntax_check_is_read_only_and_reports_invalid_source(self):
        (self.project / "good.py").write_text("value = 1\n", encoding="utf-8")
        (self.project / "bad.py").write_text("def broken(:\n", encoding="utf-8")
        result = execute_local_developer_tool(
            "developer.python.syntax_check",
            {"project_path": "projects/sample"},
            self.root, self.check,
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["files_checked"], 2)
        self.assertEqual(result["error_count"], 1)
        self.assertFalse(result["code_executed"])

    def test_python_syntax_check_fails_when_project_has_no_python_source(self):
        result = execute_local_developer_tool(
            "developer.python.syntax_check", {"project_path": "projects/sample"},
            self.root, self.check,
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["files_checked"], 0)
        self.assertEqual(result["error_count"], 1)

    def test_node_syntax_check_uses_fixed_node_check_operation(self):
        import shutil
        import unittest.mock as mock
        (self.project / "app.js").write_text("const value = 1;\n", encoding="utf-8")
        with mock.patch("sovereign_core.local_developer.shutil.which", return_value="node"):
            with mock.patch("sovereign_core.local_developer._run_fixed", return_value={
                "exit_code": 0, "output_tail": "", "duration_seconds": 0.01,
                "output_truncated": False,
            }) as run:
                result = execute_local_developer_tool(
                    "developer.node.syntax_check",
                    {"project_path": "projects/sample", "path": "app.js"},
                    self.root, self.check,
                )
        self.assertEqual(result["status"], "passed")
        self.assertEqual(run.call_args.args[0][1], "--check")

    def test_python_tests_use_fixed_unittest_discovery(self):
        import unittest.mock as mock
        (self.project / "tests").mkdir()
        with mock.patch("sovereign_core.local_developer._run_fixed", return_value={
            "exit_code": 0, "output_tail": "Ran 2 tests in 0.2s\\nOK", "duration_seconds": 0.2,
            "output_truncated": False,
        }) as run:
            result = execute_local_developer_tool(
                "developer.python.tests", {"project_path": "projects/sample"},
                self.root, self.check,
            )
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["tests_discovered"], 2)
        self.assertTrue(result["project_code_executed"])
        self.assertIn("unittest", run.call_args.args[0])

    def test_project_path_rejects_traversal_and_symlink(self):
        with self.assertRaises(ValueError):
            _project_root(self.root, "../outside")
        outside = self.root / "outside"
        outside.mkdir()
        link = self.root / "linked"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks are not available in this test environment.")
        with self.assertRaises(ValueError):
            _project_root(self.root, "linked")

    def test_git_init_is_fixed_approval_gated_local_operation(self):
        import unittest.mock as mock
        def initialize(argv, cwd, check_cancelled, timeout, git):
            (cwd / ".git").mkdir()
            return {
                "exit_code": 0, "output_tail": "Initialized empty Git repository",
                "duration_seconds": 0.01, "output_truncated": False,
            }
        with mock.patch("sovereign_core.local_developer.shutil.which", return_value="git"):
            with mock.patch("sovereign_core.local_developer._run_fixed", side_effect=initialize) as run:
                result = execute_local_developer_tool(
                    "developer.git.init", {"project_path": "projects/sample"},
                    self.root, self.check,
                )
        self.assertEqual(result["status"], "initialized")
        self.assertEqual(run.call_args.args[0][-1], "init")
        passed, _criterion, _evidence = verify_workspace_tool(
            "developer.git.init", {"project_path": "projects/sample"}, result, self.root,
        )
        self.assertTrue(passed)

    def test_python_test_runner_rejects_zero_discovered_tests(self):
        import unittest.mock as mock
        (self.project / "tests").mkdir()
        with mock.patch("sovereign_core.local_developer._run_fixed", return_value={
            "exit_code": 0, "output_tail": "Ran 0 tests in 0.001s\\nOK",
            "duration_seconds": 0.01, "output_truncated": False,
        }):
            result = execute_local_developer_tool(
                "developer.python.tests", {"project_path": "projects/sample"},
                self.root, self.check,
            )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["tests_discovered"], 0)
        self.assertIn("zero-test run", result["reason"])

    def test_node_tests_use_fixed_builtin_runner_and_reject_zero_tests(self):
        import unittest.mock as mock
        with mock.patch("sovereign_core.local_developer.shutil.which", return_value="node"):
            with mock.patch("sovereign_core.local_developer._run_fixed", return_value={
                "exit_code": 0, "output_tail": "ℹ tests 2\\nℹ pass 2\\nℹ fail 0",
                "duration_seconds": 0.1, "output_truncated": False,
            }) as run:
                result = execute_local_developer_tool(
                    "developer.node.tests", {"project_path": "projects/sample"},
                    self.root, self.check,
                )
        self.assertEqual(run.call_args.args[0], ["node", "--test"])
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["tests_discovered"], 2)
        passed, _criterion, _evidence = verify_workspace_tool(
            "developer.node.tests", {"project_path": "projects/sample"}, result, self.root,
        )
        self.assertTrue(passed)
        with mock.patch("sovereign_core.local_developer.shutil.which", return_value="node"):
            with mock.patch("sovereign_core.local_developer._run_fixed", return_value={
                "exit_code": 0, "output_tail": "ℹ tests 0\\nℹ pass 0\\nℹ fail 0",
                "duration_seconds": 0.1, "output_truncated": False,
            }):
                empty = execute_local_developer_tool(
                    "developer.node.tests", {"project_path": "projects/sample"},
                    self.root, self.check,
                )
        self.assertEqual(empty["status"], "failed")
        self.assertEqual(empty["tests_discovered"], 0)

    def test_python_tests_require_tests_folder(self):
        with self.assertRaises(ValueError):
            execute_local_developer_tool(
                "developer.python.tests", {"project_path": "projects/sample"},
                self.root, self.check,
            )




class LocalDeveloperPluginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_agent_tool_validation_rejects_unsafe_paths_and_unknown_operations(self):
        with self.assertRaises(ValueError):
            validate_tool_input("developer.git.status", {"project_path": "../outside"})
        with self.assertRaises(ValueError):
            validate_tool_input("developer.node.syntax_check", {
                "project_path": "projects/demo", "path": "../escape.js",
            })
        with self.assertRaises(ValueError):
            validate_tool_input("developer.shell", {"command": "whoami"})

    def test_git_status_verification_requires_read_only_no_network_receipt(self):
        args = {"project_path": "projects/demo"}
        result = {
            "status": "ok", "project_path": "projects/demo",
            "git_status": "## main", "exit_code": 0,
            "read_only": True, "network_access": False,
        }
        passed, _criterion, _evidence = verify_workspace_tool(
            "developer.git.status", args, result, self.root,
        )
        self.assertTrue(passed)
        result["network_access"] = True
        passed, _criterion, _evidence = verify_workspace_tool(
            "developer.git.status", args, result, self.root,
        )
        self.assertFalse(passed)
        result.update({"network_access": False, "status": "failed", "exit_code": 128})
        passed, _criterion, _evidence = verify_workspace_tool(
            "developer.git.status", args, result, self.root,
        )
        self.assertFalse(passed)

    def test_failed_source_checks_are_not_verified_as_success(self):
        passed, _criterion, _evidence = verify_workspace_tool(
            "developer.python.syntax_check",
            {"project_path": "projects/demo"},
            {"status": "failed", "read_only": True, "code_executed": False,
             "files_checked": 2, "error_count": 1, "errors": [{"path": "bad.py"}]},
            self.root,
        )
        self.assertFalse(passed)
        passed, _criterion, _evidence = verify_workspace_tool(
            "developer.node.syntax_check",
            {"project_path": "projects/demo", "path": "app.js"},
            {"status": "failed", "read_only": True, "code_executed": False,
             "path": "app.js", "exit_code": 1},
            self.root,
        )
        self.assertFalse(passed)

    def test_builtin_plugin_upgrade_adds_git_init_without_granting_it(self):
        from sovereign_core.builtin_plugins import (
            LOCAL_DEVELOPER_CAPABILITIES, LOCAL_DEVELOPER_PLUGIN_ID,
            register_builtin_local_developer_plugin,
        )
        from sovereign_core.plugin_lifecycle import PluginLifecycleStore
        from sovereign_core.plugin_runtime import PluginRuntime
        from sovereign_core.workspaces import WorkspaceService

        db_path = self.root / "upgrade.sqlite3"
        workspaces = WorkspaceService(db_path).ensure_default_workspaces()
        workspace = next(item for item in workspaces if item.name == "SovereignOS")
        lifecycle = PluginLifecycleStore(db_path)
        legacy_capabilities = [
            item for item in LOCAL_DEVELOPER_CAPABILITIES
            if item["capability_id"] not in {"developer.git.init", "developer.node.tests"}
        ]
        lifecycle.register(
            plugin_id=LOCAL_DEVELOPER_PLUGIN_ID,
            name="Sovereign Local Developer Tools",
            version="1.0.0", source_type="builtin",
            capabilities=legacy_capabilities,
            manifest={"publisher": "SovereignOS", "trust": "first_party"},
        )
        lifecycle.install(workspace.id, LOCAL_DEVELOPER_PLUGIN_ID)
        lifecycle.set_permission(
            workspace.id, LOCAL_DEVELOPER_PLUGIN_ID,
            "developer.python.syntax_check", True,
        )
        lifecycle.set_enabled(workspace.id, LOCAL_DEVELOPER_PLUGIN_ID, True)
        runtime = PluginRuntime(lifecycle)
        self.assertTrue(register_builtin_local_developer_plugin(lifecycle, runtime, db_path))
        registry = lifecycle.get_registry_plugin(LOCAL_DEVELOPER_PLUGIN_ID)
        installation = lifecycle.get_workspace_plugin(workspace.id, LOCAL_DEVELOPER_PLUGIN_ID)
        self.assertEqual(registry["version"], "1.2.0")
        self.assertEqual(installation["installed_version"], "1.2.0")
        self.assertEqual(installation["status"], "enabled")
        self.assertTrue(installation["permissions"]["developer.python.syntax_check"])
        self.assertIsNot(installation["permissions"].get("developer.git.init"), True)
        self.assertIsNot(installation["permissions"].get("developer.node.tests"), True)
        self.assertIn("developer.git.init", {item["capability_id"] for item in registry["capabilities"]})

    def test_plugin_registers_real_workspace_scoped_adapters(self):
        from sovereign_core.builtin_plugins import (
            LOCAL_DEVELOPER_PLUGIN_ID, register_builtin_local_developer_plugin,
        )
        from sovereign_core.plugin_lifecycle import PluginLifecycleStore
        from sovereign_core.plugin_runtime import PluginRuntime
        from sovereign_core.workspaces import WorkspaceService

        db_path = self.root / "state.sqlite3"
        workspaces = WorkspaceService(db_path).ensure_default_workspaces()
        workspace = next(item for item in workspaces if item.name == "SovereignOS")
        lifecycle = PluginLifecycleStore(db_path)
        runtime = PluginRuntime(lifecycle)
        self.assertTrue(register_builtin_local_developer_plugin(lifecycle, runtime, db_path))
        self.assertEqual(lifecycle.get_registry_plugin(LOCAL_DEVELOPER_PLUGIN_ID)["version"], "1.2.0")
        lifecycle.install(workspace.id, LOCAL_DEVELOPER_PLUGIN_ID)
        for capability in (
            "developer.git.status", "developer.git.init", "developer.python.syntax_check",
            "developer.python.tests", "developer.node.syntax_check", "developer.node.tests",
        ):
            lifecycle.set_permission(
                workspace.id, LOCAL_DEVELOPER_PLUGIN_ID, capability, True,
                note="Test workspace grant",
            )
        lifecycle.set_enabled(workspace.id, LOCAL_DEVELOPER_PLUGIN_ID, True)
        root = workspace_root(db_path, workspace.id)
        project = root / "projects" / "demo"
        project.mkdir(parents=True)
        (project / "sample.py").write_text("answer = 42\n", encoding="utf-8")
        result = runtime.invoke(
            workspace.id, LOCAL_DEVELOPER_PLUGIN_ID,
            "developer.python.syntax_check", {"project_path": "projects/demo"},
        )
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["files_checked"], 1)
        plugin = lifecycle.get_workspace_plugin(workspace.id, LOCAL_DEVELOPER_PLUGIN_ID)
        capabilities = {item["capability_id"]: item for item in plugin["capabilities"]}
        self.assertEqual(capabilities["developer.python.tests"]["risk_level"], "high")
        self.assertEqual(capabilities["developer.git.init"]["risk_level"], "high")
        self.assertEqual(capabilities["developer.node.tests"]["risk_level"], "high")
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        with self.assertRaises(PluginApprovalRequired):
            runtime.invoke(
                workspace.id, LOCAL_DEVELOPER_PLUGIN_ID,
                "developer.python.tests", {"project_path": "projects/demo"},
            )


if __name__ == "__main__":
    unittest.main()
