import hashlib
import tempfile
import unittest
from pathlib import Path

from sovereign_core.deliverables import save_collaboration_deliverable


class CollaborationDeliverableTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "sovereign.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def test_deliverable_is_saved_and_readback_verified_in_workspace_scope(self):
        result = save_collaboration_deliverable(
            self.db, "workspace-a", "12345678-abcd", "Business Idea",
            "A complete business concept with customer, pricing, operating model, "
            "validation steps, risks, assumptions and a practical launch sequence."
        )
        target = self.db.parent / "agent_workspace" / "workspace-a" / result["path"]
        self.assertTrue(target.is_file())
        self.assertIn("# Business Idea", target.read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), result["sha256"])
        self.assertTrue(result["created"])
        self.assertTrue(result["document_path"].endswith(".odt"))
        document = self.db.parent / "agent_workspace" / "workspace-a" / result["document_path"]
        self.assertTrue(document.is_file())
        import zipfile
        with zipfile.ZipFile(document) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("content.xml", archive.namelist())
        self.assertFalse((self.db.parent / "agent_workspace" / "workspace-b" / result["path"]).exists())

    def test_retry_reconciles_identical_deliverable_without_overwriting(self):
        args = (
            self.db, "workspace-a", "12345678-abcd", "Business Idea",
            "A complete business concept with customer, pricing, operating model, "
            "validation steps, risks, assumptions and a practical launch sequence."
        )
        first = save_collaboration_deliverable(*args)
        second = save_collaboration_deliverable(*args)
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertTrue(second["reconciled"])
        self.assertEqual(first["sha256"], second["sha256"])

    def test_conflicting_existing_deliverable_is_never_overwritten(self):
        args = (
            self.db, "workspace-a", "12345678-abcd", "Business Idea",
            "A complete business concept with customer, pricing, operating model, "
            "validation steps, risks, assumptions and a practical launch sequence."
        )
        first = save_collaboration_deliverable(*args)
        target = self.db.parent / "agent_workspace" / "workspace-a" / first["path"]
        target.write_text("User-edited file; preserve this.", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            save_collaboration_deliverable(*args)
        self.assertEqual(target.read_text(encoding="utf-8"), "User-edited file; preserve this.")

    def test_conflicting_odt_is_never_overwritten(self):
        args = (
            self.db, "workspace-a", "87654321-abcd", "Business Idea",
            "A complete business concept with customer, pricing, operating model, "
            "validation steps, risks, assumptions and a practical launch sequence."
        )
        root = self.db.parent / "agent_workspace" / "workspace-a"
        folder = root / "deliverables"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "business-idea-87654321.odt"
        target.write_bytes(b"existing user document")
        with self.assertRaises(FileExistsError):
            save_collaboration_deliverable(*args)
        self.assertEqual(target.read_bytes(), b"existing user document")

    def test_invalid_run_id_and_short_content_are_rejected(self):
        with self.assertRaises(ValueError):
            save_collaboration_deliverable(
                self.db, "workspace-a", "bad", "Title", "x" * 100
            )
        with self.assertRaises(ValueError):
            save_collaboration_deliverable(
                self.db, "workspace-a", "12345678", "Title", "too short"
            )


if __name__ == "__main__":
    unittest.main()
