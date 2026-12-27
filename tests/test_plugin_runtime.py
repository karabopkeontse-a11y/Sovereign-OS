"""Security tests for the trusted plugin runtime adapter boundary."""
import tempfile
import unittest
from pathlib import Path

from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import (
    PluginAdapter, PluginAdapterUnavailable, PluginApprovalRequired,
    PluginExecutionDenied, PluginRuntime, _safe_execution_failure_detail,
)
from sovereign_core.workspaces import WorkspaceService


class EchoAdapter(PluginAdapter):
    execution_targets = frozenset({"local"})

    def __init__(self):
        self.calls = []

    def execute(self, context, payload):
        self.calls.append((context, dict(payload)))
        return {"workspace_id": context.workspace_id, "received": dict(payload)}


class PluginRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "runtime.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.workspace_a = next(w for w in self.workspaces.list_workspaces()
                                if w.name == "Nikolai Creative Studio")
        self.workspace_b = next(w for w in self.workspaces.list_workspaces()
                                if w.name == "SmartFlow BW")
        self.lifecycle.register(
            plugin_id="runtime.demo", name="Runtime Demo", version="1.0.0",
            source_type="builtin",
            capabilities=[
                {"capability_id": "demo.read", "execution_target": "local",
                 "risk_level": "low", "contract": {"input": "object"}},
                {"capability_id": "demo.publish", "execution_target": "local",
                 "risk_level": "high", "contract": {"input": "object"}},
            ],
        )
        for workspace in (self.workspace_a, self.workspace_b):
            self.lifecycle.install(workspace.id, "runtime.demo")
        self.lifecycle.set_permission(
            self.workspace_a.id, "runtime.demo", "demo.read", True
        )
        self.lifecycle.set_enabled(self.workspace_a.id, "runtime.demo", True)

    def tearDown(self):
        self.temp.cleanup()

    def test_paint_failure_diagnostics_are_actionable_and_do_not_leak_exception_text(self):
        failure = ValueError("internal path C:/Users/private/customer/photo.bmp failed integrity check")
        detail = _safe_execution_failure_detail(
            "sovereign.paint", "paint.open_workspace_image", failure
        )
        self.assertEqual(detail["diagnostic_code"], "paint_image_invalid")
        self.assertIn("PNG or JPEG", detail["user_message"])
        self.assertNotIn("C:/Users/private", detail["user_message"])
        self.assertNotIn("customer/photo.bmp", detail["user_message"])

        unknown = _safe_execution_failure_detail("third.party", "custom.run", failure)
        self.assertEqual(unknown, {})

    def test_durable_executor_fails_closed_on_value_error_without_leaking_details(self):
        from types import SimpleNamespace
        from sovereign_core.plugin_runtime import plugin_runtime_invocation_executor
        from sovereign_core.worker import MissionExecutionError

        class InvalidPaintAdapter(EchoAdapter):
            def execute(self, context, payload):
                raise ValueError("private path C:/Users/customer/image.png was rejected")

        runtime = PluginRuntime(self.lifecycle)
        runtime.register_builtin("runtime.demo", "demo.read", InvalidPaintAdapter())
        executor = plugin_runtime_invocation_executor(runtime)
        job = {
            "payload": {
                "kind": "plugin_runtime_invocation",
                "plugin_id": "runtime.demo",
                "capability_id": "demo.read",
                "payload": {"query": "safe"},
            }
        }
        context = SimpleNamespace(
            workspace_id=self.workspace_a.id,
            mission_id="mission-test",
            check_cancelled=lambda: None,
        )
        with self.assertRaises(MissionExecutionError) as raised:
            executor(job, context)
        self.assertFalse(raised.exception.retryable)
        self.assertIn("outcome is uncertain", str(raised.exception))
        self.assertNotIn("C:/Users/customer", str(raised.exception))
        self.assertNotIn("image.png", str(raised.exception))

    def test_paint_preflight_value_error_is_reported_as_safe_failure(self):
        self.lifecycle.register(
            plugin_id="sovereign.paint", name="Sovereign Paint", version="1.0.0",
            source_type="builtin",
            capabilities=[{
                "capability_id": "paint.open_workspace_image",
                "execution_target": "local",
                "risk_level": "low",
                "contract": {"input": "object"},
            }],
        )
        self.lifecycle.install(self.workspace_a.id, "sovereign.paint")
        self.lifecycle.set_permission(
            self.workspace_a.id, "sovereign.paint", "paint.open_workspace_image", True
        )
        self.lifecycle.set_enabled(self.workspace_a.id, "sovereign.paint", True)

        class InvalidPaintAdapter(EchoAdapter):
            def execute(self, context, payload):
                raise ValueError("workspace image failed validation")

        runtime = PluginRuntime(self.lifecycle)
        runtime.register_builtin(
            "sovereign.paint", "paint.open_workspace_image", InvalidPaintAdapter()
        )
        with self.assertRaisesRegex(ValueError, "failed validation"):
            runtime.invoke(
                self.workspace_a.id, "sovereign.paint",
                "paint.open_workspace_image", {"path": "missing.png"},
            )
        events = self.lifecycle.audit(self.workspace_a.id, "sovereign.paint")
        self.assertEqual(events[0]["event_type"], "execution_failed")
        self.assertEqual(events[0]["details"]["error_type"], "ValueError")

    def test_adapter_availability_only_reports_registered_trusted_code(self):
        runtime = PluginRuntime(self.lifecycle)
        self.assertFalse(runtime.has_adapter("runtime.demo", "demo.read"))
        runtime.register_builtin("runtime.demo", "demo.read", EchoAdapter())
        self.assertTrue(runtime.has_adapter("runtime.demo", "demo.read"))
        self.assertFalse(runtime.has_adapter("runtime.demo", "demo.publish"))

    def test_dispatch_uses_only_registered_trusted_adapter_and_scoped_context(self):
        runtime = PluginRuntime(self.lifecycle)
        adapter = EchoAdapter()
        runtime.register_builtin("runtime.demo", "demo.read", adapter)
        result = runtime.invoke(
            self.workspace_a.id, "runtime.demo", "demo.read", {"query": "hello"}
        )
        self.assertEqual(result["workspace_id"], self.workspace_a.id)
        context, payload = adapter.calls[0]
        self.assertEqual(context.workspace_id, self.workspace_a.id)
        self.assertNotIn("config", context.__dict__)
        self.assertEqual(payload, {"query": "hello"})
        self.assertEqual(
            [event["event_type"] for event in self.lifecycle.audit(
                self.workspace_a.id, "runtime.demo"
            )[:2]],
            ["execution_completed", "execution_started"],
        )
        workspace_b_events = self.lifecycle.audit(self.workspace_b.id, "runtime.demo")
        self.assertFalse(any(
            event["event_type"].startswith("execution_") for event in workspace_b_events
        ))

    def test_side_effect_free_adapter_preflight_runs_before_dispatch(self):
        class PreflightAdapter(EchoAdapter):
            def __init__(self):
                super().__init__()
                self.validation_calls = 0

            def validate(self, context, payload):
                self.validation_calls += 1
                self.asserted_payload = dict(payload)

        runtime = PluginRuntime(self.lifecycle)
        adapter = PreflightAdapter()
        runtime.register_builtin("runtime.demo", "demo.read", adapter)
        runtime.invoke(
            self.workspace_a.id, "runtime.demo", "demo.read", {"query": "safe"}
        )
        self.assertEqual(adapter.validation_calls, 2)
        self.assertEqual(len(adapter.calls), 1)

    def test_preflight_validation_failure_is_not_misreported_as_uncertain_dispatch(self):
        class InvalidPreflightAdapter(EchoAdapter):
            def validate(self, context, payload):
                raise ValueError("Unsafe workspace-relative path.")

        runtime = PluginRuntime(self.lifecycle)
        adapter = InvalidPreflightAdapter()
        runtime.register_builtin("runtime.demo", "demo.read", adapter)
        with self.assertRaisesRegex(ValueError, "Unsafe workspace-relative path"):
            runtime.invoke(
                self.workspace_a.id, "runtime.demo", "demo.read",
                {"path": "../outside.md"},
            )
        self.assertEqual(adapter.calls, [])
        events = self.lifecycle.audit(self.workspace_a.id, "runtime.demo")
        self.assertFalse(any(
            event["event_type"] in {"execution_started", "execution_failed"}
            for event in events
        ))

    def test_late_cancellation_does_not_relabel_a_committed_adapter_side_effect(self):
        cancellation = {"requested": False}

        class SideEffectAdapter(EchoAdapter):
            def execute(self, context, payload):
                self.calls.append((context, dict(payload)))
                # Simulate an external action completing just as cancellation
                # is requested (for example, Windows accepts an editor launch).
                cancellation["requested"] = True
                return {"side_effect_committed": True}

        def check_cancelled():
            if cancellation["requested"]:
                raise RuntimeError("mission cancellation requested")

        runtime = PluginRuntime(self.lifecycle)
        adapter = SideEffectAdapter()
        runtime.register_builtin("runtime.demo", "demo.read", adapter)
        result = runtime.invoke(
            self.workspace_a.id, "runtime.demo", "demo.read", {"action": "open"},
            cancellation_check=check_cancelled,
        )
        self.assertTrue(result["side_effect_committed"])
        events = self.lifecycle.audit(self.workspace_a.id, "runtime.demo")
        self.assertEqual(events[0]["event_type"], "execution_completed")
        self.assertFalse(any(event["event_type"] == "execution_failed" for event in events))

    def test_missing_adapter_fails_closed_and_is_audited(self):
        runtime = PluginRuntime(self.lifecycle)
        with self.assertRaises(PluginAdapterUnavailable):
            runtime.invoke(
                self.workspace_a.id, "runtime.demo", "demo.read", {"query": "x"}
            )
        self.assertEqual(
            self.lifecycle.audit(self.workspace_a.id, "runtime.demo")[0]["event_type"],
            "execution_blocked",
        )

    def test_workspace_without_grant_cannot_dispatch(self):
        runtime = PluginRuntime(self.lifecycle)
        adapter = EchoAdapter()
        runtime.register_builtin("runtime.demo", "demo.read", adapter)
        with self.assertRaises(PermissionError):
            runtime.invoke(
                self.workspace_b.id, "runtime.demo", "demo.read", {"query": "x"}
            )
        self.assertEqual(adapter.calls, [])

    def test_elevated_risk_requires_trusted_approval(self):
        self.lifecycle.set_permission(
            self.workspace_a.id, "runtime.demo", "demo.publish", True
        )
        self.lifecycle.set_enabled(self.workspace_a.id, "runtime.demo", True)
        runtime = PluginRuntime(self.lifecycle)
        adapter = EchoAdapter()
        runtime.register_builtin("runtime.demo", "demo.publish", adapter)
        with self.assertRaises(PluginApprovalRequired):
            runtime.invoke(
                self.workspace_a.id, "runtime.demo", "demo.publish", {"item": "draft"}
            )
        self.assertEqual(adapter.calls, [])

    def test_revocation_during_approval_is_rechecked_before_dispatch(self):
        self.lifecycle.set_permission(
            self.workspace_a.id, "runtime.demo", "demo.publish", True
        )
        self.lifecycle.set_enabled(self.workspace_a.id, "runtime.demo", True)
        adapter = EchoAdapter()

        def approve_then_revoke(context, payload):
            self.lifecycle.set_permission(
                context.workspace_id, context.plugin_id, context.capability_id, False
            )
            return True

        runtime = PluginRuntime(self.lifecycle, approval_checker=approve_then_revoke)
        runtime.register_builtin("runtime.demo", "demo.publish", adapter)
        with self.assertRaises(PermissionError):
            runtime.invoke(
                self.workspace_a.id, "runtime.demo", "demo.publish", {"item": "draft"}
            )
        self.assertEqual(adapter.calls, [])

    def test_approved_elevated_call_is_dispatched(self):
        self.lifecycle.set_permission(
            self.workspace_a.id, "runtime.demo", "demo.publish", True
        )
        self.lifecycle.set_enabled(self.workspace_a.id, "runtime.demo", True)
        adapter = EchoAdapter()
        runtime = PluginRuntime(self.lifecycle, approval_checker=lambda _ctx, _payload: True)
        runtime.register_builtin("runtime.demo", "demo.publish", adapter)
        result = runtime.invoke(
            self.workspace_a.id, "runtime.demo", "demo.publish", {"item": "draft"}
        )
        self.assertEqual(result["received"], {"item": "draft"})
        self.assertEqual(len(adapter.calls), 1)

    def test_payload_and_adapter_output_cannot_carry_secret_fields(self):
        runtime = PluginRuntime(self.lifecycle)
        adapter = EchoAdapter()
        runtime.register_builtin("runtime.demo", "demo.read", adapter)
        with self.assertRaisesRegex(ValueError, "secret references"):
            runtime.invoke(
                self.workspace_a.id, "runtime.demo", "demo.read",
                {"nested": {"access_token": "do-not-accept"}},
            )
        self.assertEqual(adapter.calls, [])

        class SecretAdapter(EchoAdapter):
            def execute(self, context, payload):
                return {"access_token": "must-not-return"}

        runtime2 = PluginRuntime(self.lifecycle)
        runtime2.register_builtin("runtime.demo", "demo.read", SecretAdapter())
        # The adapter has already returned, so a rejected secret-bearing
        # receipt must not turn a possibly committed action into a replayable
        # failure. The secret itself is discarded and only a safe warning escapes.
        result = runtime2.invoke(
            self.workspace_a.id, "runtime.demo", "demo.read", {"query": "ok"}
        )
        self.assertEqual(result["runtime_status"], "completed_with_warnings")
        self.assertTrue(result["action_dispatched"])
        self.assertIn("adapter_output_rejected", result["warnings"])
        self.assertNotIn("access_token", str(result))

    def test_runtime_audit_never_records_payload_or_exception_message(self):
        class FailingAdapter(EchoAdapter):
            def execute(self, context, payload):
                raise RuntimeError("private payload should not appear in audit")

        runtime = PluginRuntime(self.lifecycle)
        runtime.register_builtin("runtime.demo", "demo.read", FailingAdapter())
        from sovereign_core.plugin_runtime import PluginExecutionOutcomeUncertain
        with self.assertRaises(PluginExecutionOutcomeUncertain):
            runtime.invoke(
                self.workspace_a.id, "runtime.demo", "demo.read",
                {"query": "private-data"},
            )
        events = self.lifecycle.audit(self.workspace_a.id, "runtime.demo")
        self.assertEqual(events[0]["event_type"], "execution_failed")
        audit_text = str(events)
        self.assertNotIn("private-data", audit_text)
        self.assertNotIn("private payload", audit_text)
        self.assertEqual(events[0]["details"]["error_type"], "PluginExecutionOutcomeUncertain")

    def test_duplicate_adapter_registration_and_target_mismatch_are_denied(self):
        runtime = PluginRuntime(self.lifecycle)
        adapter = EchoAdapter()
        runtime.register_builtin("runtime.demo", "demo.read", adapter)
        with self.assertRaisesRegex(ValueError, "already registered"):
            runtime.register_builtin("runtime.demo", "demo.read", EchoAdapter())

        class CloudOnly(EchoAdapter):
            execution_targets = frozenset({"cloud"})

        runtime2 = PluginRuntime(self.lifecycle)
        cloud = CloudOnly()
        runtime2.register_builtin("runtime.demo", "demo.read", cloud)
        with self.assertRaises(PluginExecutionDenied):
            runtime2.invoke(
                self.workspace_a.id, "runtime.demo", "demo.read", {"query": "x"}
            )
        self.assertEqual(cloud.calls, [])


if __name__ == "__main__":
    unittest.main()
