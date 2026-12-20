"""Integration tests for durable missions executing registered agent steps."""
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from sovereign_core.agent_execution import registered_agent_step_executor
from sovereign_core.store import TaskStore
from sovereign_core.worker import MissionWorkerSupervisor


class RegisteredAgentWorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "worker.sqlite3"
        self.store = TaskStore(self.db_path)
        self.workspace = self.store.create_workspace("Agent Worker", "Integration")
        self.executor = registered_agent_step_executor(self.store, self.db_path)

    def tearDown(self):
        self.temp.cleanup()

    def create_step(self, *, tool="workspace.list_files", arguments=None,
                    permission="read_only", approved=False):
        problem = self.store.create_problem(
            self.workspace.id, "Worker task", "Execute one registered step"
        )
        self.store.set_problem_status(problem.id, "diagnosing")
        self.store.set_problem_status(problem.id, "planned")
        step = self.store.add_plan_step(
            problem.id, 1, "Execute registered tool", permission
        )
        self.store.add_step_spec(
            step.id, tool, json.dumps(arguments or {}),
            "The registered tool result is verified.",
        )
        if approved:
            self.store.update_step_status(step.id, "approved")
            self.store.record_approval_event(
                self.workspace.id, problem.id, step.id, "approved",
                "Approved in integration test.",
            )
        return problem, step

    def create_job(self, problem, step):
        return self.store.create_mission_job(
            self.workspace.id,
            "Execute registered agent step",
            {
                "kind": "registered_agent_step",
                "problem_id": problem.id,
                "step_id": step.id,
            },
        )

    def worker(self, **kwargs):
        return MissionWorkerSupervisor(
            self.store, self.executor, worker_id="registered-agent-worker",
            retry_base_seconds=0, retry_max_seconds=0, **kwargs
        )

    def test_worker_executes_and_persists_approved_registered_step(self):
        problem, step = self.create_step(
            tool="workspace.create_note",
            arguments={"filename": "worker-note.md", "content": "# Worker result"},
            permission="external_effect",
            approved=True,
        )
        job = self.create_job(problem, step)

        outcome = self.worker().run_once()

        saved_job = self.store.get_mission_job(self.workspace.id, job["id"])
        saved_step = self.store.get_step(step.id)
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "worker-note.md"
        self.assertEqual(outcome["claimed"], 1)
        self.assertEqual(saved_job["status"], "completed")
        self.assertTrue(saved_job["result"]["verified"])
        self.assertEqual(saved_job["result"]["task_id"], problem.id)
        self.assertEqual(saved_step.status, "verified")
        self.assertEqual(target.read_text(encoding="utf-8"), "# Worker result")
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "verified",
        )

    def test_worker_does_not_bypass_persisted_approval(self):
        problem, step = self.create_step(
            tool="workspace.create_note",
            arguments={"filename": "not-approved.md", "content": "No"},
            permission="external_effect",
        )
        job = self.create_job(problem, step)

        self.worker().run_once()

        saved_job = self.store.get_mission_job(self.workspace.id, job["id"])
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "not-approved.md"
        self.assertEqual(saved_job["status"], "failed")
        self.assertIn("explicit approval", saved_job["last_error"])
        self.assertFalse(target.exists())
        self.assertEqual(self.store.get_step(step.id).status, "awaiting_approval")

    def test_shutdown_after_verified_step_retries_queue_and_replays_receipt(self):
        problem, step = self.create_step(
            tool="workspace.create_note",
            arguments={"filename": "shutdown-note.md", "content": "Persist once"},
            permission="external_effect",
            approved=True,
        )
        job = self.create_job(problem, step)
        stop = Event()
        original = __import__(
            "sovereign_core.agent_execution", fromlist=["execute_workspace_tool"]
        ).execute_workspace_tool
        calls = []

        def create_then_request_shutdown(tool_name, arguments, root):
            calls.append(tool_name)
            result = original(tool_name, arguments, root)
            stop.set()
            return result

        with patch(
            "sovereign_core.agent_execution.execute_workspace_tool",
            side_effect=create_then_request_shutdown,
        ):
            self.worker(stop_event=stop).run_once()

        interrupted = self.store.get_mission_job(self.workspace.id, job["id"])
        self.assertEqual(interrupted["status"], "retryable")
        self.assertEqual(self.store.get_step(step.id).status, "verified")
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "verified",
        )

        self.worker().run_once()
        completed = self.store.get_mission_job(self.workspace.id, job["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertTrue(completed["result"]["replayed"])
        self.assertEqual(calls, ["workspace.create_note"])

    def test_crash_after_external_effect_reconciles_receipt_without_repeating_tool(self):
        problem, step = self.create_step(
            tool="workspace.create_note",
            arguments={"filename": "reconcile-after-crash.md", "content": "Write once"},
            permission="external_effect",
            approved=True,
        )
        target = Path(self.temp.name) / "agent_workspace" / self.workspace.id / "reconcile-after-crash.md"
        calls = []
        original = __import__(
            "sovereign_core.agent_execution", fromlist=["execute_workspace_tool"]
        ).execute_workspace_tool

        def create_then_crash(tool_name, arguments, root):
            calls.append(tool_name)
            return original(tool_name, arguments, root)

        with patch(
            "sovereign_core.agent_execution.execute_workspace_tool",
            side_effect=create_then_crash,
        ), patch(
            "sovereign_core.agent_execution.verify_workspace_tool",
            side_effect=RuntimeError("simulated process interruption before verification"),
        ):
            with self.assertRaisesRegex(Exception, "Agent tool failed safely"):
                from sovereign_core.agent_execution import execute_registered_step
                execute_registered_step(
                    self.store, self.db_path, self.workspace.id, problem.id,
                    step_id=step.id,
                )

        interrupted = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertEqual(interrupted["status"], "unknown")
        self.assertTrue(target.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "Write once")

        from sovereign_core.agent_execution import execute_registered_step
        recovered = execute_registered_step(
            self.store, self.db_path, self.workspace.id, problem.id,
            step_id=step.id, recover_interrupted=True,
        )
        saved = self.store.get_step_execution_receipt(self.workspace.id, step.id)
        self.assertTrue(recovered["verified"])
        self.assertTrue(recovered["reconciled"])
        self.assertEqual(saved["status"], "verified")
        self.assertEqual(self.store.get_step(step.id).status, "verified")
        self.assertEqual(calls, ["workspace.create_note"])
        self.assertEqual(target.read_text(encoding="utf-8"), "Write once")

    def test_conflicting_file_during_recovery_is_never_overwritten(self):
        from sovereign_core.agent_execution import (
            AgentStepExecutionError, execute_registered_step,
        )

        problem, step = self.create_step(
            tool="workspace.create_note",
            arguments={"filename": "conflict.md", "content": "Approved content"},
            permission="external_effect",
            approved=True,
        )
        root = Path(self.temp.name) / "agent_workspace" / self.workspace.id
        root.mkdir(parents=True, exist_ok=True)
        target = root / "conflict.md"
        target.write_text("Different pre-existing content", encoding="utf-8")

        receipt = self.store.claim_step_execution(
            self.workspace.id, problem.id, step.id, "workspace.create_note",
            json.dumps({"filename": "conflict.md", "content": "Approved content"}),
            "approved",
        )
        self.assertIsNotNone(receipt)
        self.store.update_step_execution_receipt(
            self.workspace.id, step.id, "executing",
        )
        self.store.update_step_execution_receipt(
            self.workspace.id, step.id, "unknown",
            error="Simulated interruption with uncertain effect.",
        )

        with patch("sovereign_core.agent_execution.execute_workspace_tool") as execute:
            with self.assertRaises(AgentStepExecutionError) as raised:
                execute_registered_step(
                    self.store, self.db_path, self.workspace.id, problem.id,
                    step_id=step.id, recover_interrupted=True,
                )

        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("was not overwritten", raised.exception.detail)
        self.assertEqual(target.read_text(encoding="utf-8"), "Different pre-existing content")
        self.assertEqual(self.store.get_step(step.id).status, "blocked")
        self.assertEqual(
            self.store.get_step_execution_receipt(self.workspace.id, step.id)["status"],
            "unknown",
        )
        execute.assert_not_called()

    def test_worker_chains_next_safe_registered_step_in_plan_order(self):
        problem, first = self.create_step()
        second = self.store.add_plan_step(
            problem.id, 2, "List files again after the first step", "read_only"
        )
        self.store.add_step_spec(
            second.id, "workspace.list_files", json.dumps({}),
            "The second scoped file list is returned.",
        )
        first_job = self.create_job(problem, first)

        self.worker().run_once()

        saved_first = self.store.get_mission_job(self.workspace.id, first_job["id"])
        saved_steps = self.store.list_steps(problem.id)
        second_jobs = [
            job for job in self.store.list_mission_jobs(self.workspace.id)
            if job["payload"].get("step_id") == second.id
        ]
        self.assertEqual(saved_first["status"], "completed")
        self.assertEqual([item.status for item in saved_steps], ["verified", "verified"])
        self.assertEqual(len(second_jobs), 1)
        self.assertEqual(second_jobs[0]["status"], "completed")
        self.assertTrue(second_jobs[0]["result"]["verified"])


    def test_worker_skips_cancelled_plan_revision_steps_and_completes_same_mission(self):
        problem, first = self.create_step()
        replaced = self.store.add_plan_step(
            problem.id, 2, "Old plan step replaced by Council review", "read_only"
        )
        self.store.add_step_spec(
            replaced.id, "workspace.list_files", json.dumps({}),
            "This superseded step must never execute.",
        )
        self.store.update_step_status(replaced.id, "cancelled")
        revised = self.store.add_plan_step(
            problem.id, 3, "Continue with the Council-reviewed plan", "read_only"
        )
        self.store.add_step_spec(
            revised.id, "workspace.list_files", json.dumps({}),
            "The revised step returns a workspace-scoped file list.",
        )
        first_job = self.create_job(problem, first)

        self.worker().run_once()
        saved_first = self.store.get_mission_job(self.workspace.id, first_job["id"])
        revised_jobs = [
            job for job in self.store.list_mission_jobs(self.workspace.id)
            if job["payload"].get("step_id") == revised.id
        ]
        self.assertEqual(saved_first["status"], "completed")
        self.assertEqual(self.store.get_step(replaced.id).status, "cancelled")
        self.assertEqual(len(revised_jobs), 1)
        self.assertEqual(revised_jobs[0]["status"], "completed")

        self.assertEqual(self.store.get_step(revised.id).status, "verified")
        final_steps = self.store.list_steps(problem.id)
        self.assertEqual(
            [step.status for step in final_steps],
            ["verified", "cancelled", "verified"],
        )
        self.assertEqual(
            self.store.get_problem(problem.id).status,
            "completed",
            "Verified and cancelled step states should complete the same mission.",
        )

    def test_worker_stops_automatic_chain_at_unapproved_step(self):
        problem, first = self.create_step()
        second = self.store.add_plan_step(
            problem.id, 2, "Create a note after owner approval", "external_effect"
        )
        self.store.add_step_spec(
            second.id, "workspace.create_note",
            json.dumps({"filename": "approval-required.md", "content": "Wait for approval"}),
            "The new note is read back and verified.",
        )
        first_job = self.create_job(problem, first)

        self.worker().run_once()

        saved_first = self.store.get_mission_job(self.workspace.id, first_job["id"])
        self.assertEqual(saved_first["status"], "completed")
        self.assertEqual(self.store.get_step(first.id).status, "verified")
        self.assertEqual(self.store.get_step(second.id).status, "awaiting_approval")
        self.assertEqual(len(self.store.list_mission_jobs(self.workspace.id)), 1)

    def test_unknown_payload_kind_is_terminal_and_never_executes_a_tool(self):
        job = self.store.create_mission_job(
            self.workspace.id, "Unsupported job", {"kind": "shell.execute"}
        )
        self.worker().run_once()
        saved = self.store.get_mission_job(self.workspace.id, job["id"])
        self.assertEqual(saved["status"], "failed")
        self.assertIn("Unsupported mission payload kind", saved["last_error"])


if __name__ == "__main__":
    unittest.main()
