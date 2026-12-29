import tempfile
import unittest
from pathlib import Path

from sovereign_core.responsibilities import (
    ResponsibilityStore, review_responsibility, responsibility_review_executor,
)


def valid_payload():
    return {
        "owner": "Workspace owner",
        "agent": "Researcher",
        "responsibility": "Keep the opportunity pipeline current",
        "operations_scope": "Read approved public sources, update this workspace tracker, and flag decisions.",
        "cadence": "Every weekday morning",
        "triggers": ["New qualified opportunity appears"],
        "key_results": ["Every lead has a source, owner, status and next step"],
        "engagement": "Escalate missing evidence, deadlines under 24 hours and all external actions.",
        "term_start": "2026-12-28T00:00:00+00:00",
        "term_end": "2027-03-31T23:59:00+00:00",
        "allowed_sources": ["Approved public websites"],
        "allowed_tools": ["workspace.search_files"],
    }


class ResponsibilityStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ResponsibilityStore(Path(self.temp.name) / "test.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_create_and_list_are_workspace_scoped(self):
        created = self.store.create("workspace-a", valid_payload())
        self.assertTrue(created["id"].startswith("resp_"))
        self.assertEqual(created["workspace_id"], "workspace-a")
        self.assertEqual(len(self.store.list_for_workspace("workspace-a")), 1)
        self.assertEqual(self.store.list_for_workspace("workspace-b"), [])
        self.assertIsNone(self.store.get("workspace-b", created["id"]))

    def test_status_changes_only_within_owning_workspace(self):
        created = self.store.create("workspace-a", valid_payload())
        with self.assertRaises(KeyError):
            self.store.set_status("workspace-b", created["id"], "paused")
        paused = self.store.set_status("workspace-a", created["id"], "paused")
        self.assertEqual(paused["status"], "paused")

    def test_requires_measurable_key_result_and_finite_term(self):
        payload = valid_payload()
        payload["key_results"] = []
        with self.assertRaisesRegex(ValueError, "measurable key result"):
            self.store.create("workspace-a", payload)
        payload = valid_payload()
        payload["term_end"] = "2026-12-01T00:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "Term dates"):
            self.store.create("workspace-a", payload)

    def test_defaults_external_and_high_impact_actions_to_human_approval(self):
        created = self.store.create("workspace-a", valid_payload())
        policy = created["approval_policy"]
        for action in ("external_communication", "publishing", "purchases_or_paid_compute", "physical_actuation"):
            self.assertEqual(policy[action], "human_approval")

    def test_requested_policy_cannot_override_human_approval_boundary(self):
        payload = valid_payload()
        payload["approval_policy"] = {"publishing": "autonomous"}
        created = self.store.create("workspace-a", payload)
        self.assertEqual(created["approval_policy"]["publishing"], "human_approval")
        self.assertEqual(created["approval_policy"]["requested"]["publishing"], "autonomous")

    def test_review_blocks_incomplete_records_and_never_authorizes_execution(self):
        result = review_responsibility({"responsibility": "Do work"})
        self.assertEqual(result["status"], "blocked")
        self.assertGreater(result["blockers"], 0)
        self.assertFalse(result["execution_authorized"])

    def test_complete_record_without_evidence_needs_evidence(self):
        created = self.store.create("workspace-a", valid_payload())
        result = review_responsibility(created)
        self.assertEqual(result["status"], "needs_evidence")
        self.assertEqual(result["warnings"], 1)
        self.assertFalse(result["execution_authorized"])


    def test_human_review_dispositions_are_workspace_scoped_and_idempotent(self):
        created = self.store.create("workspace-a", valid_payload())
        record = self.store.record_review_decision(
            "workspace-a", created["id"], "mission-123", "needs_changes",
            "Attach source evidence before accepting.", "workspace-owner",
        )
        self.assertEqual(record["decision"], "needs_changes")
        self.assertEqual(record["workspace_id"], "workspace-a")
        self.assertEqual(self.store.list_review_decisions("workspace-a")[0]["mission_id"], "mission-123")
        self.assertEqual(self.store.list_review_decisions("workspace-b"), [])
        with self.assertRaisesRegex(ValueError, "already been recorded"):
            self.store.record_review_decision(
                "workspace-a", created["id"], "mission-123", "accepted"
            )
        with self.assertRaises(KeyError):
            self.store.record_review_decision(
                "workspace-b", created["id"], "mission-456", "accepted"
            )

    def test_review_executor_applies_immutable_workspace_evidence_snapshot(self):
        from sovereign_core.agent_tools import workspace_root

        payload = valid_payload()
        payload["allowed_sources"] = ["workspace://"]
        created = self.store.create("workspace-a", payload)
        root = workspace_root(Path(self.temp.name) / "test.sqlite3", "workspace-a")
        (root / "proof.txt").write_text(
            "The deliverable was checked.", encoding="utf-8"
        )

        class Context:
            workspace_id = "workspace-a"
            def check_cancelled(self):
                return None

        executor = responsibility_review_executor(Path(self.temp.name) / "test.sqlite3")
        result = executor({
            "payload": {
                "kind": "responsibility_due_review",
                "responsibility_id": created["id"],
                "review_only": True,
                "review_cycle": 1,
                "evidence": [{
                    "source": "workspace://proof.txt",
                    "observation": "The deliverable was checked.",
                }],
            }
        }, Context())
        self.assertEqual(result["review_status"], "ready_for_human_review")
        self.assertEqual(result["review"]["verified_evidence_count"], 1)
        self.assertFalse(result["execution_authorized"])

    def test_due_review_executor_only_reviews_and_never_authorizes_execution(self):
        created = self.store.create("workspace-a", valid_payload())

        class Context:
            workspace_id = "workspace-a"
            def check_cancelled(self):
                return None

        executor = responsibility_review_executor(Path(self.temp.name) / "test.sqlite3")
        result = executor({
            "payload": {
                "kind": "responsibility_due_review",
                "responsibility_id": created["id"],
                "review_only": True,
            }
        }, Context())
        self.assertEqual(result["review_status"], "needs_evidence")
        self.assertEqual(result["next_action"], "human_review")
        self.assertFalse(result["execution_authorized"])

    def test_workspace_evidence_requires_allowlist_and_exact_observation_match(self):
        created = self.store.create("workspace-a", {**valid_payload(), "allowed_sources": ["workspace://"]})
        root = Path(self.temp.name) / "agent_workspace" / "workspace-a"
        (root / "pipeline").mkdir(parents=True)
        (root / "pipeline" / "lead-42.txt").write_text(
            "Lead record includes owner and next step.", encoding="utf-8"
        )
        result = review_responsibility(created, [
            {"source": "workspace://pipeline/lead-42.txt", "observation": "Lead record includes owner and next step."}
        ], root)
        self.assertEqual(result["status"], "ready_for_human_review")
        self.assertEqual(result["verified_evidence_count"], 1)
        self.assertFalse(result["execution_authorized"])

    def test_external_or_unresolved_evidence_is_never_counted_as_verified(self):
        created = self.store.create("workspace-a", valid_payload())
        result = review_responsibility(created, [
            {"source": "https://example.com/report", "observation": "Report says revenue increased."}
        ], Path(self.temp.name))
        self.assertEqual(result["status"], "needs_evidence")
        self.assertEqual(result["verified_evidence_count"], 0)
        self.assertEqual(result["evidence_checks"][0]["status"], "unverified")

    def test_workspace_evidence_rejects_path_traversal_and_symlinks(self):
        created = self.store.create("workspace-a", {**valid_payload(), "allowed_sources": ["workspace://"]})
        root = Path(self.temp.name) / "workspace-root"
        root.mkdir()
        traversal = review_responsibility(created, [
            {"source": "workspace://../outside.txt", "observation": "secret"}
        ], root)
        self.assertEqual(traversal["evidence_checks"][0]["status"], "unresolved")
        self.assertFalse(traversal["execution_authorized"])

        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("Sensitive content.", encoding="utf-8")
        link = root / "linked.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("Symbolic links are unavailable in this test environment.")
        symlink = review_responsibility(created, [
            {"source": "workspace://linked.txt", "observation": "Sensitive content."}
        ], root)
        self.assertEqual(symlink["evidence_checks"][0]["status"], "unresolved")
        self.assertIn("Symbolic-link", symlink["evidence_checks"][0]["reason"])
        drive_path = review_responsibility(created, [
            {"source": "workspace://C:/outside.txt", "observation": "secret"}
        ], root)
        self.assertEqual(drive_path["evidence_checks"][0]["status"], "unresolved")


if __name__ == "__main__":
    unittest.main()
