import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from sovereign_core.workspace_projects import import_workspace_project


class WorkspaceProjectImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "state.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def archive(self, files):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, content in files.items():
                archive.writestr(path, content)
        return output.getvalue()

    def test_imports_github_style_source_zip_inside_workspace(self):
        result = import_workspace_project(
            self.db_path, "workspace_a", "sample",
            self.archive({
                "sample-main/README.md": "# Sample\n",
                "sample-main/tests/test_ok.py": "def test_ok():\n    assert True\n",
                "sample-main/package.json": '{"scripts":{"test":"node --test"}}',
                "sample-main/.gitignore": "node_modules/\\n",
            }),
        )
        self.assertEqual(result["status"], "imported")
        self.assertEqual(result["file_count"], 4)
        project = Path(self.temp.name) / "agent_workspace" / "workspace_a" / "projects" / "sample"
        self.assertTrue((project / "README.md").is_file())
        self.assertTrue((project / "tests" / "test_ok.py").is_file())
        self.assertFalse(result["code_executed"])

    def test_rejects_traversal_secret_and_symlink_entries(self):
        with self.assertRaises(ValueError):
            import_workspace_project(
                self.db_path, "workspace_a", "bad",
                self.archive({"../outside.py": "print('bad')"}),
            )
        with self.assertRaises(ValueError):
            import_workspace_project(
                self.db_path, "workspace_a", "secret",
                self.archive({"repo/.env": "TOKEN=secret"}),
            )

    def test_rejects_binary_or_unsupported_project_content(self):
        with self.assertRaises(ValueError):
            import_workspace_project(
                self.db_path, "workspace_a", "binary",
                self.archive({"repo/app.exe": b"not text"}),
            )
        with self.assertRaises(ValueError):
            import_workspace_project(
                self.db_path, "workspace_a", "binary",
                self.archive({"repo/main.py": b"\xff\xfe"}),
            )

    def test_project_name_is_workspace_local_and_duplicate_is_rejected(self):
        payload = self.archive({"repo/main.py": "value = 1\n"})
        first = import_workspace_project(self.db_path, "workspace_a", "demo", payload)
        with self.assertRaises(FileExistsError):
            import_workspace_project(self.db_path, "workspace_a", "demo", payload)
        second = import_workspace_project(self.db_path, "workspace_b", "demo", payload)
        self.assertEqual(first["project_path"], second["project_path"])
        self.assertTrue(
            (Path(self.temp.name) / "agent_workspace" / "workspace_b" / "projects" / "demo" / "main.py").is_file()
        )

    def test_rejects_symlink_entries_and_file_directory_collisions(self):
        symlink = io.BytesIO()
        with zipfile.ZipFile(symlink, "w") as archive:
            info = zipfile.ZipInfo("repo/link")
            info.create_system = 3
            info.external_attr = (0o120777 << 16)
            archive.writestr(info, "../outside")
        with self.assertRaises(ValueError):
            import_workspace_project(self.db_path, "workspace_a", "symlink", symlink.getvalue())
        with self.assertRaises(ValueError):
            import_workspace_project(
                self.db_path, "workspace_a", "collision",
                self.archive({"repo/node": "file", "repo/node/child.py": "value = 1"}),
            )

    def test_rejects_reserved_project_names(self):
        with self.assertRaises(ValueError):
            import_workspace_project(
                self.db_path, "workspace_a", "CON",
                self.archive({"repo/main.py": "value = 1"}),
            )

    def test_invalid_zip_and_size_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            import_workspace_project(self.db_path, "workspace_a", "invalid", b"not zip")
        with self.assertRaises(ValueError):
            import_workspace_project(self.db_path, "workspace_a", "large", b"x" * (12 * 1024 * 1024 + 1))


if __name__ == "__main__":
    unittest.main()
