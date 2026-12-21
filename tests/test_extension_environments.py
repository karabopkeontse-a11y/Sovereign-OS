import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sovereign_core.extension_environments import (
    ExtensionEnvironmentError, WorkspaceExtensionEnvironmentManager,
    WorkspaceNodeExtensionManager, validate_extension_manifest, validate_requirements_lock,
)
from sovereign_core.agent_tools import workspace_root


class WorkspaceExtensionEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "extensions.sqlite3"
        self.workspace = workspace_root(self.db_path, "workspace_one")
        self.manager = WorkspaceExtensionEnvironmentManager(
            self.db_path, runner=lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=b"ok"),
            disk_usage=lambda path: SimpleNamespace(total=2_000_000_000, used=100_000_000, free=1_900_000_000),
        )
        self.lock = "requests==2.32.3 --hash=sha256:" + ("a" * 64)

    def tearDown(self):
        self.temp.cleanup()

    def test_lock_requires_exact_pins_and_sha256_hashes(self):
        self.assertEqual(validate_requirements_lock(self.lock), [self.lock])
        multi_platform = (
            "requests==2.32.3 --hash=sha256:" + ("a" * 64)
            + " --hash=sha256:" + ("b" * 64)
        )
        self.assertEqual(validate_requirements_lock(multi_platform), [multi_platform])
        for invalid in (
            "requests>=2.0",
            "requests==2.32.3",
            "requests @ https://example.com/requests.whl",
            "-e .",
            "requests==2.32.3 --hash=sha256:short",
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    validate_requirements_lock(invalid)

    def test_manifest_is_declarative_and_rejects_executable_entrypoints(self):
        valid = validate_extension_manifest({
            "schema_version": 1, "plugin_id": "tool.sample",
            "name": "Sample tool", "version": "1.0.0",
            "capabilities": [{"id": "sample.read", "risk_level": "low",
                              "execution_target": "local", "description": "Read sample data."}],
        })
        self.assertEqual(valid["plugin_id"], "tool.sample")
        with self.assertRaisesRegex(ValueError, "unsupported fields"):
            validate_extension_manifest({
                "schema_version": 1, "plugin_id": "tool.sample",
                "name": "Sample", "version": "1.0.0",
                "entrypoint": "attacker.module:run",
            })

    def test_install_requires_approval_and_creates_workspace_scoped_environment(self):
        with self.assertRaises(PermissionError):
            self.manager.install("workspace_one", "tool.sample", "1.0.0", self.lock)
        def create_venv(path):
            python = Path(path) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_bytes(b"test interpreter placeholder")
        with patch("sovereign_core.extension_environments.venv.EnvBuilder.create",
                   side_effect=create_venv), patch.object(
            self.manager, "runner",
            side_effect=[
                SimpleNamespace(returncode=0, stdout=b"installed"),
                SimpleNamespace(returncode=0, stdout=b"No broken requirements"),
            ],
        ) as runner:
            result = self.manager.install(
                "workspace_one", "tool.sample", "1.0.0", self.lock, approved=True
            )
        self.assertTrue(result["ready"])
        self.assertFalse(result["activated"])
        self.assertEqual(result["package_count"], 1)
        self.assertEqual(runner.call_count, 2)
        command = runner.call_args_list[0].args[0]
        self.assertIn("--require-hashes", command)
        self.assertIn("--only-binary=:all:", command)
        inspected = self.manager.inspect("workspace_one", "tool.sample", "1.0.0")
        self.assertTrue(inspected["installed"])
        self.assertFalse(inspected["activated"])
        self.assertFalse(self.manager.inspect("workspace_two", "tool.sample", "1.0.0")["installed"])

    def test_failed_pip_check_discards_partial_environment(self):
        def create_venv(path):
            python = Path(path) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_bytes(b"test interpreter placeholder")
        with patch("sovereign_core.extension_environments.venv.EnvBuilder.create",
                   side_effect=create_venv), patch.object(
            self.manager, "runner",
            side_effect=[
                SimpleNamespace(returncode=0, stdout=b"installed"),
                SimpleNamespace(returncode=1, stdout=b"broken"),
            ],
        ):
            with self.assertRaisesRegex(ExtensionEnvironmentError, "pip check"):
                self.manager.install("workspace_one", "tool.sample", "1.0.0",
                                     self.lock, approved=True)
        self.assertFalse(self.manager.inspect("workspace_one", "tool.sample", "1.0.0")["installed"])

    def test_node_lock_validation_and_install_disable_lifecycle_scripts(self):
        package_json = (
            '{"name":"tool-sample","version":"1.0.0",'
            '"dependencies":{"is-number":"^7.0.0"}}'
        )
        package_lock = (
            '{"name":"tool-sample","version":"1.0.0","lockfileVersion":3,'
            '"packages":{"":{"name":"tool-sample","version":"1.0.0",'
            '"dependencies":{"is-number":"^7.0.0"}},'
            '"node_modules/is-number":{"version":"7.0.0",'
            '"resolved":"https://registry.npmjs.org/is-number/-/is-number-7.0.0.tgz",'
            '"integrity":"sha512-YWJjZA=="}}}'
        )
        WorkspaceNodeExtensionManager.validate_package_lock(package_json, package_lock)
        bad_manifest = package_json.replace('"dependencies"', '"scripts":{"postinstall":"evil"}, "dependencies"')
        with self.assertRaisesRegex(ValueError, "unsupported fields"):
            WorkspaceNodeExtensionManager.validate_package_lock(bad_manifest, package_lock)
        bad_lock = package_lock.replace("https://registry.npmjs.org/", "https://attacker.example/")
        with self.assertRaisesRegex(ValueError, "official npm registry"):
            WorkspaceNodeExtensionManager.validate_package_lock(package_json, bad_lock)

        manager = WorkspaceNodeExtensionManager(
            self.db_path, npm_executable="npm",
            runner=lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=b"ok"),
            disk_usage=lambda path: SimpleNamespace(total=2_000_000_000, used=100_000_000, free=1_900_000_000),
        )
        with self.assertRaises(PermissionError):
            manager.install("workspace_one", "tool.sample", "1.0.0", package_json, package_lock)
        def fake_npm(command, **kwargs):
            if "ci" in command:
                (Path(kwargs["cwd"]) / "node_modules").mkdir()
                return SimpleNamespace(returncode=0, stdout=b"added 1 package")
            return SimpleNamespace(returncode=0, stdout=b'{"dependencies":{"is-number":{"version":"7.0.0"}}}')
        with patch.object(manager, "runner", side_effect=fake_npm) as runner:
            result = manager.install(
                "workspace_one", "tool.sample", "1.0.0",
                package_json, package_lock, approved=True,
            )
        self.assertTrue(result["ready"])
        self.assertFalse(result["activated"])
        self.assertEqual(result["package_count"], 1)
        self.assertIn("--ignore-scripts", runner.call_args_list[0].args[0])
        self.assertTrue(manager.inspect("workspace_one", "tool.sample", "1.0.0")["installed"])
        self.assertFalse(manager.inspect("workspace_two", "tool.sample", "1.0.0")["installed"])
        self.assertTrue(manager.remove("workspace_one", "tool.sample", "1.0.0", approved=True)["removed"])

    def test_removal_is_approval_gated_and_checks_ownership(self):
        target = self.workspace / ".sovereign" / "extensions" / "tool.sample" / "1.0.0"
        target.mkdir(parents=True)
        (target / "sovereign-extension.json").write_text(
            '{"plugin_id":"tool.sample","version":"1.0.0"}', encoding="utf-8"
        )
        with self.assertRaises(PermissionError):
            self.manager.remove("workspace_one", "tool.sample", "1.0.0")
        result = self.manager.remove("workspace_one", "tool.sample", "1.0.0", approved=True)
        self.assertTrue(result["removed"])
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
