"""Tests for deterministic, privacy-bounded workspace briefings."""
import unittest
from types import SimpleNamespace

from sovereign_core.briefing import build_workspace_briefing


class WorkspaceBriefingTests(unittest.TestCase):
    def test_counts_and_actionable_items_are_derived_from_saved_records(self):
        workspace = SimpleNamespace(id="w1", name="Studio")
        missions = [
            {"id": "m1", "title": "Draft", "status": "completed", "updated_at": "2026-12-01"},
            {"id": "m2", "title": "Research", "status": "failed", "updated_at": "2026-12-02",
             "last_error": "provider timeout"},
        ]
        problems = [
            SimpleNamespace(id="p1", title="Awaiting review", status="awaiting_approval",
                            updated_at="2026-12-03"),
            SimpleNamespace(id="p2", title="Done", status="completed", updated_at="2026-12-04"),
        ]
        approvals = [{"id": "a1", "approval_type": "agent_step",
                      "task_title": "Publish", "risk_level": "high",
                      "created_at": "2026-12-03", "expires_at": "2026-12-04"}]
        activity = [
            {"id": "e1", "source": "verification", "event_type": "verification",
             "to_status": "passed", "created_at": "2026-12-03"},
            {"id": "e2", "source": "verification", "event_type": "verification",
             "to_status": "failed", "created_at": "2026-12-04"},
        ]
        result = build_workspace_briefing(workspace, missions, problems, approvals, activity)
        self.assertEqual(result["workspace_id"], "w1")
        self.assertEqual(result["summary"]["missions_by_status"], {"completed": 1, "failed": 1})
        self.assertEqual(result["summary"]["tasks_by_status"], {
            "awaiting_approval": 1, "completed": 1,
        })
        self.assertEqual(result["summary"]["pending_approvals"], 1)
        self.assertEqual(result["summary"]["verified_checks"], 1)
        self.assertEqual(result["summary"]["failed_checks"], 1)
        self.assertEqual([item["id"] for item in result["attention"]], ["p1"])
        self.assertTrue(result["recent_missions"][0]["has_error"])
        self.assertEqual(result["recent_missions"][0]["failure_category"], "unclassified")
        self.assertIn(
            "Open the saved task or mission timeline.",
            result["recent_missions"][0]["next_action"]["steps"],
        )

    def test_never_returns_raw_payloads_or_event_details(self):
        workspace = {"id": "w1", "name": "Private"}
        mission = {"id": "m1", "title": "Safe", "status": "completed",
                   "payload": {"secret": "must-not-leak"},
                   "last_error": "token=must-not-leak"}
        event = {"id": "e1", "event_type": "tool_run",
                 "detail": "private file content", "output_summary": "sensitive",
                 "created_at": "2026-12-01"}
        result = build_workspace_briefing(workspace, [mission], [], [], [event])
        serialized = repr(result)
        self.assertNotIn("must-not-leak", serialized)
        self.assertNotIn("private file content", serialized)
        self.assertNotIn("sensitive", serialized)

    def test_requires_workspace_and_bounds_requested_items(self):
        with self.assertRaises(ValueError):
            build_workspace_briefing({}, [], [], [], [])
        workspace = {"id": "w1", "name": "Workspace"}
        missions = [{"id": str(i), "title": str(i), "status": "queued"} for i in range(30)]
        result = build_workspace_briefing(workspace, missions, [], [], [], limit=1000)
        self.assertEqual(len(result["recent_missions"]), 20)


if __name__ == "__main__":
    unittest.main()

    def test_recovery_playbooks_offer_specific_steps_and_safe_destinations(self):
        workspace = {"id": "w1", "name": "Studio"}
        problems = [
            {"id": "p1", "title": "Permission blocked", "status": "blocked",
             "last_error": "PermissionError: denied"},
            {"id": "p2", "title": "Missing file", "status": "failed",
             "last_error": "FileNotFoundError: missing"},
        ]
        missions = [
            {"id": "m1", "title": "Provider timeout", "status": "failed",
             "last_error": "TimeoutError: timed out"},
        ]
        result = build_workspace_briefing(workspace, missions, problems, [], [])
        blocked = next(item for item in result["attention"] if item["id"] == "p1")
        missing = next(item for item in result["attention"] if item["id"] == "p2")
        self.assertEqual(blocked["recovery"]["destination"], "agent")
        self.assertIn("Security Centre", blocked["recovery"]["steps"][0])
        self.assertEqual(missing["recovery"]["destination"], "files")
        self.assertIn("Workspace Files", missing["recovery"]["steps"][0])
        self.assertEqual(result["recent_missions"][0]["next_action"]["destination"], "models")
        self.assertIn("duplicate", result["recent_missions"][0]["next_action"]["tip"])
