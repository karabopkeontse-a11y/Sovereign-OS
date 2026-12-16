import tempfile
import unittest
import zipfile
from pathlib import Path

from sovereign_core.api import export_workspace_text_to_odt


class WorkspaceDocumentExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_markdown_is_exported_to_a_verified_new_odt(self):
        source = self.root / "deliverables"
        source.mkdir()
        (source / "business-plan.md").write_text(
            "# Business Plan\n\nCustomer discovery and launch assumptions.",
            encoding="utf-8",
        )
        result = export_workspace_text_to_odt(self.root, "deliverables/business-plan.md")
        output = self.root / result["path"]
        self.assertTrue(output.is_file())
        self.assertTrue(result["verified"])
        with zipfile.ZipFile(output) as archive:
            self.assertIsNone(archive.testzip())
            xml = archive.read("content.xml").decode("utf-8")
        self.assertIn("Business Plan", xml)
        self.assertIn("Customer discovery", xml)

    def test_existing_odt_is_never_overwritten(self):
        source = self.root / "report.md"
        source.write_text("# Report\n\nA report with enough content.", encoding="utf-8")
        original = self.root / "report.odt"
        original.write_bytes(b"user document")
        result = export_workspace_text_to_odt(self.root, "report.md")
        self.assertEqual(result["path"], "report-writer-1.odt")
        self.assertEqual(original.read_bytes(), b"user document")

    def test_export_rejects_unsupported_or_missing_files(self):
        with self.assertRaises(ValueError):
            export_workspace_text_to_odt(self.root, "image.bmp")
        with self.assertRaises(FileNotFoundError):
            export_workspace_text_to_odt(self.root, "missing.md")


if __name__ == "__main__":
    unittest.main()
