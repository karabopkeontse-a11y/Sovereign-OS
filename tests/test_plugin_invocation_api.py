"""API and worker integration tests for low-risk workspace plugin missions."""
import tempfile
import time
from datetime import datetime, timezone
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from sovereign_core.api import create_app
from sovereign_core.plugin_runtime import PluginAdapter, plugin_runtime_invocation_executor
from sovereign_core.worker import MissionWorkerSupervisor


class EchoWorkspaceAdapter(PluginAdapter):
    execution_targets = frozenset({"local"})

    def execute(self, context, payload):
        return {"workspace_id": context.workspace_id, "payload": dict(payload)}


class WorkspacePluginInvocationAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "plugin-invoke.sqlite3"
        self.app = create_app(self.db_path, token="plugin-test-secret")
        self.headers = {"Authorization": "Bearer plugin-test-secret"}

    def tearDown(self):
        self.temp.cleanup()

    def configure_plugin(self, client, *, plugin_id="test.workspace", risk="low"):
        state = self.app.state.sovereign
        workspace = next(
            item for item in state.workspaces.list_workspaces()
            if item.name == "Nikolai Creative Studio"
        )
        state.plugins.register(
            plugin_id=plugin_id, name="Workspace Test Plugin", version="1.0.0",
            source_type="builtin", capabilities=[{
                "capability_id": "workspace.echo", "execution_target": "local",
                "risk_level": risk, "contract": {"input": "object"},
            }],
        )
        state.plugins.install(workspace.id, plugin_id)
        state.plugins.set_permission(workspace.id, plugin_id, "workspace.echo", True)
        state.plugins.set_enabled(workspace.id, plugin_id, True)
        state.plugin_runtime.register_builtin(plugin_id, "workspace.echo", EchoWorkspaceAdapter())
        return state, workspace

    def test_low_risk_invocation_is_durable_idempotent_and_workspace_scoped(self):
        with TestClient(self.app) as client:
            state, workspace = self.configure_plugin(client)
            path = f"/api/v1/workspaces/{workspace.id}/plugins/test.workspace/invoke"
            headers = {**self.headers, "Idempotency-Key": "same-user-action-001"}
            payload = {"capability_id": "workspace.echo", "payload": {"note": "hello"}}
            first = client.post(path, headers=headers, json=payload)
            self.assertEqual(first.status_code, 202, first.text)
            mission = first.json()["mission"]
            self.assertEqual(mission["status"], "queued")
            self.assertEqual(mission["payload"]["kind"], "plugin_runtime_invocation")
            self.assertIsNone(mission["payload"]["approval_id"])
            self.assertFalse(first.json()["worker_enabled"])

            replay = client.post(path, headers=headers, json=payload)
            self.assertEqual(replay.status_code, 202, replay.text)
            self.assertEqual(replay.json()["mission"]["id"], mission["id"])

            conflicting_replay = client.post(
                path, headers=headers,
                json={"capability_id": "workspace.echo", "payload": {"note": "different action"}},
            )
            self.assertEqual(conflicting_replay.status_code, 409)

            other = next(
                item for item in state.workspaces.list_workspaces()
                if item.name == "SmartFlow BW"
            )
            foreign = client.post(
                f"/api/v1/workspaces/{other.id}/plugins/test.workspace/invoke",
                headers={**self.headers, "Idempotency-Key": "foreign"}, json=payload,
            )
            self.assertEqual(foreign.status_code, 404)

    def test_elevated_risk_and_secret_payloads_are_rejected_before_queueing(self):
        with TestClient(self.app) as client:
            state, workspace = self.configure_plugin(client, plugin_id="test.elevated", risk="high")
            path = f"/api/v1/workspaces/{workspace.id}/plugins/test.elevated/invoke"
            denied = client.post(
                path, headers=self.headers,
                json={"capability_id": "workspace.echo", "payload": {"note": "no direct dispatch"}},
            )
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(state.workspaces.tasks.list_mission_jobs(workspace.id), [])

            low_state, low_workspace = self.configure_plugin(client, plugin_id="test.secret")
            secret_path = f"/api/v1/workspaces/{low_workspace.id}/plugins/test.secret/invoke"
            secret = client.post(
                secret_path, headers=self.headers,
                json={"capability_id": "workspace.echo", "payload": {"api_key": "must-not-persist"}},
            )
            self.assertEqual(secret.status_code, 422)
            self.assertEqual(low_state.workspaces.tasks.list_mission_jobs(low_workspace.id), [])

    def test_low_risk_plugin_schedule_is_workspace_scoped_idempotent_and_single_attempt(self):
        with TestClient(self.app) as client:
            state, workspace = self.configure_plugin(client, plugin_id="test.scheduled")
            path = f"/api/v1/workspaces/{workspace.id}/plugins/test.scheduled/schedule"
            headers = {**self.headers, "Idempotency-Key": "scheduled-action-001"}
            payload = {
                "capability_id": "workspace.echo",
                "payload": {"note": "run later"},
                "run_at": "2030-01-15T10:30:00+02:00",
                "timezone_name": "Africa/Gaborone",
            }
            first = client.post(path, headers=headers, json=payload)
            self.assertEqual(first.status_code, 201, first.text)
            schedule = first.json()["schedule"]
            self.assertEqual(schedule["status"], "scheduled")
            self.assertEqual(schedule["timezone_name"], "Africa/Gaborone")
            stored = state.workspaces.tasks.get_mission_schedule(workspace.id, schedule["id"])
            self.assertEqual(stored["max_attempts"], 1)
            import json
            self.assertEqual(json.loads(stored["payload_json"]), {
                "kind": "plugin_runtime_invocation",
                "plugin_id": "test.scheduled",
                "capability_id": "workspace.echo",
                "approval_id": None,
                "payload": {"note": "run later"},
            })

            replay = client.post(path, headers=headers, json=payload)
            self.assertEqual(replay.status_code, 201, replay.text)
            self.assertEqual(replay.json()["schedule"]["id"], schedule["id"])
            conflict = client.post(
                path, headers=headers,
                json={**payload, "payload": {"note": "different action"}},
            )
            self.assertEqual(conflict.status_code, 409)

            other = next(
                item for item in state.workspaces.list_workspaces()
                if item.name == "SmartFlow BW"
            )
            foreign = client.get(
                f"/api/v1/workspaces/{other.id}/mission-schedules/{schedule['id']}",
                headers=self.headers,
            )
            self.assertEqual(foreign.status_code, 404)

    def test_scheduled_plugin_rechecks_revoked_workspace_grant_at_dispatch(self):
        with TestClient(self.app) as client:
            state, workspace = self.configure_plugin(client, plugin_id="test.scheduled-revoked")
            path = f"/api/v1/workspaces/{workspace.id}/plugins/test.scheduled-revoked/schedule"
            response = client.post(
                path, headers=self.headers,
                json={
                    "capability_id": "workspace.echo",
                    "payload": {"note": "must not execute after revocation"},
                    "run_at": "2030-01-15T10:30:00+02:00",
                    "timezone_name": "Africa/Gaborone",
                },
            )
            self.assertEqual(response.status_code, 201, response.text)
            schedule_id = response.json()["schedule"]["id"]

            promoted = state.workspaces.tasks.promote_due_mission_schedules(
                workspace.id, now="2031-01-16T00:00:00+00:00"
            )
            self.assertEqual(len(promoted), 1)
            mission_id = promoted[0]["id"]
            # Promotion used a simulated future clock; make the queued job due
            # against the worker's real clock before testing its dispatch policy.
            with state.workspaces.tasks._connection() as db:
                db.execute(
                    "UPDATE mission_jobs SET scheduled_at=? WHERE id=?",
                    (datetime.now(timezone.utc).isoformat(), mission_id),
                )

            # Permissions can be revoked after scheduling but before dispatch.
            state.plugins.set_permission(
                workspace.id, "test.scheduled-revoked", "workspace.echo", False
            )
            worker = MissionWorkerSupervisor(
                state.workspaces.tasks,
                plugin_runtime_invocation_executor(state.plugin_runtime),
                worker_id="worker-scheduled-revoked",
                payload_kind="plugin_runtime_invocation",
                retry_base_seconds=0,
                retry_max_seconds=0,
            )
            worker.run_once()

            saved = state.workspaces.tasks.get_mission_job(workspace.id, mission_id)
            self.assertEqual(saved["status"], "failed")
            self.assertEqual(saved["attempts"], 1)
            self.assertIn("PermissionError", saved["last_error"])
            self.assertEqual(saved["result"], {})
            self.assertEqual(
                state.workspaces.tasks.get_mission_schedule(workspace.id, schedule_id)["status"],
                "promoted",
            )

    def test_elevated_risk_and_secret_plugin_schedules_are_rejected(self):
        with TestClient(self.app) as client:
            state, workspace = self.configure_plugin(
                client, plugin_id="test.scheduled-elevated", risk="high"
            )
            path = f"/api/v1/workspaces/{workspace.id}/plugins/test.scheduled-elevated/schedule"
            base = {
                "capability_id": "workspace.echo",
                "payload": {"note": "not permitted"},
                "run_at": "2030-01-15T10:30:00+02:00",
                "timezone_name": "Africa/Gaborone",
            }
            denied = client.post(path, headers=self.headers, json=base)
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(state.workspaces.tasks.list_mission_schedules(workspace.id), [])

            low_state, low_workspace = self.configure_plugin(
                client, plugin_id="test.scheduled-secret"
            )
            secret_path = f"/api/v1/workspaces/{low_workspace.id}/plugins/test.scheduled-secret/schedule"
            secret = client.post(
                secret_path, headers=self.headers,
                json={**base, "payload": {"access_token": "never persist"}},
            )
            self.assertEqual(secret.status_code, 422)
            self.assertEqual(low_state.workspaces.tasks.list_mission_schedules(low_workspace.id), [])

    def test_plugin_schedule_rejects_past_and_timezone_naive_times(self):
        with TestClient(self.app) as client:
            state, workspace = self.configure_plugin(client, plugin_id="test.schedule-time")
            path = f"/api/v1/workspaces/{workspace.id}/plugins/test.schedule-time/schedule"
            base = {"capability_id": "workspace.echo", "payload": {}}
            past = client.post(
                path, headers=self.headers,
                json={**base, "run_at": "2020-01-15T10:30:00+02:00", "timezone_name": "Africa/Gaborone"},
            )
            self.assertEqual(past.status_code, 422)
            naive = client.post(
                path, headers=self.headers,
                json={**base, "run_at": "2030-01-15T10:30:00", "timezone_name": "Africa/Gaborone"},
            )
            self.assertEqual(naive.status_code, 422)
            self.assertEqual(state.workspaces.tasks.list_mission_schedules(workspace.id), [])

    def test_plugin_schedule_requires_authentication(self):
        with TestClient(self.app) as client:
            _, workspace = self.configure_plugin(client, plugin_id="test.schedule-auth")
            response = client.post(
                f"/api/v1/workspaces/{workspace.id}/plugins/test.schedule-auth/schedule",
                json={
                    "capability_id": "workspace.echo",
                    "payload": {},
                    "run_at": "2030-01-15T10:30:00+02:00",
                    "timezone_name": "Africa/Gaborone",
                },
            )
            self.assertEqual(response.status_code, 401)

    def test_enabled_plugin_worker_executes_low_risk_mission(self):
        app = create_app(
            self.db_path, token="plugin-test-secret",
            enable_mission_worker=True, mission_worker_poll_seconds=0.02,
        )
        with TestClient(app) as client:
            state = app.state.sovereign
            workspace = next(
                item for item in state.workspaces.list_workspaces()
                if item.name == "Nikolai Creative Studio"
            )
            state.plugins.register(
                plugin_id="test.worker", name="Worker Test Plugin", version="1.0.0",
                source_type="builtin", capabilities=[{
                    "capability_id": "workspace.echo", "execution_target": "local",
                    "risk_level": "low", "contract": {"input": "object"},
                }],
            )
            state.plugins.install(workspace.id, "test.worker")
            state.plugins.set_permission(workspace.id, "test.worker", "workspace.echo", True)
            state.plugins.set_enabled(workspace.id, "test.worker", True)
            state.plugin_runtime.register_builtin("test.worker", "workspace.echo", EchoWorkspaceAdapter())
            queued = client.post(
                f"/api/v1/workspaces/{workspace.id}/plugins/test.worker/invoke",
                headers=self.headers,
                json={"capability_id": "workspace.echo", "payload": {"note": "run once"}},
            )
            self.assertEqual(queued.status_code, 202, queued.text)
            self.assertTrue(queued.json()["worker_enabled"])
            mission_id = queued.json()["mission"]["id"]
            deadline = time.monotonic() + 8
            saved = None
            while time.monotonic() < deadline:
                response = client.get(
                    f"/api/v1/workspaces/{workspace.id}/missions/{mission_id}",
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 200)
                saved = response.json()["mission"]
                if saved["status"] in {"completed", "failed"}:
                    break
                time.sleep(0.03)
            self.assertIsNotNone(saved)
            self.assertEqual(saved["status"], "completed")
            self.assertEqual(saved["result"]["result"]["payload"]["note"], "run once")
            self.assertEqual(saved["result"]["result"]["workspace_id"], workspace.id)


if __name__ == "__main__":
    unittest.main()