import tempfile
import unittest
import zipfile
from pathlib import Path

from sovereign_core.api import export_workspace_text_to_odt


class WorkspaceDocumentExportTests(unittest.TestCase):
    def test_markdown_export_creates_verified_odt_without_overwriting_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "deliverables"
            folder.mkdir()
            source = folder / "mission.md"
            original = "# Business concept\n\nA practical Botswana launch package."
            source.write_text(original, encoding="utf-8")

            result = export_workspace_text_to_odt(root, "deliverables/mission.md")

            target = root / result["path"]
            self.assertTrue(target.is_file())
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            self.assertGreater(result["bytes"], 0)
            with zipfile.ZipFile(target, "r") as archive:
                self.assertIsNone(archive.testzip())
                self.assertIn("content.xml", archive.namelist())
                self.assertIn("Business concept", archive.read("content.xml").decode("utf-8"))
            self.assertIn("opened", result)

    def test_export_uses_new_name_when_writer_document_already_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "deliverables"
            folder.mkdir()
            (folder / "notes.txt").write_text("A safe note.", encoding="utf-8")
            existing = folder / "notes.odt"
            existing.write_bytes(b"existing user file")

            result = export_workspace_text_to_odt(root, "deliverables/notes.txt")

            self.assertEqual(result["path"], "deliverables/notes-writer-1.odt")
            self.assertEqual(existing.read_bytes(), b"existing user file")
            self.assertTrue((root / result["path"]).is_file())

    def test_export_rejects_parent_traversal_and_unsupported_types(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                export_workspace_text_to_odt(root, "../outside.md")
            with self.assertRaises(ValueError):
                export_workspace_text_to_odt(root, "notes.pdf")


if __name__ == "__main__":
    unittest.main()
