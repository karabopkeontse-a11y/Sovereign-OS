import tempfile
import gc
import unittest
import sqlite3
import json
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "Install requirements-api.txt to run REST API tests")
class ResponsibilityAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "api.sqlite3"
        self.client = TestClient(create_app(
            self.db_path,
            token="responsibility-test-token",
            enable_responsibility_worker=False,
        ))
        self.client.__enter__()
        self.headers = {"Authorization": "Bearer responsibility-test-token"}
        self.workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        self.workspace_id = self.workspaces[0]["id"]

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.client = None
        # Release app/service reference cycles before Windows removes SQLite files.
        gc.collect()
        self.temp.cleanup()

    def payload(self):
        return {
            "owner": "Workspace owner",
            "agent": "Researcher",
            "responsibility": "Maintain the qualified opportunity pipeline",
            "operations_scope": "Read approved public sources and update this workspace tracker only.",
            "cadence": "Weekdays at 09:00",
            "triggers": ["New opportunity is discovered"],
            "key_results": ["Every lead has source, owner, status and next step"],
            "engagement": "Escalate deadlines, uncertainty and all external actions.",
            "term_start": "2026-12-28T00:00:00+00:00",
            "term_end": "2027-03-31T23:59:00+00:00",
            "allowed_sources": ["Approved public websites"],
            "allowed_tools": ["workspace.search_files"],
        }

    def test_review_worker_is_independent_of_general_agent_execution_workers(self):
        temp = tempfile.TemporaryDirectory()
        try:
            app = create_app(
                Path(temp.name) / "review-worker.sqlite3",
                token="responsibility-review-worker-token",
                enable_mission_worker=False,
                enable_responsibility_worker=True,
            )
            with TestClient(app) as client:
                self.assertIsNotNone(client.app.state.responsibility_worker)
                self.assertIsNone(client.app.state.mission_worker)
                self.assertIsNone(client.app.state.plugin_mission_worker)
        finally:
            temp.cleanup()

    def test_endpoints_require_authentication_and_are_workspace_scoped(self):
        denied = self.client.get(f"/api/v1/workspaces/{self.workspace_id}/responsibilities")
        self.assertEqual(denied.status_code, 401)
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        self.assertEqual(created.status_code, 201, created.text)
        item = created.json()["responsibility"]
        self.assertFalse(created.json()["execution_authorized"])
        other = self.workspaces[-1]["id"]
        listed = self.client.get(f"/api/v1/workspaces/{other}/responsibilities", headers=self.headers)
        self.assertEqual(listed.json()["responsibilities"], [])
        wrong_scope = self.client.patch(
            f"/api/v1/workspaces/{other}/responsibilities/{item['id']}",
            headers=self.headers, json={"status": "paused"})
        self.assertEqual(wrong_scope.status_code, 404)

    def test_deterministic_review_never_grants_execution(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        review = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/review",
            headers=self.headers, json={"evidence": []})
        self.assertEqual(review.status_code, 200, review.text)
        self.assertEqual(review.json()["review"]["status"], "needs_evidence")
        self.assertFalse(review.json()["review"]["execution_authorized"])

    def test_daily_schedule_is_bounded_and_paused_with_responsibility(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        response = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/schedules",
            headers=self.headers,
            json={
                "recurrence_type": "daily",
                "local_time": "08:30",
                "timezone_name": "Africa/Gaborone",
                "start_date": "2026-12-28",
                "end_date": "2027-03-31",
            })
        self.assertEqual(response.status_code, 201, response.text)
        schedule = response.json()["schedule"]
        self.assertEqual(schedule["status"], "enabled")
        self.assertEqual(schedule["payload"]["kind"], "responsibility_due_review")
        self.assertEqual(schedule["payload"]["responsibility_id"], item["id"])
        paused = self.client.patch(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}",
            headers=self.headers, json={"status": "paused"})
        self.assertEqual(paused.status_code, 200, paused.text)
        schedules = self.client.get(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/schedules",
            headers=self.headers)
        self.assertEqual(schedules.status_code, 200)
        self.assertEqual(schedules.json()["schedules"][0]["status"], "disabled")

    def test_trigger_requires_declared_label_and_deduplicates_event_id(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        url = f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/triggers"
        rejected = self.client.post(
            url, headers=self.headers,
            json={"event_id": "evt-1", "trigger": "unlisted event"})
        self.assertEqual(rejected.status_code, 422)
        accepted = self.client.post(
            url, headers=self.headers,
            json={"event_id": "evt-1", "trigger": "New opportunity is discovered"})
        self.assertEqual(accepted.status_code, 202, accepted.text)
        job = accepted.json()["mission"]
        self.assertEqual(job["payload"]["kind"], "responsibility_due_review")
        self.assertEqual(job["payload"]["responsibility_id"], item["id"])
        repeated = self.client.post(
            url, headers=self.headers,
            json={"event_id": "evt-1", "trigger": "New opportunity is discovered"})
        self.assertEqual(repeated.status_code, 202, repeated.text)
        self.assertEqual(repeated.json()["mission"]["id"], job["id"])

    def test_due_promoter_advances_only_the_selected_responsibility_schedule(self):
        def create_responsibility():
            response = self.client.post(
                f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
                headers=self.headers, json=self.payload())
            self.assertEqual(response.status_code, 201, response.text)
            return response.json()["responsibility"]

        first = create_responsibility()
        second = create_responsibility()

        def create_schedule(item):
            response = self.client.post(
                f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/schedules",
                headers=self.headers,
                json={
                    "recurrence_type": "daily",
                    "local_time": "00:01",
                    "timezone_name": "Africa/Gaborone",
                    "start_date": "2026-12-28",
                    "end_date": "2027-03-31",
                })
            self.assertEqual(response.status_code, 201, response.text)
            return response.json()["schedule"]

        first_schedule = create_schedule(first)
        second_schedule = create_schedule(second)
        tasks = self.client.app.state.sovereign.workspaces.tasks
        promoted = tasks.promote_due_recurring_mission_schedules(
            self.workspace_id, limit=20, now="2027-01-01T12:00:00+00:00",
            schedule_id=first_schedule["id"])
        self.assertGreater(len(promoted), 0)
        self.assertTrue(all(
            job["payload"]["responsibility_id"] == first["id"] for job in promoted
        ))
        current = tasks.list_recurring_mission_schedules(self.workspace_id, limit=200)
        by_id = {entry["id"]: entry for entry in current}
        self.assertGreater(by_id[first_schedule["id"]]["next_run_utc"],
                           first_schedule["next_run_utc"])
        self.assertEqual(by_id[second_schedule["id"]]["next_run_utc"],
                         second_schedule["next_run_utc"])

    def test_weekly_schedule_requires_explicit_weekdays(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        response = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/schedules",
            headers=self.headers,
            json={
                "recurrence_type": "weekly",
                "local_time": "08:30",
                "timezone_name": "Africa/Gaborone",
                "start_date": "2026-12-28",
                "end_date": "2027-03-31",
                "weekdays": [],
            })
        self.assertEqual(response.status_code, 422)

    def test_status_lifecycle_is_validated(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        paused = self.client.patch(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}",
            headers=self.headers, json={"status": "paused"})
        self.assertEqual(paused.status_code, 200, paused.text)
        self.assertEqual(paused.json()["responsibility"]["status"], "paused")
        invalid = self.client.patch(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}",
            headers=self.headers, json={"status": "running"})
        self.assertEqual(invalid.status_code, 422)


    def test_mission_control_is_workspace_scoped_and_reports_governed_activity(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        self.assertEqual(created.status_code, 201, created.text)
        item = created.json()["responsibility"]
        schedule = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/schedules",
            headers=self.headers,
            json={
                "recurrence_type": "daily",
                "local_time": "08:30",
                "timezone_name": "Africa/Gaborone",
                "start_date": "2026-12-28",
                "end_date": "2027-03-31",
            })
        self.assertEqual(schedule.status_code, 201, schedule.text)
        trigger = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/triggers",
            headers=self.headers,
            json={"event_id": "mission-control-event", "trigger": "New opportunity is discovered"})
        self.assertEqual(trigger.status_code, 202, trigger.text)

        dashboard = self.client.get(
            f"/api/v1/workspaces/{self.workspace_id}/mission-control",
            headers=self.headers)
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        snapshot = dashboard.json()
        self.assertEqual(snapshot["workspace_id"], self.workspace_id)
        self.assertEqual(snapshot["responsibility_counts"]["active"], 1)
        self.assertEqual(snapshot["scheduled_review_count"], 1)
        self.assertEqual(snapshot["pending_review_count"], 1)
        self.assertFalse(snapshot["execution_authorized"])
        self.assertEqual(snapshot["recent_reviews"][0]["responsibility_id"], item["id"])
        self.assertEqual(snapshot["recent_reviews"][0]["mission_status"], "queued")
        self.assertIsNone(snapshot["recent_reviews"][0]["review_status"])
        other = self.workspaces[-1]["id"]
        other_snapshot = self.client.get(
            f"/api/v1/workspaces/{other}/mission-control", headers=self.headers)
        self.assertEqual(other_snapshot.status_code, 200)
        self.assertEqual(other_snapshot.json()["responsibility_counts"]["active"], 0)
        self.assertEqual(other_snapshot.json()["pending_review_count"], 0)



    def test_completed_responsibility_review_appears_in_approval_centre_and_decision_is_non_executable(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        mission = self.client.app.state.sovereign.workspaces.tasks.create_mission_job(
            self.workspace_id, "Review responsibility",
            {"kind": "responsibility_due_review", "responsibility_id": item["id"], "review_only": True},
            idempotency_key="approval-review-test",
        )
        result = {
            "kind": "responsibility_due_review",
            "responsibility_id": item["id"],
            "review": {
                "status": "ready_for_human_review", "blockers": 0, "warnings": 0,
                "findings": [], "evidence_count": 1, "execution_authorized": False,
            },
            "next_action": "human_review",
            "execution_authorized": False,
        }
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "UPDATE mission_jobs SET status='completed', result_json=?, completed_at=?, updated_at=? WHERE id=?",
                (json.dumps(result), "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:00+00:00", mission["id"]),
            )
            db.commit()
        pending = self.client.get("/api/v1/approvals?workspace_id="+self.workspace_id, headers=self.headers)
        self.assertEqual(pending.status_code, 200, pending.text)
        review_item = next(item for item in pending.json()["approvals"] if item["approval_type"] == "responsibility_review")
        self.assertEqual(review_item["mission_id"], mission["id"])
        decision_url = (
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}"
            f"/reviews/{mission['id']}/decision"
        )
        saved = self.client.post(
            decision_url, headers=self.headers,
            json={"decision": "accepted", "note": "Evidence reviewed."})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()["execution_authorized"])
        self.assertFalse(saved.json()["mission_created"])
        repeated = self.client.post(
            decision_url, headers=self.headers,
            json={"decision": "rejected", "note": "Duplicate decision attempt."})
        self.assertEqual(repeated.status_code, 409)
        refreshed = self.client.get("/api/v1/approvals?workspace_id="+self.workspace_id, headers=self.headers)
        self.assertFalse(any(x.get("mission_id") == mission["id"] for x in refreshed.json()["approvals"]))
        history = self.client.get(
            f"/api/v1/workspaces/{self.workspace_id}/mission-control", headers=self.headers
        )
        self.assertEqual(history.status_code, 200, history.text)
        accepted = next(row for row in history.json()["review_history"] if row["mission_id"] == mission["id"])
        self.assertEqual(accepted["decision"], "accepted")
        self.assertFalse(accepted["can_request_re_review"])


    def test_review_evidence_fields_are_bounded(self):
        too_long = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = too_long.json()["responsibility"]
        response = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}/review",
            headers=self.headers,
            json={"evidence": [{"source": "x" * 1025, "observation": "claim"}]})
        self.assertEqual(response.status_code, 422)

    def test_needs_changes_allows_exactly_one_audited_human_requested_re_review(self):
        created = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities",
            headers=self.headers, json=self.payload())
        item = created.json()["responsibility"]
        tasks = self.client.app.state.sovereign.workspaces.tasks
        previous = tasks.create_mission_job(
            self.workspace_id, "Initial responsibility review",
            {"kind": "responsibility_due_review", "responsibility_id": item["id"],
             "review_only": True, "review_cycle": 0},
            idempotency_key="initial-review-for-rereview",
        )
        result = {
            "kind": "responsibility_due_review", "responsibility_id": item["id"],
            "review": {"status": "needs_evidence", "blockers": 0, "warnings": 1,
                       "findings": [], "evidence_count": 0, "execution_authorized": False},
            "execution_authorized": False,
        }
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "UPDATE mission_jobs SET status='completed', result_json=?, completed_at=?, updated_at=? WHERE id=?",
                (json.dumps(result), "2026-12-28T10:00:00+00:00",
                 "2026-12-28T10:00:00+00:00", previous["id"]))
            db.commit()
        decision_url = (
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}"
            f"/reviews/{previous['id']}/decision"
        )
        decision = self.client.post(
            decision_url, headers=self.headers,
            json={"decision": "needs_changes", "note": "Attach the missing workspace evidence."})
        self.assertEqual(decision.status_code, 200, decision.text)
        before_queue = self.client.get(
            f"/api/v1/workspaces/{self.workspace_id}/mission-control", headers=self.headers
        ).json()["review_history"]
        recoverable = next(row for row in before_queue if row["mission_id"] == previous["id"])
        self.assertTrue(recoverable["can_request_re_review"])
        pending_followup = self.client.get(
            "/api/v1/approvals?workspace_id=" + self.workspace_id,
            headers=self.headers,
        )
        self.assertEqual(pending_followup.status_code, 200, pending_followup.text)
        self.assertTrue(any(
            item["approval_type"] == "responsibility_re_review"
            and item["mission_id"] == previous["id"]
            for item in pending_followup.json()["approvals"]
        ))
        rereview_url = decision_url.replace("/decision", "/re-review")
        evidence = [{"source": "workspace://proof.txt", "observation": "The deliverable was checked."}]
        queued = self.client.post(rereview_url, headers=self.headers, json={"evidence": evidence})
        self.assertEqual(queued.status_code, 202, queued.text)
        self.assertFalse(queued.json()["execution_authorized"])
        self.assertEqual(queued.json()["review_cycle"], 1)
        job = queued.json()["mission"]
        self.assertEqual(job["payload"]["re_review_of"], previous["id"])
        self.assertEqual(job["payload"]["evidence"], evidence)
        history_after_queue = self.client.get(
            f"/api/v1/workspaces/{self.workspace_id}/mission-control", headers=self.headers
        ).json()["review_history"]
        linked = next(row for row in history_after_queue if row["mission_id"] == previous["id"])
        self.assertEqual(linked["follow_up_mission_id"], job["id"])
        self.assertEqual(linked["follow_up_status"], "queued")
        self.assertEqual(linked["follow_up_evidence_count"], 1)
        self.assertFalse(linked["can_request_re_review"])
        after_queue = self.client.get(
            "/api/v1/approvals?workspace_id=" + self.workspace_id,
            headers=self.headers,
        )
        self.assertFalse(any(
            item["approval_type"] == "responsibility_re_review"
            and item["mission_id"] == previous["id"]
            for item in after_queue.json()["approvals"]
        ))
        repeated = self.client.post(rereview_url, headers=self.headers, json={"evidence": evidence})
        self.assertEqual(repeated.status_code, 202, repeated.text)
        self.assertEqual(repeated.json()["mission"]["id"], job["id"])
        changed_evidence = self.client.post(
            rereview_url, headers=self.headers,
            json={"evidence": [{"source": "workspace://different.txt", "observation": "Changed claim."}]})
        self.assertEqual(changed_evidence.status_code, 409)
        final_result = {
            "review": {
                "status": "ready_for_human_review",
                "blockers": 0,
                "warnings": 0,
                "findings": [],
                "evidence_count": 1,
                "verified_evidence_count": 1,
                "execution_authorized": False,
            },
            "review_status": "ready_for_human_review",
            "execution_authorized": False,
        }
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "UPDATE mission_jobs SET status='completed', result_json=?, completed_at=?, updated_at=? WHERE id=?",
                (json.dumps(final_result), "2026-12-28T11:00:00+00:00",
                 "2026-12-28T11:00:00+00:00", job["id"]),
            )
            db.commit()
        third = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}"
            f"/reviews/{job['id']}/re-review",
            headers=self.headers, json={"evidence": evidence})
        self.assertEqual(third.status_code, 409)
        self.assertFalse(third.json().get("execution_authorized", False))
        final_decision = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/responsibilities/{item['id']}"
            f"/reviews/{job['id']}/decision",
            headers=self.headers,
            json={"decision": "needs_changes", "note": "One re-review was already used."},
        )
        self.assertEqual(final_decision.status_code, 409)


if __name__ == "__main__":
    unittest.main()
