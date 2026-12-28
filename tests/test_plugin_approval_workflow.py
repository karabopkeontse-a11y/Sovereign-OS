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


    def test_approved_request_is_failed_when_dispatch_preflight_rejects_action(self):
        class PreflightFailingAdapter(RecordingAdapter):
            def validate(self, context, payload):
                raise ValueError("workspace image changed after approval")

        request_id = self.create_pending()
        self.approve(request_id)
        runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        adapter = PreflightFailingAdapter()
        runtime.register_builtin("approval.demo", "demo.publish", adapter)

        with self.assertRaisesRegex(ValueError, "changed after approval"):
            runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish",
                {"title": "Approved launch", "destination": "local-preview"},
                approval_request_id=request_id,
            )

        failed = self.tasks.get_plugin_approval_request(self.workspace.id, request_id)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error_type"], "ValueError")
        self.assertEqual(adapter.calls, [])

    def test_adapter_exception_keeps_approval_executing_without_replay(self):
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
        from sovereign_core.plugin_runtime import PluginExecutionOutcomeUncertain
        with self.assertRaises(PluginExecutionOutcomeUncertain):
            runtime.invoke(
                self.workspace.id, "approval.demo", "demo.publish", payload,
                approval_request_id=request_id,
            )
        uncertain = self.tasks.get_plugin_approval_request(self.workspace.id, request_id)
        self.assertEqual(uncertain["status"], "executing")
        self.assertNotIn("private failure detail", str(uncertain))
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



    def test_paint_image_removed_after_approval_fails_with_safe_diagnostic_and_closes_approval(self):
        import struct
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.worker import MissionWorkerSupervisor
        from sovereign_core.plugin_runtime import plugin_runtime_invocation_executor

        plugin_id = "sovereign.paint"
        capability_id = "paint.open_workspace_image"
        self.state.plugins.install(self.workspace.id, plugin_id)
        self.state.plugins.set_permission(
            self.workspace.id, plugin_id, capability_id, True,
            note="Workspace owner granted Paint access",
        )
        self.state.plugins.set_enabled(self.workspace.id, plugin_id, True)
        root = workspace_root(self.db_path, self.workspace.id)
        paint_dir = root / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        source = paint_dir / "removed-after-approval.bmp"
        source.write_bytes(
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )

        requested = self.client.post(
            "/api/v1/workspaces/" + self.workspace.id + "/plugins/" + plugin_id
            + "/request-approval",
            headers=self.headers,
            json={"capability_id": capability_id, "payload": {"path": "paint/removed-after-approval.bmp"}},
        )
        self.assertEqual(requested.status_code, 202, requested.text)
        approval_id = requested.json()["approval_id"]
        decision = self.client.post(
            "/api/v1/workspaces/" + self.workspace.id
            + "/plugins/approvals/" + approval_id + "/decision",
            headers=self.headers,
            json={"approved": True, "note": "Approve this one image handoff."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        mission = decision.json()["mission"]
        source.unlink()

        worker = MissionWorkerSupervisor(
            self.state.workspaces.tasks,
            plugin_runtime_invocation_executor(self.state.plugin_runtime),
            worker_id="approval-paint-preflight-worker",
            payload_kind="plugin_runtime_invocation",
            retry_base_seconds=0,
            retry_max_seconds=0,
        )
        result = worker.run_once()
        self.assertEqual(result["claimed"], 1)
        failed = self.state.workspaces.tasks.get_mission_job(
            self.workspace.id, mission["id"]
        )
        self.assertEqual(failed["status"], "failed")
        self.assertIn("paint_image_not_found", failed["last_error"])
        self.assertNotIn(str(root), failed["last_error"])
        approval = self.state.workspaces.tasks.get_plugin_approval_request(
            self.workspace.id, approval_id
        )
        self.assertEqual(approval["status"], "failed")
        self.assertEqual(approval["error_type"], "ValueError")
        worker.run_once()
        self.assertEqual(
            self.state.workspaces.tasks.get_mission_job(
                self.workspace.id, mission["id"]
            )["attempts"],
            1,
        )

    def test_approved_paint_action_completes_through_api_queue_and_worker(self):
        import struct
        from unittest.mock import patch
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.plugin_runtime import PluginApprovalRequired, plugin_runtime_invocation_executor
        from sovereign_core.worker import MissionWorkerSupervisor

        plugin_id = "sovereign.paint"
        capability_id = "paint.open_workspace_image"
        self.state.plugins.install(self.workspace.id, plugin_id)
        self.state.plugins.set_permission(
            self.workspace.id, plugin_id, capability_id, True,
            note="Workspace owner granted Paint access",
        )
        self.state.plugins.set_enabled(self.workspace.id, plugin_id, True)

        root = workspace_root(self.db_path, self.workspace.id)
        paint_dir = root / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        source = paint_dir / "approval-worker.bmp"
        original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        source.write_bytes(original)

        requested = self.client.post(
            "/api/v1/workspaces/" + self.workspace.id + "/plugins/" + plugin_id
            + "/request-approval",
            headers=self.headers,
            json={"capability_id": capability_id, "payload": {"path": "paint/approval-worker.bmp"}},
        )
        self.assertEqual(requested.status_code, 202, requested.text)
        self.assertEqual(requested.json()["status"], "awaiting_approval")
        self.assertIn("No elevated action has been executed", requested.json()["note"])
        approval_id = requested.json()["approval_id"]

        listed = self.client.get(
            "/api/v1/approvals?workspace_id=" + self.workspace.id,
            headers=self.headers,
        )
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["approvals"][0]["approval_id"], approval_id)
        self.assertEqual(
            listed.json()["approvals"][0]["requested_details"]["path"],
            "paint/approval-worker.bmp",
        )

        decision = self.client.post(
            "/api/v1/workspaces/" + self.workspace.id
            + "/plugins/approvals/" + approval_id + "/decision",
            headers=self.headers,
            json={"approved": True, "note": "Approve this one image handoff."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        mission = decision.json()["mission"]
        self.assertEqual(mission["status"], "queued")
        self.assertFalse(decision.json()["execution_started"])

        class FakePaintProcess:
            pid = 4567

        worker = MissionWorkerSupervisor(
            self.state.workspaces.tasks,
            plugin_runtime_invocation_executor(self.state.plugin_runtime),
            worker_id="approval-paint-regression-worker",
            payload_kind="plugin_runtime_invocation",
            retry_base_seconds=0,
            retry_max_seconds=0,
        )
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"), patch(
            "subprocess.Popen", return_value=FakePaintProcess()
        ):
            result = worker.run_once()

        self.assertEqual(result["claimed"], 1)
        completed = self.state.workspaces.tasks.get_mission_job(
            self.workspace.id, mission["id"]
        )
        self.assertEqual(completed["status"], "completed", completed.get("last_error"))
        self.assertEqual(completed["result"]["approval_id"], approval_id)
        self.assertEqual(completed["result"]["result"]["status"], "launch_pending")
        self.assertEqual(completed["result"]["result"]["original_preserved"], True)
        self.assertEqual(
            self.state.workspaces.tasks.get_plugin_approval_request(
                self.workspace.id, approval_id
            )["status"],
            "consumed",
        )
        self.assertEqual(source.read_bytes(), original)
        editable = root / completed["result"]["result"]["editable_copy_path"]
        self.assertTrue(editable.is_file())
        self.assertEqual(editable.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
