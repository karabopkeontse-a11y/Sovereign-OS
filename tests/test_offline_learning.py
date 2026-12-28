"""Tests for offline knowledge import, export and retrieval evaluation."""
import json
import tempfile
import unittest
from pathlib import Path

from sovereign_core.offline_learning import (
    OfflineKnowledgeError, evaluate_retrieval, export_workspace,
    import_dataset, load_jsonl,
)
from sovereign_core.workspaces import WorkspaceService


class OfflineKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "sovereign.sqlite3"
        self.service = WorkspaceService(self.db)
        self.workspace = self.service.ensure_default_workspaces()[0]

    def tearDown(self):
        self.temp.cleanup()

    def test_import_is_workspace_scoped_unverified_and_idempotent(self):
        records = [
            {"content": "Run Python unit tests offline.", "kind": "procedure", "confidence": 0.9},
            {"content": "Keep cloud processing disabled by default.", "kind": "decision", "confidence": 1.0},
        ]
        first = import_dataset(self.service, self.workspace.id, records, "starter.jsonl")
        second = import_dataset(self.service, self.workspace.id, records, "starter.jsonl")
        self.assertEqual(first["imported"], 2)
        self.assertEqual(first["review_required"], 2)
        self.assertEqual(first["verified_automatically"], 0)
        self.assertEqual(second["imported"], 0)
        self.assertEqual(second["duplicates_skipped"], 2)
        memories = self.service.list_memories(self.workspace.id)
        self.assertEqual(len(memories), 2)
        self.assertTrue(all(not item.verified for item in memories))
        other = self.service.ensure_default_workspaces()[1]
        self.assertEqual(self.service.list_memories(other.id), [])

    def test_jsonl_validation_rejects_bad_records(self):
        path = Path(self.temp.name) / "bad.jsonl"
        path.write_text(json.dumps({"content": "x", "kind": "unknown"}) + "\n", encoding="utf-8")
        with self.assertRaises(OfflineKnowledgeError):
            load_jsonl(path)

    def test_export_preserves_provenance_and_verification_state(self):
        self.service.remember(
            self.workspace.id, "The test command is python -m unittest.",
            kind="procedure", source="user-curated", confidence=0.95, verified=True,
        )
        exported = export_workspace(self.service, self.workspace.id)
        item = json.loads(exported.splitlines()[0])
        self.assertEqual(item["source"], "user-curated")
        self.assertTrue(item["verified"])
        self.assertEqual(item["kind"], "procedure")

    def test_evaluation_uses_verified_only_by_default(self):
        self.service.remember(
            self.workspace.id, "Build applications with the local Python toolchain.",
            kind="procedure", verified=False,
        )
        cases = [{"query": "local Python toolchain", "expected_contains": ["Build applications"]}]
        result = evaluate_retrieval(self.service, self.workspace.id, cases)
        self.assertEqual(result["passed"], 0)
        self.service.verify(self.workspace.id, self.service.list_memories(self.workspace.id)[0].id)
        result = evaluate_retrieval(self.service, self.workspace.id, cases)
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["pass_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
