import tempfile
import unittest
from pathlib import Path

from sovereign_core.local_developer import execute_local_developer_tool, _project_root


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
            "exit_code": 0, "output_tail": "OK", "duration_seconds": 0.2,
            "output_truncated": False,
        }) as run:
            result = execute_local_developer_tool(
                "developer.python.tests", {"project_path": "projects/sample"},
                self.root, self.check,
            )
        self.assertEqual(result["status"], "passed")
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

    def test_python_tests_require_tests_folder(self):
        with self.assertRaises(ValueError):
            execute_local_developer_tool(
                "developer.python.tests", {"project_path": "projects/sample"},
                self.root, self.check,
            )


if __name__ == "__main__":
    unittest.main()
