"""Durable mission-queue integration for approved plugin invocations."""
import tempfile
import time
import unittest
from pathlib import Path

from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import (
    PluginAdapter, PluginApprovalRequired, PluginRuntime,
    plugin_runtime_invocation_executor,
)
from sovereign_core.store import TaskStore
from sovereign_core.worker import MissionExecutionError, MissionWorkerSupervisor
from sovereign_core.workspaces import WorkspaceService


class RecordingPluginAdapter(PluginAdapter):
    execution_targets = frozenset({"local"})

    def __init__(self):
        self.calls = []

    def execute(self, context, payload):
        self.calls.append((context, dict(payload)))
        return {"accepted": True, "workspace_id": context.workspace_id}


class DurablePluginJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "plugin-jobs.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.store = TaskStore(self.db_path)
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
            plugin_id="jobs.demo", name="Jobs Demo", version="2.0.0",
            source_type="builtin",
            capabilities=[{
                "capability_id": "demo.publish",
                "execution_target": "local",
                "risk_level": "high",
                "contract": {"input": "object"},
            }],
        )
        self.lifecycle.install(self.workspace.id, "jobs.demo")
        self.lifecycle.set_permission(
            self.workspace.id, "jobs.demo", "demo.publish", True
        )
        self.lifecycle.set_enabled(self.workspace.id, "jobs.demo", True)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.store)
        self.adapter = RecordingPluginAdapter()
        self.runtime.register_builtin("jobs.demo", "demo.publish", self.adapter)
        self.action = {"title": "Approved release", "destination": "private-preview"}

    def tearDown(self):
        self.temp.cleanup()

    def create_approved_job(self, workspace_id=None, max_attempts=1):
        workspace_id = workspace_id or self.workspace.id
        with self.assertRaises(PluginApprovalRequired) as caught:
            self.runtime.invoke(
                workspace_id, "jobs.demo", "demo.publish", self.action
            )
        approval_id = caught.exception.approval_id
        self.store.decide_plugin_approval_request(
            workspace_id, approval_id, "approved",
            decided_by="test_owner", note="Exact payload reviewed.",
        )
        request = self.store.get_plugin_approval_request(workspace_id, approval_id)
        mission = self.store.create_mission_job(
            workspace_id,
            "jobs.demo: demo.publish",
            {
                "kind": "plugin_runtime_invocation",
                "plugin_id": "jobs.demo",
                "capability_id": "demo.publish",
                "approval_id": approval_id,
                "payload": self.action,
            },
            idempotency_key="plugin-approval:" + approval_id,
            max_attempts=max_attempts,
        )
        return approval_id, request, mission

    def worker(self, payload_kind="plugin_runtime_invocation"):
        return MissionWorkerSupervisor(
            self.store,
            plugin_runtime_invocation_executor(self.runtime),
            worker_id="plugin-job-test-worker",
            payload_kind=payload_kind,
            retry_base_seconds=0,
            retry_max_seconds=0,
        )

    def test_approved_plugin_action_executes_once_through_durable_queue(self):
        approval_id, request, mission = self.create_approved_job()
        self.assertEqual(request["status"], "approved")
        self.assertEqual(mission["status"], "queued")
        self.assertEqual(self.adapter.calls, [])

        result = self.worker().run_once()
        self.assertEqual(result["claimed"], 1)
        completed = self.store.get_mission_job(self.workspace.id, mission["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"]["approval_id"], approval_id)
        self.assertEqual(len(self.adapter.calls), 1)
        self.assertEqual(self.adapter.calls[0][0].workspace_id, self.workspace.id)
        self.assertEqual(
            self.store.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "consumed",
        )

        self.worker().run_once()
        self.assertEqual(len(self.adapter.calls), 1)

    def test_unclassified_value_error_during_adapter_dispatch_is_uncertain_and_sanitized(self):
        approval_id, _, mission = self.create_approved_job()

        class InvalidAdapter(RecordingPluginAdapter):
            def execute(inner_self, context, payload):
                raise ValueError("private workspace path C:/Users/customer/asset.png rejected")

        self.runtime._adapters[("jobs.demo", "demo.publish")] = InvalidAdapter()
        result = self.worker().run_once()
        self.assertEqual(result["claimed"], 1)
        failed = self.store.get_mission_job(self.workspace.id, mission["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["attempts"], 1)
        self.assertIn("outcome is uncertain", failed["last_error"])
        self.assertNotIn("C:/Users/customer", failed["last_error"])
        self.assertNotIn("asset.png", failed["last_error"])
        self.assertEqual(
            self.store.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "executing",
        )

    def test_adapter_exception_after_side_effect_is_marked_uncertain_and_never_replayed(self):
        approval_id, _, mission = self.create_approved_job(max_attempts=3)

        class SideEffectThenRaiseAdapter(RecordingPluginAdapter):
            def execute(inner_self, context, payload):
                inner_self.calls.append((context, dict(payload)))
                raise RuntimeError("remote endpoint timed out after accepting request")

        adapter = SideEffectThenRaiseAdapter()
        self.runtime._adapters[("jobs.demo", "demo.publish")] = adapter
        self.worker().run_once()

        failed = self.store.get_mission_job(self.workspace.id, mission["id"])
        approval = self.store.get_plugin_approval_request(self.workspace.id, approval_id)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["attempts"], 1)
        self.assertIn("outcome is uncertain", failed["last_error"])
        self.assertIn("automatic replay is suppressed", failed["last_error"])
        self.assertEqual(approval["status"], "executing")
        self.assertEqual(len(adapter.calls), 1)

        self.worker().run_once()
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(
            self.store.get_mission_job(self.workspace.id, mission["id"])["status"],
            "failed",
        )

    def test_permission_revocation_before_worker_dispatch_fails_closed(self):
        approval_id, _, mission = self.create_approved_job()
        self.lifecycle.set_permission(
            self.workspace.id, "jobs.demo", "demo.publish", False
        )

        self.worker().run_once()
        failed = self.store.get_mission_job(self.workspace.id, mission["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(self.adapter.calls, [])
        self.assertEqual(
            self.store.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "failed",
        )


    def test_post_dispatch_approval_finalization_failure_does_not_fail_or_replay_action(self):
        approval_id, _, mission = self.create_approved_job()
        original_finish = self.store.finish_plugin_approval_request

        def fail_consumption(workspace_id, request_id, status, **kwargs):
            if status == "consumed":
                raise RuntimeError("simulated approval-store outage")
            return original_finish(workspace_id, request_id, status, **kwargs)

        self.store.finish_plugin_approval_request = fail_consumption
        self.worker().run_once()

        completed = self.store.get_mission_job(self.workspace.id, mission["id"])
        approval = self.store.get_plugin_approval_request(self.workspace.id, approval_id)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"]["result"]["runtime_status"], "completed_with_warnings")
        self.assertIn("approval_finalization_pending", completed["result"]["result"]["warnings"])
        self.assertEqual(approval["status"], "executing")
        self.assertEqual(len(self.adapter.calls), 1)

        # An executing one-time approval cannot be claimed a second time.
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, "jobs.demo", "demo.publish", self.action,
                approval_request_id=approval_id,
            )
        self.assertEqual(len(self.adapter.calls), 1)

    def test_completion_store_outage_after_dispatch_suppresses_automatic_replay(self):
        approval_id, _, mission = self.create_approved_job(max_attempts=3)
        original_set_status = self.store.set_mission_job_status

        def fail_all_status_writes(workspace_id, mission_id, status, **kwargs):
            raise RuntimeError("simulated mission-store outage")

        self.store.set_mission_job_status = fail_all_status_writes
        self.worker().run_once()
        self.assertEqual(len(self.adapter.calls), 1)

        # Simulate process death after the adapter returned and the completion
        # write failed. Once the lease expires, the next claim must quarantine
        # the uncertain action instead of invoking it again.
        with self.store._connection() as db:
            db.execute(
                "UPDATE mission_jobs SET lease_expires_at=? WHERE id=? AND workspace_id=?",
                ("2000-01-01T00:00:00+00:00", mission["id"], self.workspace.id),
            )
        self.store.set_mission_job_status = original_set_status
        # A general-purpose worker must apply the same protection; it may
        # otherwise claim plugin jobs when payload_kind is unrestricted.
        self.worker(payload_kind=None).run_once()

        quarantined = self.store.get_mission_job(self.workspace.id, mission["id"])
        self.assertEqual(quarantined["status"], "failed")
        self.assertIn("outcome is uncertain", quarantined["last_error"])
        self.assertIn("automatic replay suppressed", quarantined["last_error"])
        self.assertEqual(quarantined["attempts"], 1)
        self.assertEqual(len(self.adapter.calls), 1)
        self.assertEqual(
            self.store.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "consumed",
        )

    def test_invalid_adapter_receipt_after_dispatch_is_recorded_as_committed_warning(self):
        approval_id, _, mission = self.create_approved_job()

        class InvalidReceiptAdapter(RecordingPluginAdapter):
            def execute(inner_self, context, payload):
                inner_self.calls.append((context, dict(payload)))
                return {"unserializable": object()}

        adapter = InvalidReceiptAdapter()
        self.runtime._adapters[("jobs.demo", "demo.publish")] = adapter
        self.worker().run_once()

        completed = self.store.get_mission_job(self.workspace.id, mission["id"])
        approval = self.store.get_plugin_approval_request(self.workspace.id, approval_id)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"]["result"]["runtime_status"], "completed_with_warnings")
        self.assertIn("adapter_output_rejected", completed["result"]["result"]["warnings"])
        self.assertEqual(approval["status"], "consumed")
        self.assertEqual(len(adapter.calls), 1)

    def test_adapter_can_observe_cancellation_cooperatively(self):
        approval_id, _, _ = self.create_approved_job()
        calls = {"count": 0}

        def cancel_after_adapter_starts():
            calls["count"] += 1
            if calls["count"] >= 2:
                from sovereign_core.worker import MissionExecutionError
                raise MissionExecutionError("Cancellation requested", retryable=False)

        class CooperativeAdapter(RecordingPluginAdapter):
            def execute(inner_self, context, payload):
                inner_self.calls.append((context, dict(payload)))
                context.check_cancelled()
                return {"accepted": True}

        adapter = CooperativeAdapter()
        self.runtime._adapters[("jobs.demo", "demo.publish")] = adapter
        from sovereign_core.plugin_runtime import PluginExecutionOutcomeUncertain
        with self.assertRaises(PluginExecutionOutcomeUncertain):
            self.runtime.invoke(
                self.workspace.id, "jobs.demo", "demo.publish", self.action,
                approval_request_id=approval_id,
                cancellation_check=cancel_after_adapter_starts,
            )
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(
            self.store.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "executing",
        )

    def test_cooperative_deadline_fails_one_time_job_without_retry(self):
        approval_id, _, mission = self.create_approved_job()
        self.runtime = PluginRuntime(
            self.lifecycle, approval_store=self.store,
            execution_timeout_seconds=1,
        )

        class SlowCooperativeAdapter(RecordingPluginAdapter):
            def execute(inner_self, context, payload):
                inner_self.calls.append((context, dict(payload)))
                time.sleep(1.05)
                context.check_cancelled()
                return {"accepted": True}

        adapter = SlowCooperativeAdapter()
        self.runtime.register_builtin("jobs.demo", "demo.publish", adapter)
        self.worker().run_once()

        failed = self.store.get_mission_job(self.workspace.id, mission["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["attempts"], 1)
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(
            self.store.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "executing",
        )
        self.assertIn("outcome is uncertain", failed["last_error"])

    def test_runtime_rejects_unbounded_execution_timeout_configuration(self):
        with self.assertRaises(ValueError):
            PluginRuntime(self.lifecycle, execution_timeout_seconds=0.1)
        with self.assertRaises(ValueError):
            PluginRuntime(self.lifecycle, execution_timeout_seconds=3601)

    def test_approval_from_another_workspace_cannot_be_consumed(self):
        approval_id, _, mission = self.create_approved_job()
        self.store.set_mission_job_status(
            self.workspace.id, mission["id"], "cancelled",
            detail="Test setup: prevent original queue item from running.",
        )
        forged = self.store.create_mission_job(
            self.other_workspace.id,
            "Forged plugin action",
            {
                "kind": "plugin_runtime_invocation",
                "plugin_id": "jobs.demo",
                "capability_id": "demo.publish",
                "approval_id": approval_id,
                "payload": self.action,
            },
            idempotency_key="cross-workspace:" + approval_id,
            max_attempts=1,
        )
        self.worker().run_once()
        self.assertEqual(
            self.store.get_mission_job(self.other_workspace.id, forged["id"])["status"],
            "failed",
        )
        self.assertEqual(self.adapter.calls, [])
        self.assertEqual(
            self.store.get_plugin_approval_request(self.workspace.id, approval_id)["status"],
            "approved",
        )


if __name__ == "__main__":
    unittest.main()
