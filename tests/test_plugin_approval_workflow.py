"""Persistent plugin approval queue and Approval Centre integration tests."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from sovereign_core.api import create_app
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import (
    PluginAdapter, PluginApprovalRequired, PluginRuntime,
)
from sovereign_core.store import TaskStore
from sovereign_core.workspaces import WorkspaceService


class RecordingAdapter(PluginAdapter):
    execution_targets = frozenset({"local"})

    def __init__(self):
        self.calls = []

    def execute(self, context, payload):
        self.calls.append((context, dict(payload)))
        return {"accepted": True, "workspace_id": context.workspace_id}


class PersistentPluginApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "approvals.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = self.workspaces.tasks
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.workspace = next(
            item for item in self.workspaces.list_workspaces()
            if item.name == "Nikolai Creative Studio"
        )
        self.other_workspace = next(
            item for item in self.workspaces.list_workspaces()
            if item.name == "SmartFlow BW"
        )
        self.lifecycle.register(
            plugin_id="approval.demo", name="Approval Demo", version="1.2.0",
            source_type="builtin",
            capabilities=[{
                "capability_id": "demo.publish",
                "execution_target": "local",
                "risk_level": "high",
                "contract": {"input": "object", "description": "Publish one approved item"},
            }],
        )
        self.lifecycle.install(self.workspace.id, "approval.demo")
        self.lifecycle.set_permission(
            self.workspace.id, "approval.demo", "demo.publish", True
        )
        self.lifecycle.set_enabled(self.workspace.id, "approval.demo", True)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.adapter = RecordingAdapter()
        self.runtime.register_builtin("approval.demo", "demo.publish", self.adapter)

    def tearDown(self):
        self.temp.cleanup()

    def create_pending(self, payload=None):
        with self.assertRaises(PluginApprovalRequired) as caught:
            self.runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish",
                payload or {"title": "Approved launch", "destination": "local-preview"},
            )
        self.assertTrue(caught.exception.approval_id)
        return caught.exception.approval_id

    def approve(self, request_id):
        return self.tasks.decide_plugin_approval_request(
            self.workspace.id, request_id, "approved",
            decided_by="test_authenticated_owner", note="Reviewed exact action.",
        )

    def test_request_is_durable_workspace_scoped_and_does_not_execute(self):
        request_id = self.create_pending()
        pending = self.tasks.list_plugin_approval_requests(self.workspace.id)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["id"], request_id)
        self.assertEqual(pending[0]["status"], "pending")
        self.assertEqual(pending[0]["plugin_version"], "1.2.0")
        self.assertEqual(pending[0]["risk_level"], "high")
        self.assertEqual(self.tasks.list_plugin_approval_requests(
            self.other_workspace.id
        ), [])
        self.assertEqual(self.adapter.calls, [])

        reopened = TaskStore(self.db_path)
        persisted = reopened.list_plugin_approval_requests(self.workspace.id)
        self.assertEqual(persisted[0]["id"], request_id)

    def test_approval_is_bound_to_exact_payload_and_consumed_once(self):
        payload = {"title": "Approved launch", "destination": "local-preview"}
        request_id = self.create_pending(payload)
        self.approve(request_id)

        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish",
                {"title": "Changed after approval", "destination": "public"},
                approval_request_id=request_id,
            )
        self.assertEqual(self.adapter.calls, [])

        result = self.runtime.invoke(
            self.workspace.id, "approval.demo", "demo.publish", payload,
            approval_request_id=request_id,
        )
        self.assertTrue(result["accepted"])
        self.assertEqual(len(self.adapter.calls), 1)
        record = self.tasks.list_plugin_approval_requests(
            self.workspace.id, status="consumed"
        )
        self.assertEqual([item["id"] for item in record], [request_id])
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish", payload,
                approval_request_id=request_id,
            )
        self.assertEqual(len(self.adapter.calls), 1)

    def test_rejected_request_cannot_be_executed(self):
        request_id = self.create_pending()
        self.tasks.decide_plugin_approval_request(
            self.workspace.id, request_id, "rejected",
            decided_by="test_authenticated_owner", note="Not authorized.",
        )
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish",
                {"title": "Approved launch", "destination": "local-preview"},
                approval_request_id=request_id,
            )
        self.assertEqual(self.adapter.calls, [])

    def test_cross_workspace_decision_is_rejected(self):
        request_id = self.create_pending()
        with self.assertRaisesRegex(ValueError, "not found in this workspace"):
            self.tasks.decide_plugin_approval_request(
                self.other_workspace.id, request_id, "approved",
                decided_by="test_authenticated_owner",
            )
        self.assertEqual(self.adapter.calls, [])

    def test_revocation_after_approval_blocks_dispatch_and_fails_request(self):
        request_id = self.create_pending()
        self.approve(request_id)
        self.lifecycle.set_permission(
            self.workspace.id, "approval.demo", "demo.publish", False
        )
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish",
                {"title": "Approved launch", "destination": "local-preview"},
                approval_request_id=request_id,
            )
        self.assertEqual(self.adapter.calls, [])
        failed = self.tasks.list_plugin_approval_requests(
            self.workspace.id, status="failed"
        )
        self.assertEqual(failed[0]["id"], request_id)
        self.assertEqual(failed[0]["error_type"], "PermissionError")

    def test_revocation_at_final_dispatch_gate_blocks_adapter(self):
        request_id = self.create_pending()
        self.approve(request_id)
        original_record = self.lifecycle.record_runtime_event

        def revoke_after_start(workspace_id, plugin_id, event_type, actor="runtime", details=None):
            result = original_record(workspace_id, plugin_id, event_type, actor, details)
            if event_type == "execution_started":
                self.lifecycle.set_permission(
                    self.workspace.id, "approval.demo", "demo.publish", False
                )
            return result

        self.lifecycle.record_runtime_event = revoke_after_start
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish",
                {"title": "Approved launch", "destination": "local-preview"},
                approval_request_id=request_id,
            )
        self.assertEqual(self.adapter.calls, [])
        failed = self.tasks.list_plugin_approval_requests(
            self.workspace.id, status="failed"
        )
        self.assertEqual(failed[0]["id"], request_id)

    def test_expired_request_cannot_be_approved(self):
        request_id = self.create_pending()
        db = sqlite3.connect(self.db_path)
        try:
            db.execute(
                "UPDATE plugin_approval_requests SET expires_at=? WHERE id=?",
                ("2000-01-01T00:00:00+00:00", request_id),
            )
            db.commit()
        finally:
            db.close()
        with self.assertRaisesRegex(ValueError, "expired"):
            self.approve(request_id)
        self.assertEqual(
            self.tasks.list_plugin_approval_requests(
                self.workspace.id, status="expired"
            )[0]["id"],
            request_id,
        )

    def test_adapter_failure_marks_approval_failed_without_replay(self):
        class FailingAdapter(RecordingAdapter):
            def execute(self, context, payload):
                self.calls.append((context, dict(payload)))
                raise RuntimeError("private failure detail")

        request_id = self.create_pending()
        self.approve(request_id)
        runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        failing = FailingAdapter()
        runtime.register_builtin("approval.demo", "demo.publish", failing)
        payload = {"title": "Approved launch", "destination": "local-preview"}
        with self.assertRaises(RuntimeError):
            runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish", payload,
                approval_request_id=request_id,
            )
        failed = self.tasks.list_plugin_approval_requests(
            self.workspace.id, status="failed"
        )
        self.assertEqual(failed[0]["error_type"], "RuntimeError")
        self.assertNotIn("private failure detail", str(failed[0]))
        with self.assertRaises(PermissionError):
            runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish", payload,
                approval_request_id=request_id,
            )
        self.assertEqual(len(failing.calls), 1)


class PluginApprovalCentreAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "approval-api.sqlite3"
        self.client_context = TestClient(
            create_app(self.db_path, token="test-approval-token")
        )
        self.client = self.client_context.__enter__()
        self.headers = {"Authorization": "Bearer test-approval-token"}
        self.state = self.client.app.state.sovereign
        self.workspace = next(
            item for item in self.state.workspaces.list_workspaces()
            if item.name == "Yard Truths"
        )
        self.other_workspace = next(
            item for item in self.state.workspaces.list_workspaces()
            if item.name == "SmartFlow BW"
        )
        self.state.plugins.register(
            plugin_id="api.approval", name="API Approval", version="1.0.0",
            source_type="builtin",
            capabilities=[{
                "capability_id": "api.publish", "execution_target": "local",
                "risk_level": "high", "contract": {"input": "object"},
            }],
        )
        self.state.plugins.install(self.workspace.id, "api.approval")
        self.state.plugins.set_permission(
            self.workspace.id, "api.approval", "api.publish", True
        )
        self.state.plugins.set_enabled(self.workspace.id, "api.approval", True)
        self.adapter = RecordingAdapter()
        self.state.plugin_runtime.register_builtin(
            "api.approval", "api.publish", self.adapter
        )

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.temp.cleanup()

    def test_approved_request_can_resume_after_mission_queue_failure(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired

        with self.assertRaises(PluginApprovalRequired) as caught:
            self.state.plugin_runtime.invoke(
                self.workspace.id, "api.approval", "api.publish",
                {"document": "resume-me", "destination": "preview"},
            )
        request_id = caught.exception.approval_id
        tasks = self.state.workspaces.tasks
        original_create = tasks.create_mission_job
        def fail_queue(*args, **kwargs):
            raise ValueError("simulated durable queue interruption")
        tasks.create_mission_job = fail_queue
        failed = self.client.post(
            "/api/v1/workspaces/"+self.workspace.id+
            "/plugins/approvals/"+request_id+"/decision",
            headers=self.headers, json={"approved": True, "note": "Approved once."},
        )
        self.assertEqual(failed.status_code, 409, failed.text)
        saved = tasks.get_plugin_approval_request(self.workspace.id, request_id)
        self.assertEqual(saved["status"], "approved")
        tasks.create_mission_job = original_create

        resumed = self.client.post(
            "/api/v1/workspaces/"+self.workspace.id+
            "/plugins/approvals/"+request_id+"/decision",
            headers=self.headers, json={"approved": True, "note": "Resume queueing."},
        )
        self.assertEqual(resumed.status_code, 200, resumed.text)
        self.assertEqual(resumed.json()["mission"]["status"], "queued")
        self.assertEqual(resumed.json()["mission"]["payload"]["approval_id"], request_id)
        duplicate = self.client.post(
            "/api/v1/workspaces/"+self.workspace.id+
            "/plugins/approvals/"+request_id+"/decision",
            headers=self.headers, json={"approved": True, "note": "Idempotent retry."},
        )
        self.assertEqual(duplicate.status_code, 200, duplicate.text)
        self.assertEqual(duplicate.json()["mission"]["id"], resumed.json()["mission"]["id"])
        self.assertEqual(self.adapter.calls, [])

    def test_expired_approved_request_cannot_be_queued_on_retry(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        with self.assertRaises(PluginApprovalRequired) as caught:
            self.state.plugin_runtime.invoke(
                self.workspace.id, "api.approval", "api.publish",
                {"document": "expired", "destination": "preview"},
            )
        request_id = caught.exception.approval_id
        tasks = self.state.workspaces.tasks
        original_create = tasks.create_mission_job
        def fail_queue(*args, **kwargs):
            raise ValueError("simulated durable queue interruption")
        tasks.create_mission_job = fail_queue
        approved = self.client.post(
            "/api/v1/workspaces/"+self.workspace.id+
            "/plugins/approvals/"+request_id+"/decision",
            headers=self.headers, json={"approved": True, "note": "Approved."},
        )
        self.assertEqual(approved.status_code, 409, approved.text)
        self.assertEqual(
            tasks.get_plugin_approval_request(self.workspace.id, request_id)["status"],
            "approved",
        )
        tasks.create_mission_job = original_create
        with tasks._connection() as db:
            db.execute(
                "UPDATE plugin_approval_requests SET expires_at=? WHERE id=? AND workspace_id=?",
                ("2000-01-01T00:00:00+00:00", request_id, self.workspace.id),
            )
        retry = self.client.post(
            "/api/v1/workspaces/"+self.workspace.id+
            "/plugins/approvals/"+request_id+"/decision",
            headers=self.headers, json={"approved": True, "note": "Retry."},
        )
        self.assertEqual(retry.status_code, 409, retry.text)
        self.assertIn("expired", retry.text.lower())
        self.assertIsNone(
            tasks.get_mission_job_by_idempotency_key(
                self.workspace.id, "plugin-approval:"+request_id
            )
        )
        self.assertEqual(self.adapter.calls, [])

    def test_plugin_request_appears_in_existing_approval_centre_and_decision_is_not_execution(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired

        with self.assertRaises(PluginApprovalRequired) as caught:
            self.state.plugin_runtime.invoke(
                self.workspace.id, "api.approval", "api.publish",
                {"document": "draft-v1", "destination": "preview"},
            )
        request_id = caught.exception.approval_id
        response = self.client.get(
            "/api/v1/approvals?workspace_id="+self.workspace.id,
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()["approvals"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["approval_type"], "plugin_runtime")
        self.assertEqual(items[0]["approval_id"], request_id)
        self.assertEqual(items[0]["plugin_version"], "1.0.0")
        self.assertEqual(items[0]["requested_details"]["document"], "draft-v1")

        cross_scope = self.client.post(
            "/api/v1/workspaces/"+self.other_workspace.id+
            "/plugins/approvals/"+request_id+"/decision",
            headers=self.headers, json={"approved": True, "note": "wrong workspace"},
        )
        self.assertEqual(cross_scope.status_code, 404)
        decision = self.client.post(
            "/api/v1/workspaces/"+self.workspace.id+
            "/plugins/approvals/"+request_id+"/decision",
            headers=self.headers, json={"approved": True, "note": "Reviewed."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        self.assertFalse(decision.json()["execution_started"])
        queued_mission = decision.json()["mission"]
        self.assertEqual(queued_mission["status"], "queued")
        self.assertEqual(queued_mission["payload"]["kind"], "plugin_runtime_invocation")
        self.assertEqual(queued_mission["payload"]["approval_id"], request_id)
        self.assertEqual(self.adapter.calls, [])
        remaining = self.client.get(
            "/api/v1/approvals?workspace_id="+self.workspace.id,
            headers=self.headers,
        ).json()["approvals"]
        self.assertEqual(remaining, [])

        result = self.state.plugin_runtime.invoke(
            self.workspace.id, "api.approval", "api.publish",
            {"document": "draft-v1", "destination": "preview"},
            approval_request_id=request_id,
        )
        self.assertTrue(result["accepted"])
        self.assertEqual(len(self.adapter.calls), 1)


if __name__ == "__main__":
    unittest.main()
